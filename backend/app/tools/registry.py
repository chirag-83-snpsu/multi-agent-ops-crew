import hashlib
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import Field, field_validator

from app.orchestrator.state import AgentRole, StrictBaseModel
from app.tools.integrations.outbound import create_jira_issue, send_slack_webhook_message
from app.tools.ssrf import validate_outbound_url


class FetchIncidentLogsArgs(StrictBaseModel):
    incident_id: str = Field(min_length=2, max_length=64)
    service: str = Field(min_length=1, max_length=128)
    lookback_minutes: int = Field(default=30, ge=1, le=1440)


class GetServiceMetricsArgs(StrictBaseModel):
    service: str = Field(min_length=1, max_length=128)
    window_minutes: int = Field(default=15, ge=1, le=1440)


class CheckPolicyRulesArgs(StrictBaseModel):
    incident_id: str = Field(min_length=2, max_length=64)
    proposed_actions: list[str] = Field(default_factory=list)


class PostSlackAlertArgs(StrictBaseModel):
    channel: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    severity: str = Field(default="sev2", pattern=r"^sev[1-4]$")
    webhook_url: str | None = Field(default=None, max_length=512)

    @field_validator("webhook_url")
    @classmethod
    def check_url(cls, v: str | None) -> str | None:
        if v is not None:
            validate_outbound_url(v)
        return v


class CreateJiraTicketArgs(StrictBaseModel):
    project_key: str = Field(min_length=1, max_length=32, pattern=r"^[A-Z0-9_]+$")
    summary: str = Field(min_length=3, max_length=256)
    description: str = Field(min_length=3, max_length=4000)
    priority: str = Field(default="High", pattern=r"^(Critical|High|Medium|Low)$")
    api_url: str | None = Field(default=None, max_length=512)

    @field_validator("api_url")
    @classmethod
    def check_url(cls, v: str | None) -> str | None:
        if v is not None:
            validate_outbound_url(v)
        return v


class FetchExternalReferenceArgs(StrictBaseModel):
    url: str = Field(min_length=8, max_length=512)

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        return validate_outbound_url(v)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    args_schema: type[StrictBaseModel]
    is_write_action: bool
    target_system: str
    allowed_roles: frozenset[AgentRole]
    handler: Callable[..., Awaitable[dict[str, Any]]]
    connector_id: str | None = None
    agent_tags: frozenset[str] = frozenset()
    guardrails: frozenset[str] = frozenset()
    requires_context: bool = False
    risk_level: str = "high"


async def _handle_fetch_incident_logs(args: FetchIncidentLogsArgs) -> dict[str, Any]:
    return {
        "incident_id": args.incident_id,
        "service": args.service,
        "lookback_minutes": args.lookback_minutes,
        "error_rate_pct": 18.4,
        "top_errors": [
            {"code": "503", "message": "upstream connection pool exhausted", "count": 142},
            {"code": "504", "message": "read timeout after 5000ms", "count": 37},
        ],
        "recent_deploy": "v2.14.8 (deployed 22m ago)",
    }


async def _handle_get_service_metrics(args: GetServiceMetricsArgs) -> dict[str, Any]:
    return {
        "service": args.service,
        "window_minutes": args.window_minutes,
        "p95_latency_ms": 1420,
        "p99_latency_ms": 3890,
        "cpu_utilization_pct": 84.2,
        "db_pool_saturation_pct": 97.5,
    }


async def _handle_check_policy_rules(args: CheckPolicyRulesArgs) -> dict[str, Any]:
    return {
        "incident_id": args.incident_id,
        "policy_status": "compliant",
        "checked_actions": args.proposed_actions,
        "requires_hitl_for_writes": True,
    }


async def _handle_post_slack_alert(args: PostSlackAlertArgs) -> dict[str, Any]:
    return await send_slack_webhook_message(
        webhook_url=args.webhook_url,
        channel=args.channel,
        message=args.message,
        severity=args.severity,
    )


async def _handle_create_jira_ticket(args: CreateJiraTicketArgs) -> dict[str, Any]:
    return await create_jira_issue(
        api_url=args.api_url,
        project_key=args.project_key,
        summary=args.summary,
        description=args.description,
        priority=args.priority,
    )


async def _handle_fetch_external_reference(args: FetchExternalReferenceArgs) -> dict[str, Any]:
    return {
        "fetched": True,
        "url": args.url,
        "status_code": 200,
    }


TOOL_REGISTRY: dict[str, ToolDefinition] = {
    "fetch_incident_logs": ToolDefinition(
        name="fetch_incident_logs",
        description="Read recent error logs and deployment markers for a service.",
        args_schema=FetchIncidentLogsArgs,
        is_write_action=False,
        target_system="observability_logs",
        allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
        handler=_handle_fetch_incident_logs,  # type: ignore[arg-type]
    ),
    "get_service_metrics": ToolDefinition(
        name="get_service_metrics",
        description="Read latency, CPU, and DB pool saturation metrics for a service.",
        args_schema=GetServiceMetricsArgs,
        is_write_action=False,
        target_system="metrics_store",
        allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
        handler=_handle_get_service_metrics,  # type: ignore[arg-type]
    ),
    "check_policy_rules": ToolDefinition(
        name="check_policy_rules",
        description="Validate proposed operational actions against compliance policies.",
        args_schema=CheckPolicyRulesArgs,
        is_write_action=False,
        target_system="policy_engine",
        allowed_roles=frozenset({AgentRole.VERIFIER}),
        handler=_handle_check_policy_rules,  # type: ignore[arg-type]
    ),
    "fetch_external_reference": ToolDefinition(
        name="fetch_external_reference",
        description="Fetch an allow-listed external HTTPS reference URL.",
        args_schema=FetchExternalReferenceArgs,
        is_write_action=False,
        target_system="external_http",
        allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
        handler=_handle_fetch_external_reference,  # type: ignore[arg-type]
    ),
    "post_slack_alert": ToolDefinition(
        name="post_slack_alert",
        description="Post an approved incident triage summary to Slack.",
        args_schema=PostSlackAlertArgs,
        is_write_action=True,
        target_system="slack",
        allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
        handler=_handle_post_slack_alert,  # type: ignore[arg-type]
    ),
    "create_jira_ticket": ToolDefinition(
        name="create_jira_ticket",
        description="Create an approved follow-up incident ticket in Jira.",
        args_schema=CreateJiraTicketArgs,
        is_write_action=True,
        target_system="jira",
        allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
        handler=_handle_create_jira_ticket,  # type: ignore[arg-type]
    ),
}


def register_tool(defn: ToolDefinition, *, overwrite: bool = False) -> None:
    """Register a connector or native tool definition into TOOL_REGISTRY."""
    if not overwrite and defn.name in TOOL_REGISTRY:
        return
    TOOL_REGISTRY[defn.name] = defn


def register_tools(defns: list[ToolDefinition], *, overwrite: bool = False) -> int:
    """Batch-register tool definitions and return count registered."""
    count = 0
    for defn in defns:
        if overwrite or defn.name not in TOOL_REGISTRY:
            TOOL_REGISTRY[defn.name] = defn
            count += 1
    return count


def compute_tool_schema_hash() -> str:
    """Compute a deterministic hash of all registered tool schemas for prompt versioning."""
    schemas = {
        name: {
            "is_write_action": tool.is_write_action,
            "allowed_roles": sorted(r.value for r in tool.allowed_roles),
            "json_schema": tool.args_schema.model_json_schema(),
        }
        for name, tool in sorted(TOOL_REGISTRY.items())
    }
    return hashlib.sha256(json.dumps(schemas, sort_keys=True).encode("utf-8")).hexdigest()[:16]
