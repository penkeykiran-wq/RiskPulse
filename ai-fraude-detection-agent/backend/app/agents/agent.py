"""Google ADK two-stage multi-agent fraud investigation pipeline.

Stage 1 (ParallelAgent: parallel_investigators):
  - behavioral_agent        -> output_key="behavioral_findings"
  - geo_velocity_agent      -> output_key="geo_velocity_findings"
  - network_graph_agent     -> output_key="network_findings"
  - policy_agent            -> output_key="policy_recommendation"

Stage 2 (LlmAgent: investigation_synthesizer):
  - Reads all four specialist outputs + Phase 2 SHAP factors from session state
  - Outputs strict Pydantic output_schema=InvestigationReport

Root workflow (SequentialAgent: root_agent):
  - Executes Stage 1 followed by Stage 2
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel

from app.agents.tools import (
    analyze_geo_and_velocity,
    check_institutional_policy,
    get_customer_behavior_profile,
    inspect_fraud_network,
)
from app.schemas import InvestigationReport

logger = logging.getLogger(__name__)

# Load project-root .env so GOOGLE_API_KEY and GEMINI_MODEL are available before Runner runs.
_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
load_dotenv(dotenv_path=_ROOT_ENV, override=False)
load_dotenv(override=False)

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
APP_NAME = "fraud_investigation_app"


def _has_real_api_key() -> bool:
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
    key = key.strip()
    return bool(key) and "your_" not in key.lower()


# --- Stage 1: Four concurrent specialist investigators ---

behavioral_agent = LlmAgent(
    name="behavioral_agent",
    model=MODEL_NAME,
    description="Analyzes customer spending history, UPI hours, cities, and device profile.",
    include_contents="none",
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
    tools=[get_customer_behavior_profile],
    output_key="behavioral_findings",
    instruction=(
        "You are a financial fraud behavioral analyst. "
        "Call get_customer_behavior_profile with customer_id='{customer_id}'. "
        "Compare the current transaction context below against the customer's baseline:\n"
        "- Transaction ID: {transaction_id}\n"
        "- Current amount (INR): {amount}\n"
        "- Current city: {city}\n"
        "- Current device ID: {device_id}\n"
        "- Risk score: {risk_score}\n"
        "Write a concise, evidence-based summary (3-5 bullet points) highlighting spending "
        "deviations, unusual hours, unfamiliar cities, and device anomalies. Cite exact numbers."
    ),
)

geo_velocity_agent = LlmAgent(
    name="geo_velocity_agent",
    model=MODEL_NAME,
    description="Checks Haversine travel distance, speed (km/h), and transaction velocity bursts.",
    include_contents="none",
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
    tools=[analyze_geo_and_velocity],
    output_key="geo_velocity_findings",
    instruction=(
        "You are a geospatial and velocity fraud analyst. "
        "Call analyze_geo_and_velocity with transaction_id='{transaction_id}'. "
        "Summarize distance from home and previous transaction, elapsed minutes, required travel "
        "speed in km/h (flag impossible travel > 800 km/h), 10-min/1-hour transaction burst counts, "
        "and failed payment attempts in 3-5 concise factual bullet points."
    ),
)

network_graph_agent = LlmAgent(
    name="network_graph_agent",
    model=MODEL_NAME,
    description="Inspects the NetworkX transaction graph for mule rings and shared devices.",
    include_contents="none",
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
    tools=[inspect_fraud_network],
    output_key="network_findings",
    instruction=(
        "You are a fraud network graph investigator. "
        "Call inspect_fraud_network with account_id='{customer_id}' AND also call "
        "inspect_fraud_network with account_id='{receiver_id}' if receiver_id differs from customer_id. "
        "Report linked accounts, shared device clusters, fan-in/fan-out money mule patterns, "
        "and network_risk_score. Keep findings concise (3-5 bullet points) and explicitly state "
        "if no suspicious graph relationships were found."
    ),
)

policy_agent = LlmAgent(
    name="policy_agent",
    model=MODEL_NAME,
    description="Maps risk scores and detected patterns to institutional response policies.",
    include_contents="none",
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
    tools=[check_institutional_policy],
    output_key="policy_recommendation",
    instruction=(
        "You are a bank fraud policy compliance officer. "
        "Call check_institutional_policy with risk_score={risk_score} and patterns={patterns_json}. "
        "State the exact risk tier, policy_action, action_code, mandatory_steps, and any "
        "pattern-specific escalation guidance concisely."
    ),
)

parallel_investigators = ParallelAgent(
    name="parallel_investigators",
    description="Runs behavioral, geo/velocity, network graph, and policy agents concurrently.",
    sub_agents=[behavioral_agent, geo_velocity_agent, network_graph_agent, policy_agent],
)

# --- Stage 2: Investigation report synthesizer ---

investigation_synthesizer = LlmAgent(
    name="investigation_synthesizer",
    model=MODEL_NAME,
    description="Synthesizes specialist agent outputs and SHAP factors into InvestigationReport.",
    include_contents="none",
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
    output_schema=InvestigationReport,
    output_key="investigation_report",
    instruction=(
        "You are the Lead Fraud Investigation Synthesizer. Produce a crisp, factual, "
        "analyst-ready InvestigationReport JSON matching the required schema strictly.\n\n"
        "Risk Context:\n"
        "- Transaction ID: {transaction_id} (Customer ID: {customer_id}, Receiver: {receiver_id})\n"
        "- Amount (INR): {amount}, City: {city}, Device: {device_id}\n"
        "- Dynamic Risk Score: {risk_score} ({risk_level})\n"
        "- Full Phase 2 Breakdown JSON: {risk_breakdown_json}\n"
        "- Top SHAP Factors JSON: {shap_factors_json}\n\n"
        "Specialist Findings from Stage 1:\n"
        "1. Behavioral Findings:\n{behavioral_findings}\n\n"
        "2. Geo & Velocity Findings:\n{geo_velocity_findings}\n\n"
        "3. Network Graph Findings:\n{network_findings}\n\n"
        "4. Policy Recommendation:\n{policy_recommendation}\n\n"
        "Requirements:\n"
        "- executive_summary: 2-3 clear sentences explaining what happened and the risk level.\n"
        "- key_risk_indicators: 3-6 specific bullet strings citing exact figures (always INR, never USD/$, plus km/h, counts, SHAP).\n"
        "- network_involvement: Clear statement on mule rings, shared devices, or isolated account status.\n"
        "- explainability_narrative: Plain-English explanation integrating the top SHAP drivers.\n"
        "- recommended_action: Concise action code only (e.g., STEP_UP_MFA, TEMPORARY_HOLD_MANUAL_REVIEW, or BLOCK_AND_ESCALATE).\n"
        "- confidence_level: HIGH, MEDIUM, or LOW based on agreement across ML, graph, and geo signals."
    ),
)

root_agent = SequentialAgent(
    name="root_agent",
    description="Two-stage multi-agent fraud investigation pipeline.",
    sub_agents=[parallel_investigators, investigation_synthesizer],
)


def _parse_report(raw: Any) -> InvestigationReport | None:
    if raw is None:
        return None
    if isinstance(raw, InvestigationReport):
        return raw
    if isinstance(raw, BaseModel):
        return InvestigationReport.model_validate(raw.model_dump())
    if isinstance(raw, dict):
        return InvestigationReport.model_validate(raw)
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
            text = "\n".join(lines).strip()
        return InvestigationReport.model_validate_json(text)
    return None


def _build_fallback_report(
    transaction_id: int,
    risk_breakdown: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    """Deterministic fallback report when live Gemini execution is unavailable."""
    risk_score = float(risk_breakdown.get("risk_score", 0.0))
    risk_level = str(risk_breakdown.get("risk_level", "HIGH"))
    customer_id = str(risk_breakdown.get("customer_id", ""))
    receiver_id = str(risk_breakdown.get("receiver_id", ""))
    features = risk_breakdown.get("features", {}) or {}
    geo = risk_breakdown.get("geo_velocity", {}) or {}
    shap_factors = risk_breakdown.get("shap_factors", []) or []
    network = risk_breakdown.get("network_summary", {}) or {}
    patterns = [str(p.get("type", "")) for p in (network.get("detected_patterns") or []) if p.get("type")]
    flags = list((risk_breakdown.get("score_breakdown") or {}).get("triggered_flags") or [])
    all_patterns = sorted(set(patterns + flags))

    behav = get_customer_behavior_profile(customer_id) if customer_id else {}
    geo_info = analyze_geo_and_velocity(str(transaction_id))
    net_info = inspect_fraud_network(receiver_id or customer_id) if (receiver_id or customer_id) else {}
    policy = check_institutional_policy(risk_score, all_patterns)

    indicators: list[str] = [f"Dynamic risk score: {risk_score:.2f}/100 ({risk_level})"]
    if flags:
        indicators.append(f"Triggered indicators: {', '.join(flags)}")
    if geo.get("is_impossible_travel"):
        indicators.append(
            f"Impossible travel: {geo.get('distance_from_prev_km', 0)} km at {geo.get('travel_speed_kmh', 0)} km/h"
        )
    if patterns:
        indicators.append(f"Network patterns: {', '.join(patterns)} (network risk {network.get('network_risk_score', 0)})")
    for sf in shap_factors[:3]:
        indicators.append(f"SHAP {sf['feature']}={sf['value']} ({sf['shap_value']:+.3f}, {sf['direction']})")

    top_shap_desc = ", ".join(
        f"{sf['feature']} ({sf['shap_value']:+.2f})" for sf in shap_factors[:3]
    ) or "behavioral and velocity features"

    network_desc = (
        f"Detected {', '.join(patterns)} with network_risk_score={network.get('network_risk_score', 0)} "
        f"and {len(net_info.get('linked_accounts', []))} linked account(s)."
        if patterns
        else "No coordinated mule ring or shared-device cluster detected for this transaction."
    )

    report = InvestigationReport(
        executive_summary=(
            f"Transaction {transaction_id} scored {risk_score:.2f}/100 ({risk_level}). "
            f"Fallback report generated because Gemini ADK execution was unavailable ({reason})."
        ),
        key_risk_indicators=indicators[:6],
        network_involvement=network_desc,
        explainability_narrative=(
            f"Primary model drivers were {top_shap_desc}. "
            f"Amount was INR {features.get('amount', 0)} "
            f"({features.get('amount_to_avg_ratio', 0)}x customer average)."
        ),
        recommended_action=policy["policy_action"],
        confidence_level="HIGH" if risk_score >= 75.0 else "MEDIUM",
    )

    specialist_findings = {
        "behavioral_findings": json.dumps(behav),
        "geo_velocity_findings": json.dumps(geo_info),
        "network_findings": json.dumps(
            {k: v for k, v in net_info.items() if k not in {"nodes", "edges"}}
        ),
        "policy_recommendation": json.dumps(policy),
    }

    return {
        "specialist_findings": specialist_findings,
        "investigation_report": report.model_dump(),
        "investigation_source": "fallback_rule_based",
        "fallback_reason": reason,
    }


async def run_fraud_investigation(
    transaction_id: int,
    risk_breakdown: dict[str, Any],
) -> dict[str, Any]:
    """Run the ADK SequentialAgent (Parallel specialists -> Synthesizer) asynchronously."""
    if not _has_real_api_key():
        logger.warning("GOOGLE_API_KEY not configured; returning fallback investigation report")
        return _build_fallback_report(transaction_id, risk_breakdown, "GOOGLE_API_KEY not configured")

    network = risk_breakdown.get("network_summary", {}) or {}
    network_patterns = [str(p.get("type", "")) for p in (network.get("detected_patterns") or []) if p.get("type")]
    triggered_flags = list((risk_breakdown.get("score_breakdown") or {}).get("triggered_flags") or [])
    all_patterns = sorted(set(network_patterns + triggered_flags))
    features = risk_breakdown.get("features", {}) or {}

    initial_state: dict[str, Any] = {
        "transaction_id": str(transaction_id),
        "customer_id": str(risk_breakdown.get("customer_id", "")),
        "receiver_id": str(risk_breakdown.get("receiver_id", "")),
        "amount": str(features.get("amount", risk_breakdown.get("amount", ""))),
        "city": str(risk_breakdown.get("city", "")),
        "device_id": str(risk_breakdown.get("device_id", "")),
        "risk_score": float(risk_breakdown.get("risk_score", 0.0)),
        "risk_level": str(risk_breakdown.get("risk_level", "HIGH")),
        "patterns_json": json.dumps(all_patterns),
        "shap_factors_json": json.dumps(risk_breakdown.get("shap_factors", [])),
        "risk_breakdown_json": json.dumps(
            {k: v for k, v in risk_breakdown.items() if k != "network_summary"}
        ),
        "behavioral_findings": "",
        "geo_velocity_findings": "",
        "network_findings": "",
        "policy_recommendation": "",
    }

    session_service = InMemorySessionService()
    session_id = f"inv-{transaction_id}-{uuid.uuid4().hex[:8]}"
    user_id = f"system-{risk_breakdown.get('customer_id', 'analyst')}"

    try:
        await session_service.create_session(
            app_name=APP_NAME,
            user_id=user_id,
            session_id=session_id,
            state=initial_state,
        )
        runner = Runner(
            app_name=APP_NAME,
            agent=root_agent,
            session_service=session_service,
        )
        prompt = types.Content(
            role="user",
            parts=[
                types.Part(
                    text=(
                        f"Investigate high-risk transaction_id={transaction_id} "
                        f"for customer_id={initial_state['customer_id']} "
                        f"with risk_score={initial_state['risk_score']}."
                    )
                )
            ],
        )

        last_synth_text = ""
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=prompt,
        ):
            if event.author == "investigation_synthesizer" and event.content and event.content.parts:
                text_parts = [p.text for p in event.content.parts if getattr(p, "text", None)]
                if text_parts:
                    last_synth_text = "\n".join(text_parts)

        final_session = await session_service.get_session(
            app_name=APP_NAME,
            user_id=user_id,
            session_id=session_id,
        )
        state = final_session.state if final_session is not None else {}

        parsed_report = _parse_report(state.get("investigation_report")) or _parse_report(last_synth_text)
        if parsed_report is None:
            raise ValueError("Synthesizer did not produce a valid InvestigationReport")

        specialist_findings = {
            "behavioral_findings": str(state.get("behavioral_findings", "")),
            "geo_velocity_findings": str(state.get("geo_velocity_findings", "")),
            "network_findings": str(state.get("network_findings", "")),
            "policy_recommendation": str(state.get("policy_recommendation", "")),
        }

        return {
            "specialist_findings": specialist_findings,
            "investigation_report": parsed_report.model_dump(),
            "investigation_source": f"google_adk_{MODEL_NAME}",
        }
    except Exception as exc:
        logger.exception("Google ADK investigation failed for transaction %s", transaction_id)
        return _build_fallback_report(transaction_id, risk_breakdown, f"{type(exc).__name__}: {exc}")
