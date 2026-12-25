import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.agent import run_fraud_investigation
from app.db.database import get_db, init_db
from app.db.models import AnalystFeedback, Customer, FraudAlert, Transaction
from app.graph.network import network_analyzer
from app.ml.features import ensure_utc
from app.ml.scorer import risk_scorer
from app.schemas import (
    AlertActionRequest,
    AlertActionResponse,
    AlertDetailResponse,
    AlertListItem,
    AnalystFeedbackOut,
    DashboardStatsResponse,
    DemoScenarioResponse,
    TransactionScoreRequest,
    TransactionScoreResponse,
)
from app.ws import ws_manager

logger = logging.getLogger(__name__)

ACTION_STATUS_MAP: dict[str, tuple[str, str]] = {
    "APPROVE": ("RESOLVED", "COMPLETED"),
    "HOLD": ("IN_REVIEW", "HELD"),
    "REQUEST_MFA": ("IN_REVIEW", "PENDING_MFA"),
    "CONFIRM_FRAUD": ("CONFIRMED_FRAUD", "BLOCKED"),
    "FALSE_POSITIVE": ("FALSE_POSITIVE", "COMPLETED"),
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(
    title="RiskPulse — AI Financial Fraud Detection & Investigation API",
    version="0.4.0",
    lifespan=lifespan,
)

_raw_frontend_url = os.getenv("FRONTEND_URL", "").strip()
if _raw_frontend_url and _raw_frontend_url != "*":
    _cors_origins = [
        origin.strip().rstrip("/")
        for origin in _raw_frontend_url.split(",")
        if origin.strip()
    ]
    for _local_origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        if _local_origin not in _cors_origins:
            _cors_origins.append(_local_origin)
    _allow_credentials = True
else:
    _cors_origins = ["*"]
    _allow_credentials = False

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _serialize_alert_list_item(alert: FraudAlert, txn: Transaction, cust: Customer) -> AlertListItem:
    report = alert.agent_report_json or {}
    inv = report.get("investigation_report") or {}
    features = report.get("features") or {}
    is_new_device = (
        float(features["is_new_device"]) >= 1.0
        if "is_new_device" in features
        else txn.device_id != cust.typical_device_id
    )
    return AlertListItem(
        id=alert.id,
        transaction_id=txn.id,
        customer_id=cust.id,
        customer_name=cust.name,
        receiver_id=txn.receiver_id,
        amount=float(txn.amount),
        city=txn.city,
        device_id=txn.device_id,
        is_new_device=is_new_device,
        payment_method=txn.payment_method,
        transaction_timestamp=txn.timestamp,
        risk_score=alert.risk_score,
        risk_level=alert.risk_level,
        ml_score=alert.ml_score,
        anomaly_score=alert.anomaly_score,
        recommended_action=alert.recommended_action,
        status=alert.status,
        investigation_source=report.get("investigation_source"),
        executive_summary=inv.get("executive_summary"),
        created_at=alert.created_at,
    )


async def _process_and_score_transaction(
    db: Session,
    customer: Customer,
    payload: TransactionScoreRequest,
) -> TransactionScoreResponse:
    txn_timestamp = ensure_utc(payload.timestamp) if payload.timestamp is not None else datetime.now(timezone.utc)
    txn = Transaction(
        customer_id=payload.customer_id,
        receiver_id=payload.receiver_id,
        amount=payload.amount,
        payment_method=payload.payment_method,
        device_id=payload.device_id,
        city=payload.city,
        lat=payload.lat,
        lon=payload.lon,
        timestamp=txn_timestamp,
        status=payload.status.upper(),
    )
    db.add(txn)
    # Commit BEFORE parallel ADK investigation so each agent tool's SessionLocal() sees txn immediately.
    db.commit()
    db.refresh(txn)

    network_result = network_analyzer.analyze_transaction(db, txn)
    scoring = risk_scorer.score_transaction(db, customer, txn, network_result=network_result)

    alert: FraudAlert | None = None
    investigation_report: dict[str, Any] | None = None
    specialist_findings: dict[str, str] | None = None
    investigation_source: str | None = None
    recommended_action = scoring.recommended_action

    if scoring.risk_score >= 60.0:
        risk_breakdown = {
            "customer_id": customer.id,
            "receiver_id": txn.receiver_id,
            "amount": float(txn.amount),
            "city": txn.city,
            "device_id": txn.device_id,
            "risk_score": scoring.risk_score,
            "risk_level": scoring.risk_level,
            "ml_score": scoring.ml_score,
            "anomaly_score": scoring.anomaly_score,
            "features": scoring.features,
            "shap_factors": scoring.shap_factors,
            "geo_velocity": scoring.geo_velocity,
            "score_breakdown": scoring.score_breakdown,
            "network_summary": network_result,
        }
        investigation = await run_fraud_investigation(txn.id, risk_breakdown)
        investigation_report = investigation["investigation_report"]
        specialist_findings = investigation["specialist_findings"]
        investigation_source = investigation["investigation_source"]
        raw_action = str(investigation_report["recommended_action"]).strip()
        recommended_action = (
            raw_action.split(":", 1)[0].strip()[:100]
            if len(raw_action) > 100 and ":" in raw_action
            else raw_action[:100]
        )

        if txn.status != "FAILED":
            txn.status = "FLAGGED"

        alert = FraudAlert(
            transaction_id=txn.id,
            risk_score=scoring.risk_score,
            risk_level=scoring.risk_level,
            ml_score=scoring.ml_score,
            anomaly_score=scoring.anomaly_score,
            agent_report_json={
                "phase": "phase_3_multi_agent",
                "features": scoring.features,
                "shap_factors": scoring.shap_factors,
                "geo_velocity": scoring.geo_velocity,
                "score_breakdown": scoring.score_breakdown,
                "network_summary": network_result,
                "specialist_findings": specialist_findings,
                "investigation_report": investigation_report,
                "investigation_source": investigation_source,
            },
            recommended_action=recommended_action,
            status="OPEN",
        )
        db.add(alert)
        db.commit()
        db.refresh(alert)

        ws_payload = _serialize_alert_list_item(alert, txn, customer).model_dump(mode="json")
        await ws_manager.broadcast({"event": "alert_created", "alert": ws_payload})

    return TransactionScoreResponse(
        transaction_id=txn.id,
        alert_id=alert.id if alert is not None else None,
        alert_created=alert is not None,
        risk_score=scoring.risk_score,
        risk_level=scoring.risk_level,  # type: ignore[arg-type]
        recommended_action=recommended_action,
        ml_score=scoring.ml_score,
        anomaly_score=scoring.anomaly_score,
        score_breakdown=scoring.score_breakdown,
        features=scoring.features,
        shap_factors=scoring.shap_factors,
        geo_velocity=scoring.geo_velocity,
        network_summary=network_result,
        investigation_report=investigation_report,
        specialist_findings=specialist_findings,
        investigation_source=investigation_source,
    )


@app.get("/health")
def health_check(db: Session = Depends(get_db)) -> JSONResponse:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unhealthy", "database": "unavailable"},
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ok", "database": "connected"},
    )


@app.websocket("/ws/alerts")
async def websocket_alerts(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep socket alive and discard any client ping/text messages.
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


@app.post("/api/transactions/score", response_model=TransactionScoreResponse)
async def score_transaction(
    payload: TransactionScoreRequest,
    db: Session = Depends(get_db),
) -> TransactionScoreResponse:
    customer = db.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Customer {payload.customer_id} not found",
        )
    return await _process_and_score_transaction(db, customer, payload)


@app.get("/api/stats", response_model=DashboardStatsResponse)
def get_dashboard_stats(db: Session = Depends(get_db)) -> DashboardStatsResponse:
    total_transactions = int(db.query(func.count(Transaction.id)).scalar() or 0)
    total_alerts = int(db.query(func.count(FraudAlert.id)).scalar() or 0)
    active_high_critical = int(
        db.query(func.count(FraudAlert.id))
        .filter(
            FraudAlert.risk_level.in_(["HIGH", "CRITICAL"]),
            FraudAlert.status.in_(["OPEN", "IN_REVIEW"]),
        )
        .scalar()
        or 0
    )
    confirmed_fraud = int(
        db.query(func.count(FraudAlert.id))
        .filter(FraudAlert.status == "CONFIRMED_FRAUD")
        .scalar()
        or 0
    )
    avg_risk = float(db.query(func.avg(FraudAlert.risk_score)).scalar() or 0.0)
    return DashboardStatsResponse(
        total_transactions=total_transactions,
        total_alerts=total_alerts,
        active_high_critical_alerts=active_high_critical,
        confirmed_fraud_cases=confirmed_fraud,
        avg_risk_score=round(avg_risk, 1),
    )


@app.get("/api/alerts", response_model=list[AlertListItem])
def list_alerts(
    risk_level: str | None = Query(default=None),
    alert_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[AlertListItem]:
    query = (
        db.query(FraudAlert, Transaction, Customer)
        .join(Transaction, FraudAlert.transaction_id == Transaction.id)
        .join(Customer, Transaction.customer_id == Customer.id)
    )
    if risk_level:
        query = query.filter(FraudAlert.risk_level == risk_level.upper())
    if alert_status:
        query = query.filter(FraudAlert.status == alert_status.upper())

    rows = query.order_by(FraudAlert.created_at.desc(), FraudAlert.id.desc()).limit(limit).all()
    return [_serialize_alert_list_item(alert, txn, cust) for alert, txn, cust in rows]


@app.get("/api/alerts/{alert_id}", response_model=AlertDetailResponse)
def get_alert_detail(alert_id: int, db: Session = Depends(get_db)) -> AlertDetailResponse:
    row = (
        db.query(FraudAlert, Transaction, Customer)
        .join(Transaction, FraudAlert.transaction_id == Transaction.id)
        .join(Customer, Transaction.customer_id == Customer.id)
        .filter(FraudAlert.id == alert_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Alert {alert_id} not found")

    alert, txn, cust = row
    report = alert.agent_report_json or {}
    feedbacks = (
        db.query(AnalystFeedback)
        .filter(AnalystFeedback.alert_id == alert.id)
        .order_by(AnalystFeedback.reviewed_at.desc(), AnalystFeedback.id.desc())
        .all()
    )
    return AlertDetailResponse(
        id=alert.id,
        transaction_id=txn.id,
        risk_score=alert.risk_score,
        risk_level=alert.risk_level,
        ml_score=alert.ml_score,
        anomaly_score=alert.anomaly_score,
        recommended_action=alert.recommended_action,
        status=alert.status,
        created_at=alert.created_at,
        transaction={
            "id": txn.id,
            "customer_id": txn.customer_id,
            "receiver_id": txn.receiver_id,
            "amount": float(txn.amount),
            "payment_method": txn.payment_method,
            "device_id": txn.device_id,
            "city": txn.city,
            "lat": txn.lat,
            "lon": txn.lon,
            "timestamp": txn.timestamp.isoformat(),
            "status": txn.status,
        },
        customer={
            "id": cust.id,
            "name": cust.name,
            "home_city": cust.home_city,
            "home_lat": cust.home_lat,
            "home_lon": cust.home_lon,
            "avg_txn_amount": float(cust.avg_txn_amount),
            "typical_device_id": cust.typical_device_id,
            "phone": cust.phone,
        },
        features=report.get("features") or {},
        shap_factors=report.get("shap_factors") or [],
        geo_velocity=report.get("geo_velocity") or {},
        score_breakdown=report.get("score_breakdown") or {},
        network_summary=report.get("network_summary") or {},
        specialist_findings=report.get("specialist_findings") or {},
        investigation_report=report.get("investigation_report"),
        investigation_source=report.get("investigation_source"),
        feedbacks=[
            AnalystFeedbackOut(
                id=fb.id,
                alert_id=fb.alert_id,
                decision=fb.decision,
                notes=fb.notes,
                reviewed_at=fb.reviewed_at,
            )
            for fb in feedbacks
        ],
    )


@app.post("/api/alerts/{alert_id}/action", response_model=AlertActionResponse)
async def apply_alert_action(
    alert_id: int,
    payload: AlertActionRequest,
    db: Session = Depends(get_db),
) -> AlertActionResponse:
    alert = db.get(FraudAlert, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Alert {alert_id} not found")
    txn = db.get(Transaction, alert.transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated transaction not found")

    alert_status, txn_status = ACTION_STATUS_MAP[payload.decision]
    alert.status = alert_status
    txn.status = txn_status

    feedback = AnalystFeedback(
        alert_id=alert.id,
        decision=payload.decision,
        notes=payload.notes,
        reviewed_at=datetime.now(timezone.utc),
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)

    await ws_manager.broadcast(
        {
            "event": "alert_updated",
            "alert_id": alert.id,
            "decision": payload.decision,
            "alert_status": alert_status,
            "transaction_status": txn_status,
        }
    )

    return AlertActionResponse(
        feedback_id=feedback.id,
        alert_id=alert.id,
        decision=feedback.decision,
        alert_status=alert_status,
        transaction_status=txn_status,
        reviewed_at=feedback.reviewed_at,
    )


# --- One-click Demo Scenarios ---


@app.post("/api/demo/scenario-1", response_model=DemoScenarioResponse)
async def demo_scenario_1(db: Session = Depends(get_db)) -> DemoScenarioResponse:
    """Unusual Customer Transaction: small-UPI user makes high-value burst from a new device."""
    tag = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)
    customer = Customer(
        name=f"Priya Sharma ({tag})",
        home_city="Bengaluru",
        home_lat=12.9716,
        home_lon=77.5946,
        avg_txn_amount=Decimal("450.00"),
        typical_device_id=f"dev-priya-pixel7-{tag}",
        phone=f"+9198{uuid.uuid4().int % 10**8:08d}",
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)

    new_device = f"dev-unknown-{tag}"
    seeded: list[Transaction] = []
    # Baseline small UPI payments over prior days.
    for days_ago, amt, merchant in ((12, "320.00", "tea-stall"), (6, "540.00", "grocery-blr"), (2, "410.00", "metro-pass")):
        seeded.append(
            Transaction(
                customer_id=customer.id,
                receiver_id=f"upi-{merchant}-{tag}",
                amount=Decimal(amt),
                payment_method="UPI",
                device_id=customer.typical_device_id,
                city="Bengaluru",
                lat=12.9720,
                lon=77.5950,
                timestamp=now - timedelta(days=days_ago),
                status="COMPLETED",
            )
        )
    # 2 failed high-value attempts + 4 rapid transfers from a new device.
    for mins_ago in (7, 6):
        seeded.append(
            Transaction(
                customer_id=customer.id,
                receiver_id=f"acct-unknown-{tag}",
                amount=Decimal("60000.00"),
                payment_method="UPI",
                device_id=new_device,
                city="Bengaluru",
                lat=12.9810,
                lon=77.6080,
                timestamp=now - timedelta(minutes=mins_ago),
                status="FAILED",
            )
        )
    for mins_ago in (4, 3, 2, 1):
        seeded.append(
            Transaction(
                customer_id=customer.id,
                receiver_id=f"acct-cashout-{tag}",
                amount=Decimal("45000.00"),
                payment_method="UPI",
                device_id=new_device,
                city="Bengaluru",
                lat=12.9820,
                lon=77.6100,
                timestamp=now - timedelta(minutes=mins_ago),
                status="COMPLETED",
            )
        )
    db.add_all(seeded)
    db.commit()

    payload = TransactionScoreRequest(
        customer_id=customer.id,
        receiver_id=f"acct-cashout-{tag}",
        amount=Decimal("85000.00"),
        payment_method="UPI",
        device_id=new_device,
        city="Bengaluru",
        lat=12.9850,
        lon=77.6150,
        timestamp=now,
        status="COMPLETED",
    )
    result = await _process_and_score_transaction(db, customer, payload)
    return DemoScenarioResponse(
        **result.model_dump(),
        scenario="scenario-1",
        description="Unusual Customer Transaction: small UPI customer initiates multiple high-value transfers from a new device after failed attempts.",
        customer_id=customer.id,
        seeded_transaction_count=len(seeded),
    )


@app.post("/api/demo/scenario-2", response_model=DemoScenarioResponse)
async def demo_scenario_2(db: Session = Depends(get_db)) -> DemoScenarioResponse:
    """Fraud Network: 5 accounts funnel funds to a single hub within minutes, sharing a device."""
    tag = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)
    hub_account = f"MULE_HUB_{tag}"
    shared_device = f"dev-mule-shared-{tag}"
    names = ["Rahul Verma", "Sneha Iyer", "Arjun Nair", "Kavya Reddy", "Vikram Patel"]

    senders: list[Customer] = []
    for idx, name in enumerate(names):
        cust = Customer(
            name=f"{name} ({tag})",
            home_city="Hyderabad",
            home_lat=17.3850,
            home_lon=78.4867,
            avg_txn_amount=Decimal("1800.00"),
            typical_device_id=f"dev-{idx}-{tag}",
            phone=f"+9197{uuid.uuid4().int % 10**8:08d}",
        )
        senders.append(cust)
    db.add_all(senders)
    db.commit()
    for cust in senders:
        db.refresh(cust)

    # First 4 senders funnel funds to hub_account within 12 minutes (3 share shared_device).
    seeded: list[Transaction] = []
    for idx, sender in enumerate(senders[:4]):
        dev_id = shared_device if idx in (0, 1, 2) else sender.typical_device_id
        seeded.append(
            Transaction(
                customer_id=sender.id,
                receiver_id=hub_account,
                amount=Decimal(str(18000 + idx * 1500)),
                payment_method="UPI",
                device_id=dev_id,
                city="Hyderabad",
                lat=17.3850 + idx * 0.002,
                lon=78.4867 + idx * 0.002,
                timestamp=now - timedelta(minutes=12 - idx * 3),
                status="COMPLETED",
            )
        )
    db.add_all(seeded)
    db.commit()

    # 5th sender also uses shared_device and funnels funds into the same hub account.
    payload = TransactionScoreRequest(
        customer_id=senders[4].id,
        receiver_id=hub_account,
        amount=Decimal("24000.00"),
        payment_method="UPI",
        device_id=shared_device,
        city="Hyderabad",
        lat=17.3920,
        lon=78.4940,
        timestamp=now,
        status="COMPLETED",
    )
    result = await _process_and_score_transaction(db, senders[4], payload)
    return DemoScenarioResponse(
        **result.model_dump(),
        scenario="scenario-2",
        description="Fraud Network: 5 accounts funnel funds to a common hub account within 12 minutes while sharing a common device.",
        customer_id=senders[4].id,
        seeded_transaction_count=len(seeded),
    )


@app.post("/api/demo/scenario-3", response_model=DemoScenarioResponse)
async def demo_scenario_3(db: Session = Depends(get_db)) -> DemoScenarioResponse:
    """Impossible Travel: transactions from Visakhapatnam and Mumbai 15 minutes apart."""
    tag = uuid.uuid4().hex[:6]
    now = datetime.now(timezone.utc)
    customer = Customer(
        name=f"Ananya Rao ({tag})",
        home_city="Visakhapatnam",
        home_lat=17.6868,
        home_lon=83.2185,
        avg_txn_amount=Decimal("1200.00"),
        typical_device_id=f"dev-ananya-iphone-{tag}",
        phone=f"+9196{uuid.uuid4().int % 10**8:08d}",
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)

    seeded = [
        Transaction(
            customer_id=customer.id,
            receiver_id=f"upi-vizag-mart-{tag}",
            amount=Decimal("1100.00"),
            payment_method="UPI",
            device_id=customer.typical_device_id,
            city="Visakhapatnam",
            lat=17.6868,
            lon=83.2185,
            timestamp=now - timedelta(days=5),
            status="COMPLETED",
        ),
        Transaction(
            customer_id=customer.id,
            receiver_id=f"upi-vizag-cafe-{tag}",
            amount=Decimal("950.00"),
            payment_method="UPI",
            device_id=customer.typical_device_id,
            city="Visakhapatnam",
            lat=17.6890,
            lon=83.2210,
            timestamp=now - timedelta(minutes=15),
            status="COMPLETED",
        ),
    ]
    db.add_all(seeded)
    db.commit()

    # Mumbai (~990 km from Visakhapatnam) only 15 minutes later -> ~3,960 km/h!
    payload = TransactionScoreRequest(
        customer_id=customer.id,
        receiver_id=f"upi-mumbai-electronics-{tag}",
        amount=Decimal("22000.00"),
        payment_method="UPI",
        device_id=f"dev-mumbai-{tag}",
        city="Mumbai",
        lat=19.0760,
        lon=72.8777,
        timestamp=now,
        status="COMPLETED",
    )
    result = await _process_and_score_transaction(db, customer, payload)
    return DemoScenarioResponse(
        **result.model_dump(),
        scenario="scenario-3",
        description="Impossible Travel: transactions from Visakhapatnam and Mumbai only 15 minutes apart (~3,960 km/h).",
        customer_id=customer.id,
        seeded_transaction_count=len(seeded),
    )
