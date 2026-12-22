"""Python tool functions invoked by Google ADK fraud investigation agents.

Each tool opens and closes its own short-lived SQLAlchemy session so concurrent
invocations inside ADK's ParallelAgent never share a single database Session.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_

from app.db.database import SessionLocal
from app.db.models import Customer, Transaction
from app.graph.network import network_analyzer
from app.ml.features import ensure_utc
from app.ml.scorer import IST, risk_scorer


def get_customer_behavior_profile(customer_id: str) -> dict[str, Any]:
    """Query PostgreSQL for a customer's 30/90-day spending baseline, hours, cities, and devices.

    Args:
        customer_id: Numeric customer ID (may be passed as a string, e.g. "12").

    Returns:
        Dictionary summarizing 30/90-day average transaction amounts, typical IST
        UPI hours, usual cities, registered/seen device IDs, and phone metadata.
    """
    raw_id = str(customer_id).removeprefix("acct:").strip()
    try:
        cid = int(raw_id)
    except ValueError:
        return {"error": f"Invalid customer_id: {customer_id!r}"}

    with SessionLocal() as db:
        customer = db.get(Customer, cid)
        if customer is None:
            return {"error": f"Customer {cid} not found"}

        all_txns = (
            db.query(Transaction)
            .filter(Transaction.customer_id == cid)
            .order_by(Transaction.timestamp.desc(), Transaction.id.desc())
            .all()
        )
        now = datetime.now(timezone.utc)
        anchor_ts = max(ensure_utc(all_txns[0].timestamp), now) if all_txns else now
        cutoff_30d = anchor_ts - timedelta(days=30)
        cutoff_90d = anchor_ts - timedelta(days=90)

        non_failed_90d = [
            t
            for t in all_txns
            if t.status.upper() != "FAILED" and ensure_utc(t.timestamp) >= cutoff_90d
        ]
        non_failed_30d = [t for t in non_failed_90d if ensure_utc(t.timestamp) >= cutoff_30d]

        avg_30d = (
            round(sum(float(t.amount) for t in non_failed_30d) / len(non_failed_30d), 2)
            if non_failed_30d
            else float(customer.avg_txn_amount)
        )
        avg_90d = (
            round(sum(float(t.amount) for t in non_failed_90d) / len(non_failed_90d), 2)
            if non_failed_90d
            else float(customer.avg_txn_amount)
        )

        # Prefer completed/non-flagged transactions for baseline hours/cities when available.
        baseline_txns = [t for t in non_failed_90d if t.status.upper() != "FLAGGED"] or non_failed_90d
        hour_counts = Counter(ensure_utc(t.timestamp).astimezone(IST).hour for t in baseline_txns)
        city_counts = Counter(t.city for t in baseline_txns)
        device_counts = Counter(t.device_id for t in all_txns)
        registered_devices = sorted({customer.typical_device_id, *device_counts.keys()})

        return {
            "customer_id": str(customer.id),
            "name": customer.name,
            "home_city": customer.home_city,
            "baseline_avg_txn_amount": round(float(customer.avg_txn_amount), 2),
            "avg_amount_30d": avg_30d,
            "avg_amount_90d": avg_90d,
            "txn_count_30d": len(non_failed_30d),
            "txn_count_90d": len(non_failed_90d),
            "typical_upi_hours_ist": [h for h, _ in hour_counts.most_common(5)],
            "usual_cities": [c for c, _ in city_counts.most_common(5)],
            "typical_device_id": customer.typical_device_id,
            "registered_device_ids": registered_devices,
            "device_usage_counts": dict(device_counts),
            "phone": getattr(customer, "phone", None),
        }


def analyze_geo_and_velocity(transaction_id: str) -> dict[str, Any]:
    """Compute Haversine distance, required travel speed (km/h), and burst counts for a transaction.

    Args:
        transaction_id: Numeric transaction ID (may be passed as a string, e.g. "42").

    Returns:
        Dictionary with home/previous distances, elapsed minutes, travel speed in km/h,
        impossible-travel flag, 10-minute/1-hour burst counts, failed attempts, and device flag.
    """
    try:
        tid = int(str(transaction_id).strip())
    except ValueError:
        return {"error": f"Invalid transaction_id: {transaction_id!r}"}

    with SessionLocal() as db:
        txn = db.get(Transaction, tid)
        if txn is None:
            return {"error": f"Transaction {tid} not found"}
        customer = db.get(Customer, txn.customer_id)
        if customer is None:
            return {"error": f"Customer {txn.customer_id} not found for transaction {tid}"}

        features, geo = risk_scorer.compute_features_and_geo(db, customer, txn)
        return {
            "transaction_id": str(txn.id),
            "customer_id": str(customer.id),
            "amount": float(txn.amount),
            "current_city": txn.city,
            "previous_city": geo["previous_city"],
            "distance_from_home_km": geo["distance_from_home_km"],
            "distance_from_prev_km": geo["distance_from_prev_km"],
            "elapsed_minutes": geo["elapsed_minutes"],
            "travel_speed_kmh": geo["travel_speed_kmh"],
            "is_impossible_travel": geo["is_impossible_travel"],
            "txn_count_10m": int(features["txn_count_10m"]),
            "txn_count_1h": int(features["txn_count_1h"]),
            "failed_attempts_10m": int(features["failed_attempts_10m"]),
            "is_new_device": bool(features["is_new_device"] >= 1.0),
            "hour_of_day_ist": int(features["hour_of_day"]),
        }


def inspect_fraud_network(account_id: str) -> dict[str, Any]:
    """Run the Phase 2 NetworkX analyzer for an account to expose mule rings and shared devices.

    Args:
        account_id: Customer ID or receiver account ID (with or without 'acct:' prefix).

    Returns:
        Dictionary containing linked accounts, shared devices, detected fan-in/fan-out or
        shared-device patterns, network_risk_score, and the JSON subgraph (nodes, edges).
    """
    clean_id = str(account_id).removeprefix("acct:").strip()
    if not clean_id:
        return {"error": "Empty account_id"}

    with SessionLocal() as db:
        filters = [Transaction.receiver_id == clean_id]
        if clean_id.isdigit():
            filters.append(Transaction.customer_id == int(clean_id))

        txn = (
            db.query(Transaction)
            .filter(or_(*filters))
            .order_by(Transaction.timestamp.desc(), Transaction.id.desc())
            .first()
        )
        if txn is None:
            return {
                "account_id": clean_id,
                "linked_accounts": [],
                "shared_devices": [],
                "detected_patterns": [],
                "network_risk_score": 0.0,
                "nodes": [],
                "edges": [],
                "message": "No transactions found for account_id",
            }

        net = network_analyzer.analyze_transaction(db, txn)
        self_node = f"acct:{clean_id}"
        linked_accounts = sorted(
            n["id"]
            for n in net["nodes"]
            if n.get("type") == "Account" and n["id"] != self_node
        )
        shared_devices = sorted(
            p["device_id"]
            for p in net["detected_patterns"]
            if p.get("type") == "SHARED_DEVICE_CLUSTER"
        )
        return {
            "account_id": clean_id,
            "anchor_transaction_id": str(txn.id),
            "linked_accounts": linked_accounts,
            "shared_devices": shared_devices,
            "detected_patterns": net["detected_patterns"],
            "network_risk_score": net["network_risk_score"],
            "nodes": net["nodes"],
            "edges": net["edges"],
        }


def check_institutional_policy(risk_score: float, patterns: list[str]) -> dict[str, Any]:
    """Map risk score and detected fraud patterns to institutional response policy.

    Tiers:
        < 40: APPROVE
        40-59.99: MONITOR
        60-79.99: Step-Up MFA / OTP
        80-89.99: Temporary Hold + Manual Review
        >= 90: Block Account & Escalate to Fraud Team

    Args:
        risk_score: Calibrated Dynamic Risk Score in [0, 100].
        patterns: List of triggered risk/network indicators (e.g. ["FAN_IN_MULE_RING"]).

    Returns:
        Dictionary with risk_tier, policy_action, action_code, mandatory_steps, and notes.
    """
    score = float(risk_score)
    normalized_patterns = [str(p).upper().strip() for p in (patterns or [])]

    if score >= 90.0:
        tier = "CRITICAL"
        action_code = "BLOCK_AND_ESCALATE"
        policy_action = "Block Account & Escalate to Fraud Team"
        mandatory_steps = [
            "Block outbound transfers immediately",
            "Freeze implicated session/device tokens",
            "Create priority escalation ticket for Fraud Investigation Team",
        ]
    elif score >= 80.0:
        tier = "HIGH_SEVERE"
        action_code = "TEMPORARY_HOLD_MANUAL_REVIEW"
        policy_action = "Temporary Hold + Manual Review"
        mandatory_steps = [
            "Place temporary hold on transaction settlement",
            "Assign case to fraud analyst queue for manual review",
            "Verify beneficiary relationship and recent device changes",
        ]
    elif score >= 60.0:
        tier = "HIGH"
        action_code = "STEP_UP_MFA"
        policy_action = "Step-Up MFA / OTP"
        mandatory_steps = [
            "Require Step-Up MFA / OTP verification before completing transfer",
            "Notify customer via registered SMS/email channel",
        ]
    elif score >= 40.0:
        tier = "MEDIUM"
        action_code = "MONITOR"
        policy_action = "Passive Monitoring"
        mandatory_steps = ["Allow with enhanced monitoring for 24 hours"]
    else:
        tier = "LOW"
        action_code = "APPROVE"
        policy_action = "Approve Transaction"
        mandatory_steps = ["Proceed with standard settlement"]

    notes: list[str] = []
    if any("FAN_IN" in p or "MULE" in p for p in normalized_patterns):
        notes.append("Coordinated mule/fan-in pattern detected: review beneficiary hub and linked senders together.")
        if action_code == "STEP_UP_MFA":
            notes.append("Policy override recommended: escalate to Manual Review alongside hub-account screening.")
    if any("SHARED_DEVICE" in p for p in normalized_patterns):
        notes.append("Shared device cluster detected: check KYC/SIM binding across linked accounts.")
    if any("IMPOSSIBLE_TRAVEL" in p for p in normalized_patterns):
        notes.append("Impossible travel detected: require out-of-band OTP and re-verify active device session.")
    if any("NEW_DEVICE" in p for p in normalized_patterns):
        notes.append("New device observed: enforce cooling-off limit for high-value UPI transfers.")

    return {
        "risk_score": round(score, 2),
        "risk_tier": tier,
        "action_code": action_code,
        "policy_action": policy_action,
        "patterns_evaluated": normalized_patterns,
        "mandatory_steps": mandatory_steps,
        "policy_notes": notes,
    }
