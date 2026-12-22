"""Synthetic Indian UPI/banking dataset generator and Phase 2 model trainer.

Trains:
1. XGBoost binary classifier on raw features (keeps SHAP values in original units).
2. Scikit-learn IsolationForest on StandardScaler-transformed normal baseline rows.

Saves artifacts to backend/app/ml/artifacts/:
- xgb_model.joblib
- isolation_forest.joblib
- scaler.joblib
- metadata.json
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from app.ml.features import ARTIFACTS_DIR, FEATURE_NAMES


def _sample_hours(rng: np.random.Generator, count: int, night_heavy: bool = False) -> np.ndarray:
    """Sample integer hours 0..23 weighted toward daytime UPI usage or late-night fraud."""
    if night_heavy:
        weights = np.array(
            [
                6, 7, 7, 6, 4, 3,  # 00-05
                2, 2, 3, 4, 4, 4,  # 06-11
                4, 4, 4, 4, 4, 4,  # 12-17
                5, 5, 5, 5, 6, 6,  # 18-23
            ],
            dtype=float,
        )
    else:
        weights = np.array(
            [
                0.8, 0.5, 0.3, 0.3, 0.5, 1.0,  # 00-05
                2.0, 3.5, 5.5, 7.0, 7.5, 8.0,  # 06-11
                8.5, 7.5, 7.0, 6.5, 7.0, 8.0,  # 12-17
                9.0, 9.5, 8.5, 6.5, 3.5, 1.5,  # 18-23
            ],
            dtype=float,
        )
    weights /= weights.sum()
    return rng.choice(np.arange(24), size=count, p=weights)


def generate_synthetic_dataset(n_samples: int = 5000, seed: int = 42) -> pd.DataFrame:
    """Generate ~5,000 realistic synthetic Indian UPI/banking transactions."""
    rng = np.random.default_rng(seed)

    # Target ~92% normal, ~8% labeled fraud across Scenarios 1, 2, and 3.
    n_s1 = int(round(n_samples * 0.032))  # ~160 high-value burst from new device
    n_s2 = int(round(n_samples * 0.024))  # ~120 rapid fan-in/fan-out mule activity
    n_s3 = int(round(n_samples * 0.024))  # ~120 impossible travel > 800 km/h
    n_normal = n_samples - (n_s1 + n_s2 + n_s3)
    n_hard_neg = int(round(n_normal * 0.03))
    n_base_normal = n_normal - n_hard_neg

    # --- Normal baseline Indian UPI/banking behavior ---
    base_avg = rng.uniform(250.0, 2500.0, size=n_base_normal)
    base_ratio = np.clip(rng.lognormal(mean=-0.05, sigma=0.55, size=n_base_normal), 0.1, 3.8)
    base_amount = np.round(np.clip(base_avg * base_ratio, 20.0, 20000.0), 2)
    base_c10m = rng.choice([1, 2, 3], size=n_base_normal, p=[0.74, 0.21, 0.05])
    base_c1h = np.maximum(base_c10m, base_c10m + rng.poisson(1.5, size=n_base_normal))
    base_c1h = np.clip(base_c1h, 1, 8)
    base_new_dev = rng.binomial(1, 0.03, size=n_base_normal)
    base_dist_home = np.round(np.clip(rng.exponential(scale=12.0, size=n_base_normal), 0.0, 180.0), 2)
    base_speed = np.round(np.clip(rng.exponential(scale=18.0, size=n_base_normal), 0.0, 120.0), 2)
    base_failed = rng.choice([0, 1], size=n_base_normal, p=[0.95, 0.05])
    base_hour = _sample_hours(rng, n_base_normal, night_heavy=False)

    normal_df = pd.DataFrame(
        {
            "amount": base_amount,
            "amount_to_avg_ratio": np.round(base_ratio, 3),
            "txn_count_10m": base_c10m,
            "txn_count_1h": base_c1h,
            "is_new_device": base_new_dev,
            "distance_from_home_km": base_dist_home,
            "travel_speed_kmh": base_speed,
            "failed_attempts_10m": base_failed,
            "hour_of_day": base_hour,
            "label": 0,
            "scenario": "normal",
        }
    )

    # --- Hard negatives: legitimate edge cases (rent/bill, domestic flight, new phone) ---
    hn_type = rng.choice([0, 1, 2], size=n_hard_neg)
    hn_ratio = np.where(hn_type == 0, rng.uniform(3.0, 6.0, n_hard_neg), rng.uniform(0.3, 2.0, n_hard_neg))
    hn_amount = np.where(
        hn_type == 0,
        np.round(rng.uniform(8000.0, 30000.0, n_hard_neg), 2),
        np.round(rng.uniform(150.0, 4000.0, n_hard_neg), 2),
    )
    hn_c10m = rng.choice([1, 2], size=n_hard_neg, p=[0.85, 0.15])
    hn_c1h = np.maximum(hn_c10m, hn_c10m + rng.choice([0, 1, 2], size=n_hard_neg))
    hn_new_dev = np.where(hn_type == 2, 1, 0)
    hn_dist_home = np.where(
        hn_type == 1,
        np.round(rng.uniform(250.0, 1400.0, n_hard_neg), 2),
        np.round(rng.uniform(0.0, 30.0, n_hard_neg), 2),
    )
    hn_speed = np.where(
        hn_type == 1,
        np.round(rng.uniform(220.0, 720.0, n_hard_neg), 2),
        np.round(rng.uniform(0.0, 60.0, n_hard_neg), 2),
    )
    hn_failed = np.zeros(n_hard_neg, dtype=int)
    hn_hour = _sample_hours(rng, n_hard_neg, night_heavy=False)

    hard_neg_df = pd.DataFrame(
        {
            "amount": hn_amount,
            "amount_to_avg_ratio": np.round(hn_ratio, 3),
            "txn_count_10m": hn_c10m,
            "txn_count_1h": hn_c1h,
            "is_new_device": hn_new_dev,
            "distance_from_home_km": hn_dist_home,
            "travel_speed_kmh": hn_speed,
            "failed_attempts_10m": hn_failed,
            "hour_of_day": hn_hour,
            "label": 0,
            "scenario": "normal_edge",
        }
    )

    # --- Scenario 1: Unusual high-value burst from a new device ---
    s1_avg = rng.uniform(300.0, 3000.0, size=n_s1)
    s1_ratio = rng.uniform(6.0, 45.0, size=n_s1)
    s1_amount = np.round(np.clip(s1_avg * s1_ratio, 20000.0, 250000.0), 2)
    s1_c10m = rng.integers(3, 11, size=n_s1)
    s1_c1h = np.maximum(s1_c10m, s1_c10m + rng.integers(1, 10, size=n_s1))
    s1_new_dev = np.ones(n_s1, dtype=int)
    s1_dist_home = np.round(rng.uniform(10.0, 450.0, size=n_s1), 2)
    s1_speed = np.round(rng.uniform(0.0, 250.0, size=n_s1), 2)
    s1_failed = rng.choice([0, 1, 2, 3, 4, 5], size=n_s1, p=[0.10, 0.20, 0.25, 0.25, 0.12, 0.08])
    s1_hour = _sample_hours(rng, n_s1, night_heavy=True)

    s1_df = pd.DataFrame(
        {
            "amount": s1_amount,
            "amount_to_avg_ratio": np.round(s1_ratio, 3),
            "txn_count_10m": s1_c10m,
            "txn_count_1h": s1_c1h,
            "is_new_device": s1_new_dev,
            "distance_from_home_km": s1_dist_home,
            "travel_speed_kmh": s1_speed,
            "failed_attempts_10m": s1_failed,
            "hour_of_day": s1_hour,
            "label": 1,
            "scenario": "scenario_1_high_value_new_device_burst",
        }
    )

    # --- Scenario 2: Rapid fan-in / fan-out transfers (money mule activity) ---
    s2_amount = np.round(rng.uniform(10000.0, 120000.0, size=n_s2), 2)
    s2_ratio = rng.uniform(3.5, 22.0, size=n_s2)
    s2_c10m = rng.integers(4, 13, size=n_s2)
    s2_c1h = np.maximum(s2_c10m, s2_c10m + rng.integers(4, 15, size=n_s2))
    s2_new_dev = rng.binomial(1, 0.60, size=n_s2)
    s2_dist_home = np.round(rng.uniform(5.0, 350.0, size=n_s2), 2)
    s2_speed = np.round(rng.uniform(0.0, 180.0, size=n_s2), 2)
    s2_failed = rng.choice([0, 1, 2, 3], size=n_s2, p=[0.40, 0.30, 0.20, 0.10])
    s2_hour = _sample_hours(rng, n_s2, night_heavy=True)

    s2_df = pd.DataFrame(
        {
            "amount": s2_amount,
            "amount_to_avg_ratio": np.round(s2_ratio, 3),
            "txn_count_10m": s2_c10m,
            "txn_count_1h": s2_c1h,
            "is_new_device": s2_new_dev,
            "distance_from_home_km": s2_dist_home,
            "travel_speed_kmh": s2_speed,
            "failed_attempts_10m": s2_failed,
            "hour_of_day": s2_hour,
            "label": 1,
            "scenario": "scenario_2_rapid_fan_in_out",
        }
    )

    # --- Scenario 3: Impossible travel speeds (> 800 km/h) ---
    s3_amount = np.round(rng.uniform(2500.0, 150000.0, size=n_s3), 2)
    s3_ratio = rng.uniform(1.8, 20.0, size=n_s3)
    s3_c10m = rng.integers(1, 5, size=n_s3)
    s3_c1h = np.maximum(s3_c10m, s3_c10m + rng.integers(1, 5, size=n_s3))
    s3_new_dev = rng.binomial(1, 0.65, size=n_s3)
    s3_dist_home = np.round(rng.uniform(550.0, 2500.0, size=n_s3), 2)
    s3_speed = np.round(rng.uniform(850.0, 6000.0, size=n_s3), 2)
    s3_failed = rng.choice([0, 1, 2], size=n_s3, p=[0.60, 0.25, 0.15])
    s3_hour = _sample_hours(rng, n_s3, night_heavy=False)

    s3_df = pd.DataFrame(
        {
            "amount": s3_amount,
            "amount_to_avg_ratio": np.round(s3_ratio, 3),
            "txn_count_10m": s3_c10m,
            "txn_count_1h": s3_c1h,
            "is_new_device": s3_new_dev,
            "distance_from_home_km": s3_dist_home,
            "travel_speed_kmh": s3_speed,
            "failed_attempts_10m": s3_failed,
            "hour_of_day": s3_hour,
            "label": 1,
            "scenario": "scenario_3_impossible_travel",
        }
    )

    df = pd.concat([normal_df, hard_neg_df, s1_df, s2_df, s3_df], ignore_index=True)
    df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    return df


def train_and_save(artifacts_dir: Path = ARTIFACTS_DIR, n_samples: int = 5000, seed: int = 42) -> dict[str, Any]:
    """Generate synthetic data, train XGBoost + IsolationForest, and persist artifacts."""
    df = generate_synthetic_dataset(n_samples=n_samples, seed=seed)

    # Strict data quality check before splitting.
    feature_values = df[FEATURE_NAMES]
    if feature_values.isna().any().any():
        raise ValueError("Synthetic dataset contains NaN values")
    if not np.isfinite(feature_values.to_numpy(dtype=float)).all():
        raise ValueError("Synthetic dataset contains infinite values")

    X = df[FEATURE_NAMES].astype(float)
    y = df["label"].astype(int)
    scenarios = df["scenario"]

    # Split BEFORE fitting any preprocessing/scaling pipelines to prevent leakage.
    X_train, X_test, y_train, y_test, _, scen_test = train_test_split(
        X,
        y,
        scenarios,
        test_size=0.2,
        stratify=y,
        random_state=seed,
    )

    # 1. XGBoost classifier on raw unscaled features (gives exact-unit SHAP values).
    n_neg = int((y_train == 0).sum())
    n_pos = int((y_train == 1).sum())
    scale_pos_weight = n_neg / max(n_pos, 1)

    xgb_model = XGBClassifier(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.08,
        subsample=0.85,
        colsample_bytree=0.85,
        eval_metric="logloss",
        scale_pos_weight=scale_pos_weight,
        random_state=seed,
        n_jobs=1,
    )
    xgb_model.fit(X_train, y_train)

    y_prob = xgb_model.predict_proba(X_test)[:, 1]
    y_pred = (y_prob >= 0.5).astype(int)
    cm = confusion_matrix(y_test, y_pred)

    per_scenario_recall: dict[str, float] = {}
    for scen_name in sorted(scen_test.unique()):
        if scen_name.startswith("scenario_"):
            mask = scen_test == scen_name
            per_scenario_recall[scen_name] = round(float(y_pred[mask.to_numpy()].mean()), 4)

    xgb_metrics = {
        "precision": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
        "pr_auc": round(float(average_precision_score(y_test, y_prob)), 4),
        "confusion_matrix": cm.tolist(),
        "per_scenario_recall": per_scenario_recall,
    }

    # 2. StandardScaler + IsolationForest fit strictly on NORMAL baseline training rows.
    X_train_normal = X_train.loc[y_train == 0]
    X_train_fraud = X_train.loc[y_train == 1]

    scaler = StandardScaler()
    X_train_normal_scaled = scaler.fit_transform(X_train_normal)
    X_train_fraud_scaled = scaler.transform(X_train_fraud)
    X_test_scaled = scaler.transform(X_test)

    iforest = IsolationForest(
        n_estimators=200,
        contamination=0.05,
        random_state=seed,
        n_jobs=1,
    )
    iforest.fit(X_train_normal_scaled)

    # Derive calibration anchors from TRAINING split only (keep X_test strictly held out).
    train_normal_raw = iforest.decision_function(X_train_normal_scaled)
    train_fraud_raw = iforest.decision_function(X_train_fraud_scaled)
    normal_anchor = float(np.percentile(train_normal_raw, 50))
    anomaly_floor = float(np.percentile(train_fraud_raw, 10))
    if normal_anchor <= anomaly_floor:
        anomaly_floor = float(train_normal_raw.min() - 0.1)

    test_raw = iforest.decision_function(X_test_scaled)
    test_anomaly_scores = np.clip((normal_anchor - test_raw) / max(normal_anchor - anomaly_floor, 1e-6), 0.0, 1.0)
    iforest_metrics = {
        "roc_auc": round(float(roc_auc_score(y_test, test_anomaly_scores)), 4),
        "normal_mean_anomaly_score": round(float(test_anomaly_scores[y_test.to_numpy() == 0].mean()), 4),
        "fraud_mean_anomaly_score": round(float(test_anomaly_scores[y_test.to_numpy() == 1].mean()), 4),
        "normal_anchor_raw": round(normal_anchor, 6),
        "anomaly_floor_raw": round(anomaly_floor, 6),
    }

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(xgb_model, artifacts_dir / "xgb_model.joblib")
    joblib.dump(iforest, artifacts_dir / "isolation_forest.joblib")
    joblib.dump(scaler, artifacts_dir / "scaler.joblib")

    metadata: dict[str, Any] = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "n_samples": n_samples,
        "train_size": int(len(X_train)),
        "test_size": int(len(X_test)),
        "class_distribution": {
            "normal": int((y == 0).sum()),
            "fraud": int((y == 1).sum()),
        },
        "scenario_counts": {k: int(v) for k, v in scenarios.value_counts().to_dict().items()},
        "feature_names": FEATURE_NAMES,
        "xgb_metrics": xgb_metrics,
        "isolation_forest_metrics": iforest_metrics,
        "calibration": {
            "normal_anchor_raw": normal_anchor,
            "anomaly_floor_raw": anomaly_floor,
        },
    }
    (artifacts_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


if __name__ == "__main__":
    result = train_and_save()
    print(json.dumps(result, indent=2))
