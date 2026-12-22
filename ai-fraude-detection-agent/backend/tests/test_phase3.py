"""Phase 3 tests: ADK tools, multi-agent graph wiring, alert APIs, actions, and WebSocket."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent

from app.agents.agent import parallel_investigators, root_agent
from app.agents.tools import (
    analyze_geo_and_velocity,
    check_institutional_policy,
    get_customer_behavior_profile,
    inspect_fraud_network,
)
from app.db.database import SessionLocal
from app.db.models import AnalystFeedback, Customer, FraudAlert, Transaction
from app.main import app
from app.schemas import InvestigationReport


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
            "name": f"Phase3 User {tag}",
            "home_city": "Bengaluru",
            "home_lat": 12.9716,
            "home_lon": 77.5946,
            "avg_txn_amount": Decimal("500.00"),
            "typical_device_id": f"dev-p3-{tag}",
            "phone": f"+9195{uuid.uuid4().int % 10**8:08d}",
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
            session.query(Customer).filter(Customer.id.in_(created_customer_ids)).delete(
                synchronize_session=False
            )
            session.commit()
        session.close()


def _fake_investigation_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_run(transaction_id: int, risk_breakdown: dict[str, Any]) -> dict[str, Any]:
        report = InvestigationReport(
            executive_summary=f"Stub investigation for txn {transaction_id} (score {risk_breakdown['risk_score']}).",
            key_risk_indicators=["HIGH_VELOCITY", "NEW_DEVICE"],
            network_involvement="Evaluated via stub for unit testing.",
            explainability_narrative="Stub narrative citing SHAP drivers.",
            recommended_action="Temporary Hold + Manual Review",
            confidence_level="HIGH",
        )
        return {
            "specialist_findings": {
                "behavioral_findings": "stub behavioral",
                "geo_velocity_findings": "stub geo",
                "network_findings": "stub network",
                "policy_recommendation": "stub policy",
            },
            "investigation_report": report.model_dump(),
            "investigation_source": "unit_test_stub",
        }

    monkeypatch.setattr("app.main.run_fraud_investigation", _fake_run)


def test_adk_agent_graph_structure() -> None:
    assert isinstance(root_agent, SequentialAgent)
    assert root_agent.name == "root_agent"
    assert len(root_agent.sub_agents) == 2

    stage1, stage2 = root_agent.sub_agents
    assert stage1 is parallel_investigators
    assert isinstance(stage1, ParallelAgent)
    assert stage1.name == "parallel_investigators"
    assert {a.name: a.output_key for a in stage1.sub_agents} == {
        "behavioral_agent": "behavioral_findings",
        "geo_velocity_agent": "geo_velocity_findings",
        "network_graph_agent": "network_findings",
        "policy_agent": "policy_recommendation",
    }
    assert all(isinstance(a, LlmAgent) for a in stage1.sub_agents)

    assert isinstance(stage2, LlmAgent)
    assert stage2.name == "investigation_synthesizer"
    assert stage2.output_schema is InvestigationReport


def test_check_institutional_policy_tiers() -> None:
    p_low = check_institutional_policy(25.0, [])
    assert p_low["action_code"] == "APPROVE"

    p_mfa = check_institutional_policy(72.0, ["NEW_DEVICE", "IMPOSSIBLE_TRAVEL"])
    assert p_mfa["action_code"] == "STEP_UP_MFA"
    assert "Step-Up MFA / OTP" in p_mfa["policy_action"]
    assert any("Impossible travel" in n for n in p_mfa["policy_notes"])

    p_hold = check_institutional_policy(84.5, ["FAN_IN_MULE_RING"])
    assert p_hold["action_code"] == "TEMPORARY_HOLD_MANUAL_REVIEW"
    assert "Temporary Hold + Manual Review" in p_hold["policy_action"]

    p_block = check_institutional_policy(93.0, ["FAN_IN_FAN_OUT_RING", "SHARED_DEVICE_CLUSTER"])
    assert p_block["action_code"] == "BLOCK_AND_ESCALATE"
    assert "Block Account & Escalate to Fraud Team" in p_block["policy_action"]


def test_postgres_and_network_tools(db_session) -> None:
    session, create_customer = db_session
    now = datetime.now(timezone.utc)
    hub = f"TOOL_HUB_{uuid.uuid4().hex[:6]}"
    shared_dev = f"dev-tool-shared-{uuid.uuid4().hex[:6]}"
    c1 = create_customer(home_city="Visakhapatnam", home_lat=17.6868, home_lon=83.2185)
    c2 = create_customer(home_city="Hyderabad", home_lat=17.3850, home_lon=78.4867)
    c3 = create_customer(home_city="Hyderabad", home_lat=17.3850, home_lon=78.4867)

    t1 = Transaction(
        customer_id=c1.id,
        receiver_id=hub,
        amount=Decimal("800.00"),
        payment_method="UPI",
        device_id=shared_dev,
        city="Visakhapatnam",
        lat=17.6868,
        lon=83.2185,
        timestamp=now - timedelta(minutes=15),
        status="COMPLETED",
    )
    t2 = Transaction(
        customer_id=c1.id,
        receiver_id=hub,
        amount=Decimal("20000.00"),
        payment_method="UPI",
        device_id=shared_dev,
        city="Mumbai",
        lat=19.0760,
        lon=72.8777,
        timestamp=now,
        status="COMPLETED",
    )
    t3 = Transaction(
        customer_id=c2.id,
        receiver_id=hub,
        amount=Decimal("15000.00"),
        payment_method="UPI",
        device_id=shared_dev,
        city="Hyderabad",
        lat=17.3850,
        lon=78.4867,
        timestamp=now - timedelta(minutes=6),
        status="COMPLETED",
    )
    t4 = Transaction(
        customer_id=c3.id,
        receiver_id=hub,
        amount=Decimal("16000.00"),
        payment_method="UPI",
        device_id=shared_dev,
        city="Hyderabad",
        lat=17.3850,
        lon=78.4867,
        timestamp=now - timedelta(minutes=3),
        status="COMPLETED",
    )
    session.add_all([t1, t2, t3, t4])
    session.commit()

    profile = get_customer_behavior_profile(str(c1.id))
    assert profile["customer_id"] == str(c1.id)
    assert profile["txn_count_30d"] == 2
    assert profile["txn_count_90d"] == 2
    assert shared_dev in profile["registered_device_ids"]
    assert "Visakhapatnam" in profile["usual_cities"]

    geo = analyze_geo_and_velocity(str(t2.id))
    assert geo["previous_city"] == "Visakhapatnam"
    assert geo["current_city"] == "Mumbai"
    assert geo["travel_speed_kmh"] > 800.0
    assert geo["is_impossible_travel"] is True
    assert geo["txn_count_10m"] == 1
    assert geo["txn_count_1h"] == 2

    net = inspect_fraud_network(hub)
    pattern_types = {p["type"] for p in net["detected_patterns"]}
    assert "FAN_IN_MULE_RING" in pattern_types
    assert "SHARED_DEVICE_CLUSTER" in pattern_types
    assert shared_dev in net["shared_devices"]
    assert len(net["nodes"]) > 0
    assert len(net["edges"]) > 0


def test_alerts_rest_actions_and_websocket(client: TestClient, db_session, monkeypatch: pytest.MonkeyPatch) -> None:
    session, create_customer = db_session
    _fake_investigation_stub(monkeypatch)
    cust = create_customer(
        home_city="Visakhapatnam",
        home_lat=17.6868,
        home_lon=83.2185,
        avg_txn_amount=Decimal("1000.00"),
    )
    now = datetime.now(timezone.utc)
    session.add(
        Transaction(
            customer_id=cust.id,
            receiver_id="upi-vizag",
            amount=Decimal("900.00"),
            payment_method="UPI",
            device_id=cust.typical_device_id,
            city="Visakhapatnam",
            lat=17.6868,
            lon=83.2185,
            timestamp=now - timedelta(minutes=15),
            status="COMPLETED",
        )
    )
    session.commit()

    with client.websocket_connect("/ws/alerts") as ws:
        resp = client.post(
            "/api/transactions/score",
            json={
                "customer_id": cust.id,
                "receiver_id": "upi-mumbai",
                "amount": 25000.0,
                "payment_method": "UPI",
                "device_id": f"dev-new-{uuid.uuid4().hex[:6]}",
                "city": "Mumbai",
                "lat": 19.0760,
                "lon": 72.8777,
                "timestamp": now.isoformat(),
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["alert_created"] is True
        alert_id = body["alert_id"]
        assert body["investigation_report"] is not None

        ws_msg = ws.receive_json()
        assert ws_msg["event"] == "alert_created"
        assert ws_msg["alert"]["id"] == alert_id

        # List with filters
        list_resp = client.get("/api/alerts", params={"risk_level": body["risk_level"], "status": "OPEN"})
        assert list_resp.status_code == 200
        assert any(item["id"] == alert_id for item in list_resp.json())

        # Full alert detail
        detail_resp = client.get(f"/api/alerts/{alert_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["investigation_report"]["recommended_action"] == "Temporary Hold + Manual Review"
        assert len(detail["shap_factors"]) >= 3
        assert "nodes" in detail["network_summary"]

        # Analyst action
        action_resp = client.post(
            f"/api/alerts/{alert_id}/action",
            json={"decision": "CONFIRM_FRAUD", "notes": "Impossible travel confirmed with customer."},
        )
        assert action_resp.status_code == 200
        action_body = action_resp.json()
        assert action_body["alert_status"] == "CONFIRMED_FRAUD"
        assert action_body["transaction_status"] == "BLOCKED"

        ws_update = ws.receive_json()
        assert ws_update["event"] == "alert_updated"
        assert ws_update["alert_id"] == alert_id

    # Confirm feedback persisted
    fb = session.query(AnalystFeedback).filter(AnalystFeedback.alert_id == alert_id).all()
    assert len(fb) == 1
    assert fb[0].decision == "CONFIRM_FRAUD"
