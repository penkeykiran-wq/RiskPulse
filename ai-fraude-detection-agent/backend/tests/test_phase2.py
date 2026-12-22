"""Phase 2 end-to-end verification tests against PostgreSQL 16 and trained ML artifacts."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.db.database import SessionLocal
from app.db.models import Customer, FraudAlert, Transaction
from app.graph.network import network_analyzer
from app.main import app
from app.ml.features import ARTIFACTS_DIR


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db_session():
    session = SessionLocal()
    created_customer_ids: list[int] = []

    def _create_customer(**kwargs) -> Customer:
        tag = uuid.uuid4().hex[:8]
        defaults = {
            "name": f"Test User {tag}",
            "home_city": "Bengaluru",
            "home_lat": 12.9716,
            "home_lon": 77.5946,
            "avg_txn_amount": Decimal("450.00"),
            "typical_device_id": f"dev-normal-{tag}",
            "phone": None,
        }
        defaults.update(kwargs)
        cust = Customer(**defaults)
        session.add(cust)
        session.commit()
        session.refresh(cust)
        created_customer_ids.append(cust.id)
        return cust

    try:
        yield session, _create_customer
    finally:
        session.rollback()
        if created_customer_ids:
            # Cascades to transactions, fraud_alerts, and analyst_feedback.
            session.query(Customer).filter(Customer.id.in_(created_customer_ids)).delete(
                synchronize_session=False
            )
            session.commit()
        session.close()


def test_health_ok(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "connected"}


def test_artifacts_and_metrics_exist() -> None:
    for filename in ("xgb_model.joblib", "isolation_forest.joblib", "scaler.joblib", "metadata.json"):
        assert (ARTIFACTS_DIR / filename).is_file(), f"Missing artifact: {filename}"

    metadata = json.loads((ARTIFACTS_DIR / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["xgb_metrics"]["roc_auc"] >= 0.95
    assert metadata["xgb_metrics"]["f1"] >= 0.85
    assert metadata["isolation_forest_metrics"]["roc_auc"] >= 0.80


def test_normal_upi_scores_low(client: TestClient, db_session) -> None:
    session, create_customer = db_session
    cust = create_customer(avg_txn_amount=Decimal("500.00"))
    now = datetime.now(timezone.utc)

    # Seed one normal prior transaction nearby.
    session.add(
        Transaction(
            customer_id=cust.id,
            receiver_id=f"merchant-coffee-{uuid.uuid4().hex[:6]}",
            amount=Decimal("320.00"),
            payment_method="UPI",
            device_id=cust.typical_device_id,
            city="Bengaluru",
            lat=12.9720,
            lon=77.5950,
            timestamp=now - timedelta(hours=3),
            status="COMPLETED",
        )
    )
    session.commit()

    resp = client.post(
        "/api/transactions/score",
        json={
            "customer_id": cust.id,
            "receiver_id": f"merchant-grocery-{uuid.uuid4().hex[:6]}",
            "amount": 480.00,
            "payment_method": "UPI",
            "device_id": cust.typical_device_id,
            "city": "Bengaluru",
            "lat": 12.9750,
            "lon": 77.6000,
            "timestamp": now.isoformat(),
            "status": "COMPLETED",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["risk_score"] < 40.0
    assert body["risk_level"] == "LOW"
    assert body["alert_created"] is False
    assert body["alert_id"] is None
    assert 3 <= len(body["shap_factors"]) <= 5
    assert body["geo_velocity"]["is_impossible_travel"] is False

    alerts = session.query(FraudAlert).filter(FraudAlert.transaction_id == body["transaction_id"]).all()
    assert len(alerts) == 0


def test_scenario_1_high_value_burst_new_device(client: TestClient, db_session) -> None:
    session, create_customer = db_session
    cust = create_customer(avg_txn_amount=Decimal("400.00"))
    now = datetime.now(timezone.utc)
    new_device = f"dev-fraud-{uuid.uuid4().hex[:8]}"

    # Seed failed payment attempts + rapid high-value burst from a new device.
    for mins_ago in (7, 6):
        session.add(
            Transaction(
                customer_id=cust.id,
                receiver_id=f"acct-unknown-{uuid.uuid4().hex[:5]}",
                amount=Decimal("55000.00"),
                payment_method="UPI",
                device_id=new_device,
                city="Bengaluru",
                lat=12.9716,
                lon=77.5946,
                timestamp=now - timedelta(minutes=mins_ago),
                status="FAILED",
            )
        )
    for mins_ago in (4, 3, 2, 1):
        session.add(
            Transaction(
                customer_id=cust.id,
                receiver_id=f"acct-cashout-{uuid.uuid4().hex[:5]}",
                amount=Decimal("45000.00"),
                payment_method="UPI",
                device_id=new_device,
                city="Bengaluru",
                lat=12.9800,
                lon=77.6100,
                timestamp=now - timedelta(minutes=mins_ago),
                status="COMPLETED",
            )
        )
    session.commit()

    resp = client.post(
        "/api/transactions/score",
        json={
            "customer_id": cust.id,
            "receiver_id": f"acct-cashout-{uuid.uuid4().hex[:6]}",
            "amount": 85000.00,
            "payment_method": "UPI",
            "device_id": new_device,
            "city": "Bengaluru",
            "lat": 12.9850,
            "lon": 77.6150,
            "timestamp": now.isoformat(),
            "status": "COMPLETED",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["risk_score"] >= 60.0
    assert body["risk_level"] in {"HIGH", "CRITICAL"}
    assert body["alert_created"] is True
    assert body["alert_id"] is not None
    assert 3 <= len(body["shap_factors"]) <= 5

    alert = session.get(FraudAlert, body["alert_id"])
    assert alert is not None
    assert alert.agent_report_json is not None
    assert "shap_factors" in alert.agent_report_json
    txn = session.get(Transaction, body["transaction_id"])
    assert txn is not None and txn.status == "FLAGGED"


def test_scenario_2_money_mule_fan_in_ring(client: TestClient, db_session) -> None:
    session, create_customer = db_session
    now = datetime.now(timezone.utc)
    hub_id = f"MULE_HUB_{uuid.uuid4().hex[:6]}"
    senders = [create_customer(avg_txn_amount=Decimal("2000.00")) for _ in range(4)]

    # First 3 distinct accounts transfer to the common hub within 15 minutes.
    for idx, sender in enumerate(senders[:3]):
        session.add(
            Transaction(
                customer_id=sender.id,
                receiver_id=hub_id,
                amount=Decimal("18000.00"),
                payment_method="UPI",
                device_id=sender.typical_device_id,
                city="Mumbai",
                lat=19.0760,
                lon=72.8777,
                timestamp=now - timedelta(minutes=12 - idx * 3),
                status="COMPLETED",
            )
        )
    session.commit()

    # Score 4th distinct sender funneling funds to the same hub account.
    resp = client.post(
        "/api/transactions/score",
        json={
            "customer_id": senders[3].id,
            "receiver_id": hub_id,
            "amount": 22000.00,
            "payment_method": "UPI",
            "device_id": senders[3].typical_device_id,
            "city": "Mumbai",
            "lat": 19.0760,
            "lon": 72.8777,
            "timestamp": now.isoformat(),
            "status": "COMPLETED",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    net = body["network_summary"]

    pattern_types = {p["type"] for p in net["detected_patterns"]}
    assert pattern_types & {"FAN_IN_MULE_RING", "FAN_IN_FAN_OUT_RING"}
    assert net["network_risk_score"] >= 70.0
    assert body["risk_score"] >= 60.0
    assert body["risk_level"] in {"HIGH", "CRITICAL"}
    assert body["alert_created"] is True

    node_types = {n["type"] for n in net["nodes"]}
    edge_types = {e["type"] for e in net["edges"]}
    assert {"Account", "Device"}.issubset(node_types)
    assert {"TRANSFERRED_TO", "USED_DEVICE"}.issubset(edge_types)


def test_scenario_3_impossible_travel(client: TestClient, db_session) -> None:
    session, create_customer = db_session
    cust = create_customer(
        home_city="Mumbai",
        home_lat=19.0760,
        home_lon=72.8777,
        avg_txn_amount=Decimal("1000.00"),
    )
    now = datetime.now(timezone.utc)

    # Transaction in Mumbai 20 minutes ago.
    session.add(
        Transaction(
            customer_id=cust.id,
            receiver_id=f"merchant-mumbai-{uuid.uuid4().hex[:5]}",
            amount=Decimal("900.00"),
            payment_method="UPI",
            device_id=cust.typical_device_id,
            city="Mumbai",
            lat=19.0760,
            lon=72.8777,
            timestamp=now - timedelta(minutes=20),
            status="COMPLETED",
        )
    )
    session.commit()

    # Transaction in Delhi (~1,150 km away) 20 minutes later (~3,450 km/h).
    resp = client.post(
        "/api/transactions/score",
        json={
            "customer_id": cust.id,
            "receiver_id": f"merchant-delhi-{uuid.uuid4().hex[:5]}",
            "amount": 15000.00,
            "payment_method": "UPI",
            "device_id": f"dev-delhi-{uuid.uuid4().hex[:6]}",
            "city": "Delhi",
            "lat": 28.7041,
            "lon": 77.1025,
            "timestamp": now.isoformat(),
            "status": "COMPLETED",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["geo_velocity"]["travel_speed_kmh"] > 800.0
    assert body["geo_velocity"]["is_impossible_travel"] is True
    assert body["geo_velocity"]["previous_city"] == "Mumbai"
    assert body["risk_score"] >= 60.0
    assert body["risk_level"] in {"HIGH", "CRITICAL"}
    assert body["alert_created"] is True


def test_shared_device_cluster_and_phone_node(db_session) -> None:
    session, create_customer = db_session
    now = datetime.now(timezone.utc)
    shared_device = f"dev-shared-{uuid.uuid4().hex[:8]}"
    shared_phone = f"+9199{uuid.uuid4().int % 10**8:08d}"

    c1 = create_customer(phone=shared_phone)
    c2 = create_customer(phone=f"+9198{uuid.uuid4().int % 10**8:08d}")
    c3 = create_customer(phone=f"+9197{uuid.uuid4().int % 10**8:08d}")

    txns = []
    for idx, c in enumerate((c1, c2, c3)):
        t = Transaction(
            customer_id=c.id,
            receiver_id=f"recv-{idx}-{uuid.uuid4().hex[:5]}",
            amount=Decimal("2500.00"),
            payment_method="UPI",
            device_id=shared_device,
            city="Hyderabad",
            lat=17.3850,
            lon=78.4867,
            timestamp=now - timedelta(minutes=10 - idx * 2),
            status="COMPLETED",
        )
        session.add(t)
        txns.append(t)
    session.commit()

    net = network_analyzer.analyze_transaction(session, txns[-1])
    pattern_types = {p["type"] for p in net["detected_patterns"]}
    assert "SHARED_DEVICE_CLUSTER" in pattern_types
    assert net["network_risk_score"] >= 70.0
    assert any(n["type"] == "Phone" for n in net["nodes"])
    assert any(e["type"] == "USES_PHONE" for e in net["edges"])


def test_unknown_customer_returns_404(client: TestClient) -> None:
    resp = client.post(
        "/api/transactions/score",
        json={
            "customer_id": 999999999,
            "receiver_id": "merchant-x",
            "amount": 100.0,
            "payment_method": "UPI",
            "device_id": "dev-x",
            "city": "Chennai",
            "lat": 13.0827,
            "lon": 80.2707,
        },
    )
    assert resp.status_code == 404
