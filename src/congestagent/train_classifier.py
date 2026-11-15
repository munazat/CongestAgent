import pandas as pd
import numpy as np
import json
from pathlib import Path
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.preprocessing import MinMaxScaler

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATASET = PROJECT_ROOT / 'data' / 'processed' / 'dataset_v2.csv'
RESULTS = PROJECT_ROOT / 'results' / 'classifier'
RESULTS.mkdir(parents=True, exist_ok=True)
df = pd.read_csv(DATASET)

FEATURES = ['offered_rate_mbps', 'traffic_packets', 'avg_rtt_ms',
            'rtt_delta1', 'rtt_delta2', 'rtt_variance_w3',
            'rate_delta1', 'rate_util_ratio']

# split BY RUN, not by random row, so no run leaks across train/test
runs = df[['scenario', 'run_id']].drop_duplicates()
rng = np.random.RandomState(42)
test_runs = []
for scenario, grp in runs.groupby('scenario'):
    ids = grp['run_id'].tolist()
    rng.shuffle(ids)
    n_test = max(1, len(ids) // 4)  # ~25% of runs held out per class
    test_runs.extend([(scenario, r) for r in ids[:n_test]])

df['is_test'] = df.apply(lambda row: (row['scenario'], row['run_id']) in test_runs, axis=1)
train_df = df[~df['is_test']]
test_df = df[df['is_test']]

print(f"Train rows: {len(train_df)}  Test rows: {len(test_df)}")
print(f"Test runs held out: {sorted(test_runs)}")

scaler = MinMaxScaler()
X_train = scaler.fit_transform(train_df[FEATURES])
X_test = scaler.transform(test_df[FEATURES])
y_train = train_df['label']
y_test = test_df['label']

clf = GradientBoostingClassifier(random_state=42, n_estimators=100, max_depth=3)
clf.fit(X_train, y_train)

pred = clf.predict(X_test)
report = classification_report(y_test, pred, target_names=['normal', 'congestion', 'degradation'],
                               zero_division=0, output_dict=True)
matrix = confusion_matrix(y_test, pred, labels=[0, 1, 2])
metrics = {
    'dataset': str(DATASET.relative_to(PROJECT_ROOT)),
    'feature_columns': FEATURES,
    'split': 'held-out runs, grouped by scenario; scaler fit only on training rows',
    'train_rows': int(len(train_df)),
    'test_rows': int(len(test_df)),
    'held_out_runs': [{'scenario': s, 'run_id': str(run_id)} for s, run_id in sorted(test_runs)],
    'macro_f1': float(f1_score(y_test, pred, average='macro')),
    'classification_report': report,
    'confusion_matrix_labels_0_1_2': matrix.tolist(),
    'feature_importances': {feat: float(imp) for feat, imp in zip(FEATURES, clf.feature_importances_)},
}
(RESULTS / 'heldout_metrics.json').write_text(json.dumps(metrics, indent=2) + '\n', encoding='utf-8')
pd.DataFrame({'scenario': test_df['scenario'], 'run_id': test_df['run_id'],
              'window_start': test_df['window_start'], 'actual': y_test, 'predicted': pred
              }).to_csv(RESULTS / 'heldout_predictions.csv', index=False)
print("\n=== Classification report (held-out runs, never seen in training) ===")
print(classification_report(y_test, pred, target_names=['normal', 'congestion', 'degradation'], zero_division=0))
print("Macro F1:", round(f1_score(y_test, pred, average='macro'), 4))

print("\n=== Feature importances ===")
for feat, imp in sorted(zip(FEATURES, clf.feature_importances_), key=lambda x: -x[1]):
    print(f"  {feat}: {imp:.4f}")
print(f"Saved held-out metrics and predictions to {RESULTS}")
