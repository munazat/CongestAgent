"""
Assemble all collected windows.json files into one feature dataset, with
feature engineering and WITHOUT leaking backlog into the model's inputs
(backlog is only used by the original methodology for ground-truth labels;
here the ground truth is the scenario itself, by experiment design, so
backlog is dropped from the feature set entirely rather than used as either
a label source or a feature -- the safe, conservative choice).
"""
import json
import glob
import csv
from pathlib import Path
import statistics as stats

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASE = PROJECT_ROOT / "data" / "raw" / "experiments"
OUT = PROJECT_ROOT / "data" / "processed" / "dataset_v2.csv"

LABELS = {'normal': 0, 'congestion': 1, 'degradation': 2}

FIELDS = [
    'scenario', 'run_id', 'window_start', 'label',
    'offered_rate_mbps', 'traffic_packets', 'avg_rtt_ms', 'ping_samples',
    'rtt_delta1', 'rtt_delta2', 'rtt_variance_w3',
    'rate_delta1', 'rate_util_ratio',
]


def to_float(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def process_run(scenario, run_dir):
    wf = run_dir / 'windows.json'
    if not wf.exists():
        return []
    windows = json.loads(wf.read_text())
    windows.sort(key=lambda w: w['window_start'])

    # fill missing RTT by forward-fill (simple, avoids dropping rows for a
    # handful of ping samples lost to the 5% random-loss degradation runs)
    last_rtt = None
    rtts = []
    for w in windows:
        r = to_float(w['avg_rtt_ms'])
        if r is None:
            r = last_rtt
        else:
            last_rtt = r
        rtts.append(r)

    rates = [to_float(w['offered_rate_mbps'], 0.0) for w in windows]

    rows = []
    for i, w in enumerate(windows):
        if rtts[i] is None:
            continue  # only happens if RTT missing from the very first window
        rtt_d1 = rtts[i] - rtts[i - 1] if i >= 1 and rtts[i - 1] is not None else 0.0
        rtt_d2 = rtt_d1 - (rtts[i - 1] - rtts[i - 2]) if i >= 2 and rtts[i - 2] is not None else 0.0
        window3 = [r for r in rtts[max(0, i - 2):i + 1] if r is not None]
        rtt_var = stats.pvariance(window3) if len(window3) >= 2 else 0.0
        rate_d1 = rates[i] - rates[i - 1] if i >= 1 else 0.0
        # crude utilisation proxy: offered rate vs. the max offered rate seen
        # in this run (stand-in for "utilisation vs link capacity", since we
        # know the configured bandwidth per run from the scenario design)
        max_rate = max(rates) if rates else 1.0
        util_ratio = rates[i] / max_rate if max_rate > 0 else 0.0

        rows.append({
            'scenario': scenario, 'run_id': run_dir.name, 'window_start': w['window_start'],
            'label': LABELS[scenario],
            'offered_rate_mbps': rates[i], 'traffic_packets': w['traffic_packets'],
            'avg_rtt_ms': rtts[i], 'ping_samples': w['ping_samples'],
            'rtt_delta1': round(rtt_d1, 4), 'rtt_delta2': round(rtt_d2, 4),
            'rtt_variance_w3': round(rtt_var, 4),
            'rate_delta1': round(rate_d1, 4), 'rate_util_ratio': round(util_ratio, 4),
        })
    return rows


def main():
    all_rows = []
    for scenario in LABELS:
        run_dirs = sorted((BASE / scenario).glob('run_*'))
        for rd in run_dirs:
            all_rows.extend(process_run(scenario, rd))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Total rows: {len(all_rows)}")
    for scenario, lbl in LABELS.items():
        n = sum(1 for r in all_rows if r['label'] == lbl)
        print(f"  {scenario}: {n} rows")
    print("Saved to", OUT)


if __name__ == '__main__':
    main()
