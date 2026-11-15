"""
Ablation #2: feature-engineering contribution.

Retrains the classifier on the SAME dataset, SAME run-based split, SAME
model hyperparameters as train_classifier.py, but WITHOUT the engineered
temporal features (rtt_delta1, rtt_delta2, rtt_variance_w3, rate_delta1) --
leaving only the raw, single-tick features (offered_rate_mbps,
traffic_packets, avg_rtt_ms, rate_util_ratio). This isolates how much of
the model's performance comes from the feature-engineering step itself,
as a second, independent ablation alongside the binary no-degradation-
class ablation already in results/ablation/.

No Mininet, no live network -- offline evaluation only, same as
train_classifier.py.
"""
import pandas as pd
import numpy as np
import json
from pathlib import Path
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.preprocessing import MinMaxScaler

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATASET = PROJECT_ROOT / 'data' / 'processed' / 'dataset_v2.csv'
RESULTS = PROJECT_ROOT / 'results' / 'ablation'
RESULTS.mkdir(parents=True, exist_ok=True)
df = pd.read_csv(DATASET)

FULL_FEATURES = ['offered_rate_mbps', 'traffic_packets', 'avg_rtt_ms',
                  'rtt_delta1', 'rtt_delta2', 'rtt_variance_w3',
                  'rate_delta1', 'rate_util_ratio']
REDUCED_FEATURES = ['offered_rate_mbps', 'traffic_packets', 'avg_rtt_ms',
                     'rate_util_ratio']  # no temporal/delta features

# identical split logic and seed to train_classifier.py, so the comparison
# isolates the feature set, not a different train/test split
runs = df[['scenario', 'run_id']].drop_duplicates()
rng = np.random.RandomState(42)
test_runs = []
for scenario, grp in runs.groupby('scenario'):
    ids = grp['run_id'].tolist()
    rng.shuffle(ids)
    n_test = max(1, len(ids) // 4)
    test_runs.extend([(scenario, r) for r in ids[:n_test]])

df['is_test'] = df.apply(lambda row: (row['scenario'], row['run_id']) in test_runs, axis=1)
train_df = df[~df['is_test']]
test_df = df[df['is_test']]
y_train, y_test = train_df['label'], test_df['label']


def run_variant(features):
    scaler = MinMaxScaler()
    X_train = scaler.fit_transform(train_df[features])
    X_test = scaler.transform(test_df[features])
    clf = GradientBoostingClassifier(random_state=42, n_estimators=100, max_depth=3)
    clf.fit(X_train, y_train)
    pred = clf.predict(X_test)
    report = classification_report(y_test, pred, target_names=['normal', 'congestion', 'degradation'],
                                    zero_division=0, output_dict=True)
    matrix = confusion_matrix(y_test, pred, labels=[0, 1, 2])
    return {
        'feature_columns': features,
        'macro_f1': float(f1_score(y_test, pred, average='macro')),
        'classification_report': report,
        'confusion_matrix_labels_0_1_2': matrix.tolist(),
        'feature_importances': {feat: float(imp) for feat, imp in zip(features, clf.feature_importances_)},
    }


full_result = run_variant(FULL_FEATURES)
reduced_result = run_variant(REDUCED_FEATURES)

out = {
    'dataset': str(DATASET.relative_to(PROJECT_ROOT)),
    'split': 'identical held-out-runs split as results/classifier/heldout_metrics.json, same seed (42)',
    'train_rows': int(len(train_df)), 'test_rows': int(len(test_df)),
    'held_out_runs': [{'scenario': s, 'run_id': str(r)} for s, r in sorted(test_runs)],
    'full_feature_set': full_result,
    'no_temporal_features_set': reduced_result,
    'macro_f1_delta': round(full_result['macro_f1'] - reduced_result['macro_f1'], 4),
}
(RESULTS / 'feature_ablation_no_temporal.json').write_text(json.dumps(out, indent=2) + '\n', encoding='utf-8')

def print_report(name, result):
    print(f"\n=== {name}: per-class precision/recall/F1 ===")
    for cls in ['normal', 'congestion', 'degradation']:
        r = result['classification_report'][cls]
        print(f"  {cls:11s} precision={r['precision']:.2f} recall={r['recall']:.2f} f1={r['f1-score']:.2f}")
    print(f"  macro F1 = {result['macro_f1']:.4f}")
    print(f"  confusion matrix (rows=actual, cols=pred; 0=normal,1=congestion,2=degradation):")
    print(" ", np.array(result['confusion_matrix_labels_0_1_2']))


print(f"Train rows: {len(train_df)}  Test rows: {len(test_df)}")
print_report("Full feature set", full_result)
print_report("No-temporal-features set", reduced_result)
print(f"\nMacro F1 delta (full - reduced): {out['macro_f1_delta']:.4f}")
print(f"\nSaved to {RESULTS / 'feature_ablation_no_temporal.json'}")
