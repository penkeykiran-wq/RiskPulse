"""Real-time risk scorer with XGBoost, Isolation Forest, and SHAP explainability."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import shap
from sqlalchemy.orm import Session

from app.db.models import Customer, Transaction
from app.ml.features import (
    ARTIFACTS_DIR,
    FEATURE_NAMES,
    IMPOSSIBLE_TRAVEL_SPEED_KMH,
    ensure_utc,
    haversine_km,
)

IST = timezone(timedelta(hours=5, minutes=30))
MAX_SPEED_KMH = 20_000.0
MIN_TRAVEL_DIST_KM = 5.0  # Guard against same-city GPS jitter producing fake high speeds.


@dataclass
class ScoringResult:
    risk_score: float
    risk_level: str
    recommended_action: str
    ml_score: float
    anomaly_score: float
    features: dict[str, float]
    shap_factors: list[dict[str, Any]]
    geo_velocity: dict[str, Any]
    score_breakdown: dict[str, Any]


def classify_risk_level(risk_score: float) -> str:
    if risk_score < 40.0:
        return "LOW"
    if risk_score < 60.0:
        return "MEDIUM"
    if risk_score < 85.0:
        return "HIGH"
    return "CRITICAL"


def recommend_action(risk_level: str, detected_patterns: list[dict[str, Any]]) -> str:
    if risk_level == "LOW":
        return "APPROVE"
    if risk_level == "MEDIUM":
        return "MONITOR"
    if risk_level == "HIGH":
        has_network_ring = any(
            p.get("type") in {"FAN_IN_MULE_RING", "FAN_IN_FAN_OUT_RING"} for p in detected_patterns
        )
        return "MANUAL_REVIEW" if has_network_ring else "ADDITIONAL_AUTH"
    return "TEMPORARY_HOLD"


class RiskScorer:
    def __init__(self, artifacts_dir: Path = ARTIFACTS_DIR) -> None:
        self.artifacts_dir = artifacts_dir
        self._xgb_model: Any | None = None
        self._iforest: Any | None = None
        self._scaler: Any | None = None
        self._explainer: shap.TreeExplainer | None = None
        self._metadata: dict[str, Any] | None = None

    def load(self) -> None:
        xgb_path = self.artifacts_dir / "xgb_model.joblib"
        iforest_path = self.artifacts_dir / "isolation_forest.joblib"
        scaler_path = self.artifacts_dir / "scaler.joblib"
        meta_path = self.artifacts_dir / "metadata.json"

        missing = [str(p) for p in (xgb_path, iforest_path, scaler_path, meta_path) if not p.exists()]
        if missing:
            raise FileNotFoundError(
                f"ML artifacts missing ({', '.join(missing)}). Run `python -m app.ml.train` first."
            )

        self._xgb_model = joblib.load(xgb_path)
        self._iforest = joblib.load(iforest_path)
        self._scaler = joblib.load(scaler_path)
        self._metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        self._explainer = shap.TreeExplainer(self._xgb_model)

    def _ensure_loaded(self) -> None:
        if self._xgb_model is None or self._iforest is None or self._scaler is None or self._explainer is None:
            self.load()

    def compute_features_and_geo(
        self,
        db: Session,
        customer: Customer,
        txn: Transaction,
    ) -> tuple[dict[str, float], dict[str, Any]]:
        txn_ts = ensure_utc(txn.timestamp)
        window_10m = txn_ts - timedelta(minutes=10)
        window_1h = txn_ts - timedelta(hours=1)

        history_query = db.query(Transaction).filter(
            Transaction.customer_id == customer.id,
            Transaction.timestamp <= txn_ts,
        )
        if txn.id is not None:
            history_query = history_query.filter(Transaction.id != txn.id)

        recent_txns = (
            history_query.filter(Transaction.timestamp >= window_1h)
            .order_by(Transaction.timestamp.desc(), Transaction.id.desc())
            .all()
        )

        non_failed_1h = [t for t in recent_txns if t.status.upper() != "FAILED"]
        non_failed_10m = [t for t in non_failed_1h if ensure_utc(t.timestamp) >= window_10m]
        failed_10m = [
            t for t in recent_txns if t.status.upper() == "FAILED" and ensure_utc(t.timestamp) >= window_10m
        ]

        current_is_non_failed = 1 if txn.status.upper() != "FAILED" else 0
        txn_count_10m = float(len(non_failed_10m) + current_is_non_failed)
        txn_count_1h = float(len(non_failed_1h) + current_is_non_failed)
        failed_attempts_10m = float(len(failed_10m))

        amount = float(txn.amount)
        avg_amt = max(float(customer.avg_txn_amount), 1.0)
        amount_to_avg_ratio = amount / avg_amt
        is_new_device = 1.0 if txn.device_id != customer.typical_device_id else 0.0

        distance_from_home_km = haversine_km(
            float(customer.home_lat),
            float(customer.home_lon),
            float(txn.lat),
            float(txn.lon),
        )

        # Look for most recent prior non-failed txn (even if older than 1 hour) for travel speed.
        prev_txn = non_failed_1h[0] if non_failed_1h else None
        if prev_txn is None:
            prev_query = db.query(Transaction).filter(
                Transaction.customer_id == customer.id,
                Transaction.timestamp <= txn_ts,
                Transaction.status != "FAILED",
            )
            if txn.id is not None:
                prev_query = prev_query.filter(Transaction.id != txn.id)
            prev_txn = prev_query.order_by(Transaction.timestamp.desc(), Transaction.id.desc()).first()

        distance_from_prev_km = 0.0
        elapsed_minutes: float | None = None
        travel_speed_kmh = 0.0
        previous_city: str | None = None

        if prev_txn is not None:
            previous_city = prev_txn.city
            distance_from_prev_km = haversine_km(
                float(prev_txn.lat),
                float(prev_txn.lon),
                float(txn.lat),
                float(txn.lon),
            )
            elapsed_seconds = max((txn_ts - ensure_utc(prev_txn.timestamp)).total_seconds(), 0.0)
            elapsed_minutes = elapsed_seconds / 60.0
            if distance_from_prev_km >= MIN_TRAVEL_DIST_KM:
                elapsed_hours = max(elapsed_seconds / 3600.0, 1e-4)
                travel_speed_kmh = min(distance_from_prev_km / elapsed_hours, MAX_SPEED_KMH)

        hour_of_day = float(txn_ts.astimezone(IST).hour)

        features = {
            "amount": round(amount, 2),
            "amount_to_avg_ratio": round(amount_to_avg_ratio, 3),
            "txn_count_10m": txn_count_10m,
            "txn_count_1h": txn_count_1h,
            "is_new_device": is_new_device,
            "distance_from_home_km": round(distance_from_home_km, 2),
            "travel_speed_kmh": round(travel_speed_kmh, 2),
            "failed_attempts_10m": failed_attempts_10m,
            "hour_of_day": hour_of_day,
        }
        geo_velocity = {
            "distance_from_home_km": round(distance_from_home_km, 2),
            "distance_from_prev_km": round(distance_from_prev_km, 2),
            "elapsed_minutes": round(elapsed_minutes, 2) if elapsed_minutes is not None else None,
            "travel_speed_kmh": round(travel_speed_kmh, 2),
            "previous_city": previous_city,
            "is_impossible_travel": travel_speed_kmh > IMPOSSIBLE_TRAVEL_SPEED_KMH,
        }
        return features, geo_velocity

    def _extract_top_shap(self, X_row: pd.DataFrame, features: dict[str, float], top_k: int = 5) -> list[dict[str, Any]]:
        assert self._explainer is not None
        raw_values = self._explainer.shap_values(X_row)

        if isinstance(raw_values, list):
            # Binary classifiers may return [class_0_array, class_1_array].
            row_shap = np.asarray(raw_values[-1])[0]
        else:
            arr = np.asarray(raw_values)
            if arr.ndim == 3:
                row_shap = arr[0, :, -1]
            elif arr.ndim == 2:
                row_shap = arr[0]
            else:
                row_shap = arr

        factors = [
            {
                "feature": name,
                "value": float(features[name]),
                "shap_value": round(float(val), 4),
                "direction": "increases_risk" if float(val) >= 0.0 else "decreases_risk",
            }
            for name, val in zip(FEATURE_NAMES, row_shap, strict=True)
        ]
        factors.sort(key=lambda item: abs(item["shap_value"]), reverse=True)
        return factors[: max(3, min(top_k, 5))]

    def _compute_flag_score(self, features: dict[str, float]) -> tuple[float, list[str]]:
        score = 0.0
        flags: list[str] = []

        if features["is_new_device"] >= 1.0:
            score += 25.0
            flags.append("NEW_DEVICE")
        if features["amount_to_avg_ratio"] >= 5.0:
            score += 25.0
            flags.append("HIGH_AMOUNT_RATIO")
        if features["txn_count_10m"] >= 4.0:
            score += 25.0
            flags.append("HIGH_VELOCITY_10M")
        if features["travel_speed_kmh"] > IMPOSSIBLE_TRAVEL_SPEED_KMH:
            score += 45.0
            flags.append("IMPOSSIBLE_TRAVEL")
        if features["failed_attempts_10m"] >= 2.0:
            score += 20.0
            flags.append("RECENT_FAILED_ATTEMPTS")

        return min(score, 100.0), flags

    def score_transaction(
        self,
        db: Session,
        customer: Customer,
        txn: Transaction,
        network_result: dict[str, Any] | None = None,
    ) -> ScoringResult:
        self._ensure_loaded()
        assert self._xgb_model is not None
        assert self._iforest is not None
        assert self._scaler is not None
        assert self._metadata is not None

        features, geo_velocity = self.compute_features_and_geo(db, customer, txn)
        X_row = pd.DataFrame([[features[name] for name in FEATURE_NAMES]], columns=FEATURE_NAMES, dtype=float)

        ml_score = float(np.clip(self._xgb_model.predict_proba(X_row)[0, 1], 0.0, 1.0))

        X_scaled = self._scaler.transform(X_row)
        raw_if = float(self._iforest.decision_function(X_scaled)[0])
        calibration = self._metadata["calibration"]
        normal_anchor = float(calibration["normal_anchor_raw"])
        anomaly_floor = float(calibration["anomaly_floor_raw"])
        anomaly_score = float(np.clip((normal_anchor - raw_if) / max(normal_anchor - anomaly_floor, 1e-6), 0.0, 1.0))

        shap_factors = self._extract_top_shap(X_row, features, top_k=5)
        flag_score, triggered_flags = self._compute_flag_score(features)

        network_risk_score = float(network_result.get("network_risk_score", 0.0)) if network_result else 0.0
        detected_patterns = list(network_result.get("detected_patterns", [])) if network_result else []

        ml_component = 0.45 * (ml_score * 100.0)
        anomaly_component = 0.20 * (anomaly_score * 100.0)
        weighted_base = ml_component + anomaly_component + (0.15 * flag_score) + (0.20 * network_risk_score)

        final_score = weighted_base
        escalation_floor_applied: str | None = None

        if network_risk_score >= 70.0:
            network_floor = 65.0 + 0.30 * (network_risk_score - 70.0)
            if network_floor > final_score:
                final_score = network_floor
                escalation_floor_applied = "NETWORK_RISK_FLOOR"

        if geo_velocity["is_impossible_travel"]:
            travel_floor = 68.0
            if travel_floor > final_score:
                final_score = travel_floor
                escalation_floor_applied = "IMPOSSIBLE_TRAVEL_FLOOR"

        final_score = round(float(np.clip(final_score, 0.0, 100.0)), 2)
        risk_level = classify_risk_level(final_score)
        recommended_action = recommend_action(risk_level, detected_patterns)

        return ScoringResult(
            risk_score=final_score,
            risk_level=risk_level,
            recommended_action=recommended_action,
            ml_score=round(ml_score, 4),
            anomaly_score=round(anomaly_score, 4),
            features=features,
            shap_factors=shap_factors,
            geo_velocity=geo_velocity,
            score_breakdown={
                "ml_component": round(ml_component, 2),
                "anomaly_component": round(anomaly_component, 2),
                "flag_score": round(flag_score, 2),
                "network_risk_score": round(network_risk_score, 2),
                "weighted_base_score": round(weighted_base, 2),
                "escalation_floor_applied": escalation_floor_applied,
                "triggered_flags": triggered_flags,
            },
        )


risk_scorer = RiskScorer()
