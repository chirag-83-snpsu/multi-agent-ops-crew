import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

JSONVariant = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('viewer', 'operator', 'admin')", name="ck_users_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, default="viewer")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (
        CheckConstraint(
            "agent_role IN ('planner', 'executor', 'verifier', 'notifier')",
            name="ck_prompt_versions_role",
        ),
        UniqueConstraint("workflow_id", "version_tag", "agent_role", name="uq_prompt_workflow_tag_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id: Mapped[str] = mapped_column(Text, nullable=False)
    version_tag: Mapped[str] = mapped_column(Text, nullable=False)
    agent_role: Mapped[str] = mapped_column(Text, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    primary_model: Mapped[str] = mapped_column(Text, nullable=False)
    fallback_model: Mapped[str] = mapped_column(Text, nullable=False)
    tool_schema_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowConfig(Base):
    __tablename__ = "workflow_configs"

    workflow_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    active_prompt_version: Mapped[str] = mapped_column(Text, nullable=False, default="v1.1.0")
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False, default=dict)
    allowed_tools: Mapped[dict[str, list[str]]] = mapped_column(JSONVariant, nullable=False, default=dict)
    max_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    max_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False, default=Decimal("1.000000"))
    concurrency_quota: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    approval_sla_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'WAITING_APPROVAL', 'RETRYING', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name="ck_runs_status",
        ),
        CheckConstraint("trigger_source IN ('ui', 'webhook', 'cron')", name="ck_runs_trigger_source"),
        Index("idx_runs_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version_tag: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING")
    trigger_source: Mapped[str] = mapped_column(Text, nullable=False, default="ui")
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    final_output: Mapped[dict[str, Any] | None] = mapped_column(JSONVariant, nullable=True)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False, default=Decimal("0.0"))
    max_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False, default=Decimal("1.0"))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class RunStep(Base):
    __tablename__ = "run_steps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'skipped')",
            name="ck_run_steps_status",
        ),
        Index("idx_run_steps_run_order", "run_id", "step_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_role: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version_tag: Mapped[str] = mapped_column(Text, nullable=False, default="v1.1.0")
    model_used: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    output_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONVariant, nullable=True)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSONVariant, nullable=False, default=list)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False, default=Decimal("0.0"))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint("risk_level IN ('low', 'medium', 'high')", name="ck_approvals_risk_level"),
        CheckConstraint(
            "decision IN ('pending', 'approved', 'rejected', 'expired')",
            name="ck_approvals_decision",
        ),
        Index("idx_approvals_decision_expires", "decision", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("run_steps.id"), nullable=True
    )
    target_system: Mapped[str] = mapped_column(Text, nullable=False)
    action_summary: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_payload: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    payload_hash: Mapped[str] = mapped_column(Text, nullable=False)
    risk_level: Mapped[str] = mapped_column(Text, nullable=False, default="high")
    decision: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("idx_audit_events_run_created", "run_id", "created_at"),)

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("runs.id"), nullable=True
    )
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ApiKey(Base):
    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("role IN ('viewer', 'operator')", name="ck_api_keys_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    key_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    workflow_id: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, default="operator")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ConnectorCatalogEntry(Base):
    __tablename__ = "connector_catalog_entries"
    __table_args__ = (
        CheckConstraint("wave IN (1, 2, 3)", name="ck_connector_catalog_wave"),
        CheckConstraint("category_number BETWEEN 1 AND 10", name="ck_connector_catalog_category"),
        Index("idx_connector_catalog_wave_cat", "wave", "category_number"),
    )

    connector_id: Mapped[str] = mapped_column(Text, primary_key=True)
    catalog_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    category_number: Mapped[int] = mapped_column(Integer, nullable=False)
    category_name: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    license: Mapped[str] = mapped_column(Text, nullable=False)
    protocol: Mapped[str] = mapped_column(Text, nullable=False)
    wave: Mapped[int] = mapped_column(Integer, nullable=False)
    adapter_type: Mapped[str] = mapped_column(Text, nullable=False, default="declarative_manifest")
    replaces_saas: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mapped_agents: Mapped[list[str]] = mapped_column(JSONVariant, nullable=False, default=list)
    guardrails: Mapped[list[str]] = mapped_column(JSONVariant, nullable=False, default=list)
    use_case: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TenantConnectorConfig(Base):
    __tablename__ = "tenant_connector_configs"
    __table_args__ = (
        Index("idx_tenant_connector_cid_enabled", "connector_id", "is_enabled"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connector_id: Mapped[str] = mapped_column(
        Text, ForeignKey("connector_catalog_entries.connector_id", ondelete="CASCADE"), nullable=False
    )
    instance_slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    dry_run_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_internal_service: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False, default="")
    webhook_secret_current_enc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    webhook_secret_previous_enc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_workflow_id: Mapped[str] = mapped_column(Text, nullable=False, default="incident_triage")
    extra_settings: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False, default=dict)
    last_health_status: Mapped[str] = mapped_column(Text, nullable=False, default="untested")
    last_health_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
