"""Run the no-degradation-class ablation on Ubuntu/Mininet.

This trains a binary normal-vs-congestion classifier, preserves the original
three-class perception model, and tests the binary model on one live 6% loss
trial. Run as root from this folder:

    sudo python3 run_ablation.py
"""
from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.preprocessing import MinMaxScaler

import run_decision_experiment as decision
import test_false_reroute as false_reroute
from test_false_reroute import run_degradation_trial


PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT = PROJECT_ROOT / "results" / "ablation"
DATASET = PROJECT_ROOT / "data" / "processed" / "dataset_v2.csv"
MODEL_PATH = PROJECT_ROOT / "models" / "perception_model_binary_ablation.joblib"
RESULT_PATH = OUT / "ablation_binary_no_degradation.json"
TAG = "_binary_no_degradation"
FEATURES = [
    "offered_rate_mbps", "traffic_packets", "avg_rtt_ms",
    "rtt_delta1", "rtt_delta2", "rtt_variance_w3",
    "rate_delta1", "rate_util_ratio",
]


def clean_mininet() -> None:
    result = subprocess.run(["mn", "-c"], capture_output=True, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"mn -c failed: {detail}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(DATASET)
    binary = df[df["label"].isin([0, 1])].copy()
    counts = Counter(int(x) for x in binary["label"])
    if set(counts) != {0, 1}:
        raise ValueError(f"Expected normal and congestion rows; found {dict(counts)}")
    if df[FEATURES].isna().any().any():
        raise ValueError("Dataset has missing model features; fix preprocessing before training")

    scaler = MinMaxScaler()
    x = scaler.fit_transform(binary[FEATURES])
    y = binary["label"].astype(int)
    classifier = GradientBoostingClassifier(
        random_state=42, n_estimators=100, max_depth=3
    )
    classifier.fit(x, y)
    joblib.dump(
        {"model": classifier, "scaler": scaler, "features": FEATURES}, MODEL_PATH
    )

    # The false-reroute helper uses these module globals. Updating them changes
    # only this process; perception_model.joblib remains the original 3-class model.
    decision.MODEL = {"model": classifier, "scaler": scaler, "features": FEATURES}
    decision.CLF = classifier
    decision.SCALER = scaler
    decision.FEATURES = FEATURES
    decision.OUT = OUT
    false_reroute.OUT = OUT

    clean_mininet()
    try:
        switched, log = run_degradation_trial(
            duration=15, offered=1.0, loss_pct=6.0, switch_after=2, tag=TAG
        )
    finally:
        clean_mininet()

    prediction_counts = {
        str(label): sum(int(row["pred"]) == label for row in log)
        for label in (0, 1)
    }
    result = {
        "ablation": "binary normal-vs-congestion; degradation class excluded from training",
        "training_rows": int(len(binary)),
        "training_class_counts": {str(k): int(v) for k, v in counts.items()},
        "model_classes": [int(x) for x in classifier.classes_],
        "test_condition": {"scenario": "degradation", "offered_mbps": 1.0, "loss_pct": 6.0},
        "test_samples": len(log),
        "prediction_counts": prediction_counts,
        "false_reroute": bool(switched),
        "prediction_log": f"degtest{TAG}_log.json",
        "model_file": MODEL_PATH.name,
        "interpretation_note": "One live ablation trial; report its observed outcome without generalizing from a single run.",
    }
    RESULT_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"Saved ablation result: {RESULT_PATH}")


if __name__ == "__main__":
    main()
