from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


class TransactionScoreRequest(BaseModel):
    customer_id: int
    receiver_id: str = Field(..., min_length=1, max_length=128)
    amount: Decimal = Field(..., gt=0)
    payment_method: str = Field(default="UPI", min_length=1, max_length=50)
    device_id: str = Field(..., min_length=1, max_length=128)
    city: str = Field(..., min_length=1, max_length=100)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    timestamp: datetime | None = None
    status: str = Field(default="COMPLETED", min_length=1, max_length=32)


class ShapFactor(BaseModel):
    feature: str
    value: float
    shap_value: float
    direction: Literal["increases_risk", "decreases_risk"]


class GeoVelocity(BaseModel):
    distance_from_home_km: float
    distance_from_prev_km: float
    elapsed_minutes: float | None = None
    travel_speed_kmh: float
    previous_city: str | None = None
    is_impossible_travel: bool


class ScoreBreakdown(BaseModel):
    ml_component: float
    anomaly_component: float
    flag_score: float
    network_risk_score: float
    weighted_base_score: float
    escalation_floor_applied: str | None = None
    triggered_flags: list[str]


class NetworkSummary(BaseModel):
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    detected_patterns: list[dict[str, Any]]
    network_risk_score: float
    all_pattern_count: int


class InvestigationReport(BaseModel):
    executive_summary: str
    key_risk_indicators: list[str]
    network_involvement: str
    explainability_narrative: str
    recommended_action: str
    confidence_level: Literal["LOW", "MEDIUM", "HIGH"]


class TransactionScoreResponse(BaseModel):
    transaction_id: int
    alert_id: int | None
    alert_created: bool
    risk_score: float
    risk_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    recommended_action: str
    ml_score: float
    anomaly_score: float
    score_breakdown: ScoreBreakdown
    features: dict[str, float]
    shap_factors: list[ShapFactor]
    geo_velocity: GeoVelocity
    network_summary: NetworkSummary
    investigation_report: InvestigationReport | None = None
    specialist_findings: dict[str, str] | None = None
    investigation_source: str | None = None


class DemoScenarioResponse(TransactionScoreResponse):
    scenario: str
    description: str
    customer_id: int
    seeded_transaction_count: int


class AnalystFeedbackOut(BaseModel):
    id: int
    alert_id: int
    decision: str
    notes: str | None
    reviewed_at: datetime


class AlertListItem(BaseModel):
    id: int
    transaction_id: int
    customer_id: int
    customer_name: str
    receiver_id: str
    amount: float
    city: str
    device_id: str | None = None
    is_new_device: bool = False
    payment_method: str | None = None
    transaction_timestamp: datetime | None = None
    risk_score: float
    risk_level: str
    ml_score: float | None
    anomaly_score: float | None
    recommended_action: str
    status: str
    investigation_source: str | None = None
    executive_summary: str | None = None
    created_at: datetime


class DashboardStatsResponse(BaseModel):
    total_transactions: int
    total_alerts: int
    active_high_critical_alerts: int
    confirmed_fraud_cases: int
    avg_risk_score: float


class AlertDetailResponse(BaseModel):
    id: int
    transaction_id: int
    risk_score: float
    risk_level: str
    ml_score: float | None
    anomaly_score: float | None
    recommended_action: str
    status: str
    created_at: datetime
    transaction: dict[str, Any]
    customer: dict[str, Any]
    features: dict[str, float]
    shap_factors: list[ShapFactor]
    geo_velocity: dict[str, Any]
    score_breakdown: dict[str, Any]
    network_summary: dict[str, Any]
    specialist_findings: dict[str, str]
    investigation_report: dict[str, Any] | None
    investigation_source: str | None
    feedbacks: list[AnalystFeedbackOut]


class AlertActionRequest(BaseModel):
    decision: Literal["APPROVE", "HOLD", "REQUEST_MFA", "CONFIRM_FRAUD", "FALSE_POSITIVE"]
    notes: str | None = Field(default=None, max_length=2000)


class AlertActionResponse(BaseModel):
    feedback_id: int
    alert_id: int
    decision: str
    alert_status: str
    transaction_status: str
    reviewed_at: datetime
