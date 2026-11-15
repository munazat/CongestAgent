"""Repeat the live routing and false-reroute trials and save traceable results.

Run on the Linux/Mininet machine from any working directory with:
    python3 repeat_trials.py

The three congestion repetitions are paired: B1 and CongestAgent receive the
same offered rate in each repetition. A small deterministic rate variation
keeps every trial congested while adding a little robustness evidence. The
degradation condition repeats at its original 6% injected loss.
"""
from __future__ import annotations

import json
import statistics
import subprocess
import time
from pathlib import Path

import run_decision_experiment as decision_experiment
import test_false_reroute as false_reroute


ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parents[1]
OUT = PROJECT_ROOT / "results" / "repeat_trials"
SUMMARY_PATH = OUT / "repeat_trials_summary.json"
decision_experiment.OUT = OUT
false_reroute.OUT = OUT
run_trial = decision_experiment.run_trial
run_degradation_trial = false_reroute.run_degradation_trial
TRIALS = 3
OFFERED_RATES_MBPS = (7.6, 8.0, 8.4)
DEGRADATION_LOSS_PCT = 6.0


def clean_mininet() -> None:
    """Remove stale Mininet state before and after each trial."""
    result = subprocess.run(
        ["mn", "-c"], capture_output=True, text=True, check=False
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"mn -c failed ({result.returncode}): {detail}")


def write_summary(results: dict) -> None:
    SUMMARY_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


def summarize(values: list[float]) -> dict:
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


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    results = {
        "started_at_epoch": time.time(),
        "trials_requested": TRIALS,
        "paired_congestion_offered_rates_mbps": list(OFFERED_RATES_MBPS),
        "degradation_loss_pct": DEGRADATION_LOSS_PCT,
        "congestion_trials": [],
        "degradation_trials": [],
        "summary": {},
        "status": "running",
    }
    write_summary(results)

    for index, offered in enumerate(OFFERED_RATES_MBPS, start=1):
        tag = f"_r{index:02d}"
        pair = {"trial": index, "offered_mbps": offered}
        for mode in ("b1", "congestagent"):
            try:
                outcome = run_clean(
                    run_trial,
                    mode,
                    duration=15,
                    bw_bad=2.0,
                    offered=offered,
                    switch_after=2,
                    seed_tag=tag,
                )
                pair[mode] = outcome
            except Exception as error:  # preserve partial results for diagnosis
                pair[mode] = {"error": f"{type(error).__name__}: {error}"}
                try:
                    clean_mininet()
                except Exception as cleanup_error:
                    pair["cleanup_error"] = str(cleanup_error)
        results["congestion_trials"].append(pair)
        write_summary(results)

    for index in range(1, TRIALS + 1):
        tag = f"_r{index:02d}"
        record = {"trial": index, "offered_mbps": 1.0, "loss_pct": DEGRADATION_LOSS_PCT}
        try:
            switched, log = run_clean(
                run_degradation_trial,
                duration=15,
                offered=1.0,
                loss_pct=DEGRADATION_LOSS_PCT,
                switch_after=2,
                tag=tag,
            )
            record["switched"] = bool(switched)
            streak = 0
            trigger_time = None
            for row in log:
                streak = streak + 1 if row.get("pred") == 1 else 0
                if streak >= 2:
                    trigger_time = row.get("t")
                    break
            record["switch_time_s"] = trigger_time if switched else None
            record["prediction_counts"] = {
                str(label): sum(row.get("pred") == label for row in log)
                for label in (0, 1, 2)
            }
            record["samples"] = len(log)
            record["prediction_log"] = f"degtest{tag}_log.json"
        except Exception as error:
            record["error"] = f"{type(error).__name__}: {error}"
            try:
                clean_mininet()
            except Exception as cleanup_error:
                record["cleanup_error"] = str(cleanup_error)
        results["degradation_trials"].append(record)
        write_summary(results)

    valid_b1 = [
        trial["b1"]["avg_rtt_ms"] for trial in results["congestion_trials"]
        if isinstance(trial.get("b1"), dict) and trial["b1"].get("avg_rtt_ms") is not None
    ]
    valid_agent = [
        trial["congestagent"]["avg_rtt_ms"] for trial in results["congestion_trials"]
        if isinstance(trial.get("congestagent"), dict)
        and trial["congestagent"].get("avg_rtt_ms") is not None
    ]
    valid_switch = [
        trial["congestagent"]["switch_time_s"] for trial in results["congestion_trials"]
        if isinstance(trial.get("congestagent"), dict)
        and trial["congestagent"].get("switch_time_s") is not None
    ]
    results["summary"] = {
        "b1_avg_rtt_ms": summarize(valid_b1),
        "congestagent_avg_rtt_ms": summarize(valid_agent),
        "congestagent_switch_time_s": summarize(valid_switch),
        "degradation_switches": sum(
            trial.get("switched") is True for trial in results["degradation_trials"]
        ),
        "degradation_completed_trials": sum(
            "error" not in trial for trial in results["degradation_trials"]
        ),
    }
    results["status"] = "complete" if (
        len(valid_b1) == TRIALS
        and len(valid_agent) == TRIALS
        and len(valid_switch) == TRIALS
        and results["summary"]["degradation_completed_trials"] == TRIALS
    ) else "incomplete"
    results["finished_at_epoch"] = time.time()
    write_summary(results)
    print(json.dumps(results["summary"], indent=2))
    print(f"Status: {results['status']}; results: {SUMMARY_PATH}")


if __name__ == "__main__":
    main()
