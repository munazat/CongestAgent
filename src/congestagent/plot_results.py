"""Create report-ready figures from the saved repeat-trial artifacts."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt


PROJECT_ROOT = Path(__file__).resolve().parents[2]
RESULTS = PROJECT_ROOT / "results"
TRIALS = RESULTS / "repeat_trials"
FIGURES = RESULTS / "figures"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def plot_rtt_over_time(summary: dict) -> None:
    b1_log = read_json(TRIALS / "b1_r01_log.json")
    agent_log = read_json(TRIALS / "congestagent_r01_log.json")
    first = summary["congestion_trials"][0]
    switch_time = first["congestagent"].get("switch_time_s")

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot([r["t"] for r in b1_log], [r["rtt_ms"] for r in b1_log],
            marker="o", label="B1: fixed Path A")
    ax.plot([r["t"] for r in agent_log], [r["rtt_ms"] for r in agent_log],
            marker="o", label="CongestAgent")
    if switch_time is not None:
        ax.axvline(switch_time, color="black", linestyle="--",
                   label=f"Path change at {switch_time:.2f} s")
    ax.set(title="Sampled RTT during one paired congestion trial",
           xlabel="Elapsed time (s)", ylabel="Ping RTT (ms)")
    ax.grid(True, alpha=0.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIGURES / "rtt_over_time.png", dpi=200)
    plt.close(fig)


def plot_repeat_summary(summary: dict) -> None:
    metrics = summary["summary"]
    names = ["B1", "CongestAgent"]
    means = [metrics["b1_avg_rtt_ms"]["mean"],
             metrics["congestagent_avg_rtt_ms"]["mean"]]
    stds = [metrics["b1_avg_rtt_ms"]["std_sample"],
            metrics["congestagent_avg_rtt_ms"]["std_sample"]]

    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.bar(names, means, yerr=stds, capsize=6, color=["#64748b", "#0f766e"])
    ax.set(title="Mean sampled RTT across three paired trials",
           ylabel="Ping RTT (ms)")
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(FIGURES / "repeat_trial_rtt.png", dpi=200)
    plt.close(fig)


def plot_confusion_matrix() -> bool:
    metrics_path = RESULTS / "classifier" / "heldout_metrics.json"
    if not metrics_path.exists():
        print("Skipping confusion matrix: run train_classifier.py first.")
        return False
    metrics = read_json(metrics_path)
    matrix = metrics["confusion_matrix_labels_0_1_2"]
    labels = ["Normal", "Congestion", "Degradation"]

    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    image = ax.imshow(matrix, cmap="Blues")
    ax.set_xticks(range(3), labels=labels, rotation=20, ha="right")
    ax.set_yticks(range(3), labels=labels)
    ax.set(xlabel="Predicted class", ylabel="Actual class",
           title="Held-out runs confusion matrix")
    for row in range(3):
        for col in range(3):
            ax.text(col, row, str(matrix[row][col]), ha="center", va="center")
    fig.colorbar(image, ax=ax, label="Windows")
    fig.tight_layout()
    fig.savefig(FIGURES / "classifier_confusion_matrix.png", dpi=200)
    plt.close(fig)
    return True


def main() -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    summary = read_json(TRIALS / "repeat_trials_summary.json")
    plot_rtt_over_time(summary)
    plot_repeat_summary(summary)
    plot_confusion_matrix()
    print(f"Figures saved under {FIGURES}")


if __name__ == "__main__":
    main()
