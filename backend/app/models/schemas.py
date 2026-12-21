from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.orchestrator.state import ApprovalDecision, RiskLevel, RunStatus, StepStatus, StrictBaseModel


class IncidentTriggerPayload(StrictBaseModel):
    incident_id: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    service: str = Field(min_length=1, max_length=128)
    severity: Literal["sev1", "sev2", "sev3", "sev4"]
    title: str = Field(min_length=3, max_length=256)
    summary: str = Field(min_length=3, max_length=4000)
    channel: str = Field(default="#ops-incidents", min_length=1, max_length=128)
    jira_project: str = Field(default="OPS", min_length=1, max_length=32)


class RunCreateRequest(StrictBaseModel):
    workflow_id: str = Field(default="incident_triage", min_length=1, max_length=128)
    input_payload: dict[str, Any]
    dry_run: bool = False
    max_steps: int | None = Field(default=None, ge=1, le=50)
    max_cost_usd: float | None = Field(default=None, gt=0.0, le=100.0)


class RunResumeRequest(StrictBaseModel):
    parameter_overrides: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="Operator resumed failed checkpoint", min_length=1, max_length=500)


class RunCancelRequest(StrictBaseModel):
    reason: str = Field(default="Cancelled by operator", min_length=1, max_length=500)


class RunStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    step_order: int
    agent_role: str
    prompt_version_tag: str
    model_used: str | None
    status: StepStatus
    input_snapshot: dict[str, Any]
    output_snapshot: dict[str, Any] | None
    tool_calls: list[dict[str, Any]]
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal
    latency_ms: int
    error_detail: str | None
    created_at: datetime


class RunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: str
    prompt_version_tag: str
    status: RunStatus
    trigger_source: str
    triggered_by: UUID | None
    dry_run: bool
    input_payload: dict[str, Any]
    final_output: dict[str, Any] | None
    step_count: int
    max_steps: int
    cost_usd: Decimal
    max_cost_usd: Decimal
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class RunDetailResponse(RunResponse):
    steps: list[RunStepResponse] = Field(default_factory=list)
    pending_approval: "ApprovalResponse | None" = None


class RunListResponse(BaseModel):
    items: list[RunResponse]
    total: int
    page: int
    page_size: int


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    step_id: UUID | None
    target_system: str
    action_summary: str
    proposed_payload: dict[str, Any]
    payload_hash: str
    risk_level: RiskLevel
    decision: ApprovalDecision
    decided_by: UUID | None
    decision_reason: str | None
    expires_at: datetime
    decided_at: datetime | None
    created_at: datetime


class ApprovalDecideRequest(StrictBaseModel):
    decision: Literal["approved", "rejected"]
    reason: str = Field(default="", max_length=1000)


class LoginRequest(StrictBaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(StrictBaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=256)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    role: Literal["viewer", "operator", "admin"]
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class StreamTicketResponse(BaseModel):
    ticket: str
    expires_in_seconds: int = 30


class WorkflowConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    workflow_id: str
    name: str
    description: str
    active_prompt_version: str
    input_schema: dict[str, Any]
    allowed_tools: dict[str, list[str]]
    max_steps: int
    max_cost_usd: Decimal
    concurrency_quota: int
    approval_sla_minutes: int
    updated_at: datetime


class WorkflowConfigUpdateRequest(StrictBaseModel):
    active_prompt_version: str | None = Field(default=None, min_length=1, max_length=64)
    allowed_tools: dict[str, list[str]] | None = None
    max_steps: int | None = Field(default=None, ge=1, le=50)
    max_cost_usd: float | None = Field(default=None, gt=0.0, le=100.0)
    concurrency_quota: int | None = Field(default=None, ge=1, le=50)
    approval_sla_minutes: int | None = Field(default=None, ge=1, le=1440)


class PromptVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: str
    version_tag: str
    agent_role: str
    system_prompt: str
    primary_model: str
    fallback_model: str
    tool_schema_hash: str
    created_at: datetime


class PromptVersionCreateRequest(StrictBaseModel):
    workflow_id: str = Field(min_length=1, max_length=128)
    version_tag: str = Field(min_length=1, max_length=64)
    agent_role: Literal["planner", "executor", "verifier", "notifier"]
    system_prompt: str = Field(min_length=10, max_length=16000)
    primary_model: str = Field(min_length=1, max_length=128)
    fallback_model: str = Field(min_length=1, max_length=128)


class KillSwitchRequest(StrictBaseModel):
    enabled: bool
    reason: str = Field(default="Emergency kill switch toggled by Admin", min_length=1, max_length=500)


class KillSwitchResponse(BaseModel):
    enabled: bool
    updated_at: datetime | None = None


class UserRoleUpdateRequest(StrictBaseModel):
    role: Literal["viewer", "operator", "admin"]


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: UUID | None
    actor: str
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class OverviewMetricsResponse(BaseModel):
    active_runs: int
    pending_approvals: int
    success_rate_7d: float
    token_spend_today_usd: float
    total_tokens_today: int
    kill_switch_enabled: bool
    anomaly_detected: bool = False
    anomaly_alerts: list[str] = Field(default_factory=list)


class AnomalyReportResponse(BaseModel):
    has_anomaly: bool
    baseline_cost_usd: float
    recent_avg_cost_usd: float
    cost_spike_ratio: float
    baseline_latency_ms: float
    recent_avg_latency_ms: float
    latency_spike_ratio: float
    alerts: list[str]


class RunReplayRequest(StrictBaseModel):
    dry_run: bool | None = None


class ApiKeyCreateRequest(StrictBaseModel):
    name: str = Field(min_length=2, max_length=128)
    workflow_id: str = Field(default="incident_triage", min_length=1, max_length=128)
    role: Literal["viewer", "operator"] = "operator"


class ApiKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    key_prefix: str
    workflow_id: str
    role: Literal["viewer", "operator"]
    is_active: bool
    created_at: datetime


class ApiKeyCreatedResponse(ApiKeyResponse):
    raw_key: str


class ConnectorCatalogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    connector_id: str
    catalog_number: int
    category_number: int
    category_name: str
    name: str
    license: str
    protocol: str
    wave: int
    adapter_type: str
    replaces_saas: str
    mapped_agents: list[str]
    guardrails: list[str]
    use_case: str
    manifest_json: dict[str, Any] = Field(default_factory=dict)
    configured_count: int = 0


class TenantConnectorCreateRequest(StrictBaseModel):
    connector_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    instance_slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")
    display_name: str = Field(min_length=2, max_length=128)
    base_url: str = Field(default="", max_length=512)
    is_enabled: bool = True
    dry_run_default: bool = True
    allow_internal_service: bool = False
    credentials: dict[str, Any] = Field(default_factory=dict)
    webhook_secret_current: str = Field(default="", max_length=256)
    webhook_secret_previous: str = Field(default="", max_length=256)
    target_workflow_id: str = Field(default="incident_triage", min_length=1, max_length=128)
    extra_settings: dict[str, Any] = Field(default_factory=dict)


class TenantConnectorUpdateRequest(StrictBaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=128)
    base_url: str | None = Field(default=None, max_length=512)
    is_enabled: bool | None = None
    dry_run_default: bool | None = None
    allow_internal_service: bool | None = None
    credentials: dict[str, Any] | None = None
    webhook_secret_current: str | None = Field(default=None, max_length=256)
    webhook_secret_previous: str | None = Field(default=None, max_length=256)
    target_workflow_id: str | None = Field(default=None, min_length=1, max_length=128)
    extra_settings: dict[str, Any] | None = None


class TenantConnectorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    connector_id: str
    instance_slug: str
    display_name: str
    base_url: str
    is_enabled: bool
    dry_run_default: bool
    allow_internal_service: bool
    masked_credentials: dict[str, str] = Field(default_factory=dict)
    has_webhook_secret: bool = False
    target_workflow_id: str
    extra_settings: dict[str, Any] = Field(default_factory=dict)
    last_health_status: str
    last_health_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ConnectorTestResponse(BaseModel):
    instance_slug: str
    connector_id: str
    ok: bool
    ssrf_valid: bool
    mode: str
    detail: str
    tested_tools: list[str] = Field(default_factory=list)
    live_reachable: bool | None = None
    http_status: int | None = None


class ManifestGenerateRequest(StrictBaseModel):
    connector_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=128)
    category_number: int = Field(default=1, ge=1, le=10)
    category_name: str = Field(default="Custom Self-Hosted", min_length=2, max_length=128)
    license: str = Field(default="MIT", min_length=2, max_length=64)
    protocol: Literal["rest", "graphql", "mcp", "sql", "webhook"] = "rest"
    auth_scheme: Literal[
        "bearer",
        "basic",
        "api_key_header",
        "frappe_token",
        "oauth2_client_credentials",
        "hmac_webhook",
        "none",
    ] = "bearer"
    openapi_spec: dict[str, Any] | None = None
    mapped_agents: list[str] = Field(default_factory=lambda: ["D-01", "D-05"])
    guardrails: list[str] = Field(default_factory=lambda: ["G-01", "SETNX", "C-05"])


class ManifestImportRequest(StrictBaseModel):
    manifest: dict[str, Any]

