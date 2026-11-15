"""Repeat a fixed-RTT-threshold routing baseline on the existing Mininet topology.

The policy has no classifier: switch the UDP generator once from Path A to
Path B after two consecutive ping RTT samples exceed a fixed 100 ms threshold.
The threshold is set before these live trials. In the training portion of the
current run-level split, normal/degradation RTT is at most about 1.37 ms and
congestion RTT is at least 245 ms, so 100 ms lies in the observed training gap.

Run from the repository root on Ubuntu:
    sudo .venv/bin/python src/congestagent/repeat_rtt_threshold_baseline.py
"""
from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
import time
from pathlib import Path

from topo_multipath import build_net


PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT = PROJECT_ROOT / "results" / "rtt_threshold_baseline"
SUMMARY_PATH = OUT / "rtt_threshold_summary.json"
THRESHOLD_MS = 100.0
CONSECUTIVE_SAMPLES = 2
DURATION_S = 15
BW_PATH_A_MBPS = 2.0
BW_PATH_B_MBPS = 10.0
OFFERED_RATES_MBPS = (7.6, 8.0, 8.4)
SAMPLE_PAUSE_S = 0.8


def clean_mininet() -> None:
    result = subprocess.run(["mn", "-c"], capture_output=True, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"mn -c failed ({result.returncode}): {detail}")


def ping_rtt_ms(host, destination: str) -> float | None:
    proc = host.popen(
        ["ping", "-c", "1", "-W", "1", destination],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        output, _ = proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return None
    match = re.search(rb"time=([\d.]+)", output)
    return float(match.group(1)) if match else None


def start_iperf_client(host, destination: str, port: int, offered: float,
                       duration: int, output_path: Path):
    stream = output_path.open("w", encoding="utf-8")
    proc = host.popen(
        ["iperf3", "-c", destination, "-p", str(port), "-u", "-b",
         f"{offered}M", "-t", str(duration), "-i", "1", "-J"],
        stdout=stream,
        stderr=subprocess.STDOUT,
    )
    return proc, stream


def average(values: list[float]) -> float | None:
    return round(statistics.mean(values), 3) if values else None


def run_trial(offered_mbps: float, trial_number: int) -> dict:
    tag = f"_r{trial_number:02d}"
    server_a = OUT / f"srvA_threshold{tag}.log"
    server_b = OUT / f"srvB_threshold{tag}.log"
    client_a = OUT / f"threshold{tag}_iperfA.json"
    client_b = OUT / f"threshold{tag}_iperfB.json"
    trace_path = OUT / f"threshold{tag}_log.json"

    net, h1, h2 = build_net(bw_a=BW_PATH_A_MBPS, bw_b=BW_PATH_B_MBPS)
    stream_a = stream_b = None
    client = None
    log: list[dict] = []
    switch_time = None
    final_path = "A"
    try:
        h2.cmd(f"iperf3 -s -1 -p 5401 -D --logfile {server_a}")
        h2.cmd(f"iperf3 -s -1 -p 5402 -D --logfile {server_b}")
        time.sleep(0.5)

        client, stream_a = start_iperf_client(
            h1, "10.0.1.2", 5401, offered_mbps, DURATION_S, client_a
        )
        started = time.monotonic()
        high_rtt_streak = 0

        while time.monotonic() - started < DURATION_S:
            tick_started = time.monotonic()
            path = final_path
            destination = "10.0.1.2" if path == "A" else "10.0.2.2"
            rtt = ping_rtt_ms(h1, destination)
            elapsed = time.monotonic() - started

            if path == "A" and rtt is not None and rtt > THRESHOLD_MS:
                high_rtt_streak += 1
            elif path == "A":
                high_rtt_streak = 0

            row = {
                "t": round(elapsed, 2),
                "path": path,
                "rtt_ms": rtt,
                "threshold_ms": THRESHOLD_MS,
                "above_threshold_streak": high_rtt_streak if path == "A" else 0,
                "action": None,
            }

            if path == "A" and high_rtt_streak >= CONSECUTIVE_SAMPLES:
                switch_time = round(elapsed, 2)
                row["action"] = "switch_A_to_B"
                client.kill()
                try:
                    client.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
                if stream_a:
                    stream_a.flush()
                    stream_a.close()
                    stream_a = None

                remaining = max(1, math.ceil(DURATION_S - elapsed))
                client, stream_b = start_iperf_client(
                    h1, "10.0.2.2", 5402, offered_mbps, remaining, client_b
                )
                final_path = "B"

            log.append(row)
            time.sleep(SAMPLE_PAUSE_S)

        if client is not None:
            try:
                client.wait(timeout=5)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait(timeout=2)
    finally:
        for stream in (stream_a, stream_b):
            if stream and not stream.closed:
                stream.close()
        net.stop()

    trace_path.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
    all_rtts = [row["rtt_ms"] for row in log if row["rtt_ms"] is not None]
    path_a_rtts = [row["rtt_ms"] for row in log
                   if row["path"] == "A" and row["rtt_ms"] is not None]
    path_b_rtts = [row["rtt_ms"] for row in log
                   if row["path"] == "B" and row["rtt_ms"] is not None]
    return {
        "trial": trial_number,
        "offered_mbps": offered_mbps,
        "threshold_ms": THRESHOLD_MS,
        "consecutive_samples_required": CONSECUTIVE_SAMPLES,
        "switch_time_s": switch_time,
        "avg_rtt_ms": average(all_rtts),
        "path_a_avg_rtt_ms": average(path_a_rtts),
        "path_b_avg_rtt_ms": average(path_b_rtts),
        "samples": len(log),
        "final_path": final_path,
        "prediction_log": trace_path.name,
        "iperf_path_a": client_a.name,
        "iperf_path_b": client_b.name if client_b.exists() else None,
        "server_path_a": server_a.name,
        "server_path_b": server_b.name,
    }


def summarize(values: list[float]) -> dict:
    return {
        "n": len(values),
        "mean": round(statistics.mean(values), 4) if values else None,
        "std_sample": round(statistics.stdev(values), 4) if len(values) > 1 else None,
        "min": round(min(values), 4) if values else None,
        "max": round(max(values), 4) if values else None,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    result = {
        "baseline": "fixed RTT threshold; no ML classifier used for decisions",
        "rule": f"switch once after {CONSECUTIVE_SAMPLES} consecutive RTT samples > {THRESHOLD_MS} ms",
        "threshold_rationale": (
            "100 ms was fixed before these live trials; in the non-held-out portion "
            "of the current run-level split, normal/degradation RTT is <=1.37 ms "
            "and congestion RTT is >=245 ms."
        ),
        "topology": "two independent paths; Path A is the 2 Mbps bottleneck, Path B is 10 Mbps",
        "duration_s": DURATION_S,
        "offered_rates_mbps": list(OFFERED_RATES_MBPS),
        "trials": [],
        "status": "running",
    }
    SUMMARY_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    for trial_number, offered in enumerate(OFFERED_RATES_MBPS, start=1):
        clean_mininet()
        try:
            outcome = run_trial(offered, trial_number)
            result["trials"].append(outcome)
        except Exception as error:
            result["trials"].append({
                "trial": trial_number,
                "offered_mbps": offered,
                "error": f"{type(error).__name__}: {error}",
            })
        finally:
            clean_mininet()
        SUMMARY_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    complete = [trial for trial in result["trials"] if "error" not in trial]
    result["summary"] = {
        "completed_trials": len(complete),
        "switches": sum(trial["switch_time_s"] is not None for trial in complete),
        "avg_rtt_ms": summarize([trial["avg_rtt_ms"] for trial in complete
                                  if trial["avg_rtt_ms"] is not None]),
        "switch_time_s": summarize([trial["switch_time_s"] for trial in complete
                                     if trial["switch_time_s"] is not None]),
    }
    result["status"] = "complete" if len(complete) == len(OFFERED_RATES_MBPS) else "incomplete"
    SUMMARY_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"Saved RTT-threshold results: {SUMMARY_PATH}")


if __name__ == "__main__":
    main()
