"""Repeat the threshold-baseline trials the same way repeat_trials.py does
for B1/CongestAgent: 3 paired congestion trials at the same offered rates
(7.6/8.0/8.4 Mbps) and 3 degradation (false-switch) checks at 6% loss, so
the results line up directly with results/repeat_trials/repeat_trials_summary.json.

Run on the Linux/Mininet machine from the src/congestagent/ directory:
    sudo .venv/bin/python repeat_threshold_trials.py
"""
from __future__ import annotations

import json
import statistics
import subprocess
import time
from pathlib import Path

import run_threshold_baseline as threshold

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parents[1]
OUT = PROJECT_ROOT / "results" / "repeat_trials"
SUMMARY_PATH = OUT / "threshold_trials_summary.json"
threshold.OUT = OUT

TRIALS = 3
OFFERED_RATES_MBPS = (7.6, 8.0, 8.4)  # same as repeat_trials.py, for a fair comparison
DEGRADATION_LOSS_PCT = 6.0


def clean_mininet() -> None:
    result = subprocess.run(["mn", "-c"], capture_output=True, text=True, check=False)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"mn -c failed ({result.returncode}): {detail}")


def summarize(values):
    if not values:
        return {"n": 0, "mean": None, "std_sample": None, "min": None, "max": None}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values), 4),
        "std_sample": round(statistics.stdev(values), 4) if len(values) > 1 else None,
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def run_clean(callable_, *args, **kwargs):
    clean_mininet()
    try:
        return callable_(*args, **kwargs)
    finally:
        clean_mininet()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    results = {
        "started_at_epoch": time.time(),
        "trials_requested": TRIALS,
        "threshold_ms": threshold.THRESHOLD_MS,
        "consecutive_samples_required": threshold.CONSECUTIVE,
        "trial_duration_s": 15,
        "offered_rates_mbps": list(OFFERED_RATES_MBPS),
        "degradation_loss_pct": DEGRADATION_LOSS_PCT,
        "congestion_trials": [],
        "degradation_trials": [],
        "summary": {},
    }

    for index, offered in enumerate(OFFERED_RATES_MBPS, start=1):
        tag = f"_r{index:02d}"
        outcome = run_clean(threshold.run_congestion_trial, duration=15, bw_bad=2.0,
                             offered=offered, tag=tag)
        results["congestion_trials"].append({"trial": index, "offered_mbps": offered, **outcome})
        SUMMARY_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    for index in range(1, TRIALS + 1):
        tag = f"_r{index:02d}"
        switched, switch_time, log = run_clean(threshold.run_degradation_trial, duration=15,
                                                offered=1.0, loss_pct=DEGRADATION_LOSS_PCT, tag=tag)
        results["degradation_trials"].append({
            "trial": index, "switched": bool(switched), "switch_time_s": switch_time,
            "samples": len(log), "prediction_log": f"degtest_threshold{tag}_log.json",
        })
        SUMMARY_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    avg_rtts = [t["avg_rtt_ms"] for t in results["congestion_trials"] if t.get("avg_rtt_ms") is not None]
    switch_times = [t["switch_time_s"] for t in results["congestion_trials"] if t.get("switch_time_s") is not None]
    results["summary"] = {
        "avg_rtt_ms": summarize(avg_rtts),
        "switch_time_s": summarize(switch_times),
        "false_switches": sum(t["switched"] for t in results["degradation_trials"]),
    }
    SUMMARY_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results["summary"], indent=2))
    print(f"Saved to {SUMMARY_PATH}")


if __name__ == "__main__":
    main()
