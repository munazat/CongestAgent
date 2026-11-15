"""Train the classifier (same as train_classifier.py) and persist it so the
live decision-logic experiment can load it without retraining."""
import pandas as pd
import numpy as np
import joblib
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.preprocessing import MinMaxScaler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
df = pd.read_csv(ROOT / 'data' / 'processed' / 'dataset_v2.csv')
FEATURES = ['offered_rate_mbps', 'traffic_packets', 'avg_rtt_ms',
            'rtt_delta1', 'rtt_delta2', 'rtt_variance_w3',
            'rate_delta1', 'rate_util_ratio']

scaler = MinMaxScaler()
X = scaler.fit_transform(df[FEATURES])
y = df['label']

clf = GradientBoostingClassifier(random_state=42, n_estimators=100, max_depth=3)
clf.fit(X, y)

joblib.dump({'model': clf, 'scaler': scaler, 'features': FEATURES},
            ROOT / 'models' / 'perception_model.joblib')
print("Saved perception_model.joblib. Trained on", len(df), "rows.")
