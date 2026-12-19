from typing import Any

from app.models.schemas import IncidentTriggerPayload
from app.tools.registry import compute_tool_schema_hash

DEFAULT_WORKFLOW_ID = "incident_triage"
DEFAULT_PROMPT_VERSION = "v1.1.0"

DEFAULT_ALLOWED_TOOLS: dict[str, list[str]] = {
    "planner": ["fetch_incident_logs", "get_service_metrics"],
    "executor": [
        "fetch_incident_logs",
        "get_service_metrics",
        "fetch_external_reference",
        "create_jira_ticket",
        "post_slack_alert",
    ],
    "verifier": ["fetch_incident_logs", "get_service_metrics", "check_policy_rules"],
    "notifier": ["post_slack_alert", "create_jira_ticket"],
}

DEFAULT_PROMPTS: dict[str, dict[str, str]] = {
    "planner": {
        "system_prompt": (
            "You are the Planner in Multi Agent Ops Crew. Inspect the structured incident payload, "
            "propose bounded read diagnostics first, and stage external writes behind HITL approval. "
            "Return strict ExecutionPlan JSON."
        ),
        "primary_model": "gpt-4o",
        "fallback_model": "claude-3-5-sonnet-20241022",
    },
    "executor": {
        "system_prompt": (
            "You are the Executor in Multi Agent Ops Crew. Execute planned read tools through the "
            "Typed Tool Gateway and stage write actions for HITL approval."
        ),
        "primary_model": "gpt-4o-mini",
        "fallback_model": "claude-3-5-haiku-20241022",
    },
    "verifier": {
        "system_prompt": (
            "You are the Verifier critic. Audit Executor telemetry against policy rules and return "
            "VerificationVerdict JSON (PASS, RETRY, or ESCALATE)."
        ),
        "primary_model": "gpt-4o",
        "fallback_model": "claude-3-5-sonnet-20241022",
    },
    "notifier": {
        "system_prompt": (
            "You are the Notifier. Format the approved incident triage summary and dispatch "
            "authorized Slack/Jira updates via idempotent Tool Gateway calls."
        ),
        "primary_model": "gpt-4o-mini",
        "fallback_model": "claude-3-5-haiku-20241022",
    },
}


def get_incident_triage_workflow_seed() -> dict[str, Any]:
    return {
        "workflow_id": DEFAULT_WORKFLOW_ID,
        "name": "Incident Triage & Summary",
        "description": (
            "Deterministic 4-node incident triage: reads logs & metrics, validates root cause, "
            "gates Slack/Jira mutations behind HITL approval, and emits correlated trace."
        ),
        "active_prompt_version": DEFAULT_PROMPT_VERSION,
        "input_schema": IncidentTriggerPayload.model_json_schema(),
        "allowed_tools": DEFAULT_ALLOWED_TOOLS,
        "max_steps": 12,
        "max_cost_usd": 1.0,
        "concurrency_quota": 5,
        "approval_sla_minutes": 60,
        "tool_schema_hash": compute_tool_schema_hash(),
    }
