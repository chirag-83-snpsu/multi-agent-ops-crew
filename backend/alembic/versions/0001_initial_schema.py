"""Initial Multi Agent Ops Crew schema + append-only audit enforcement.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def _json_type():
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('viewer', 'operator', 'admin')", name="ck_users_role"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "prompt_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("version_tag", sa.Text(), nullable=False),
        sa.Column("agent_role", sa.Text(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False),
        sa.Column("primary_model", sa.Text(), nullable=False),
        sa.Column("fallback_model", sa.Text(), nullable=False),
        sa.Column("tool_schema_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "agent_role IN ('planner', 'executor', 'verifier', 'notifier')",
            name="ck_prompt_versions_role",
        ),
        sa.UniqueConstraint("workflow_id", "version_tag", "agent_role", name="uq_prompt_workflow_tag_role"),
    )

    op.create_table(
        "workflow_configs",
        sa.Column("workflow_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("active_prompt_version", sa.Text(), nullable=False, server_default="v1.1.0"),
        sa.Column("input_schema", _json_type(), nullable=False),
        sa.Column("allowed_tools", _json_type(), nullable=False),
        sa.Column("max_steps", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("max_cost_usd", sa.Numeric(10, 6), nullable=False, server_default="1.000000"),
        sa.Column("concurrency_quota", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("approval_sla_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("prompt_version_tag", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("trigger_source", sa.Text(), nullable=False),
        sa.Column("triggered_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("input_payload", _json_type(), nullable=False),
        sa.Column("final_output", _json_type(), nullable=True),
        sa.Column("step_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_steps", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("cost_usd", sa.Numeric(10, 6), nullable=False, server_default="0.0"),
        sa.Column("max_cost_usd", sa.Numeric(10, 6), nullable=False, server_default="1.0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'WAITING_APPROVAL', 'RETRYING', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name="ck_runs_status",
        ),
        sa.CheckConstraint("trigger_source IN ('ui', 'webhook', 'cron')", name="ck_runs_trigger_source"),
    )
    op.create_index("idx_runs_status_created", "runs", ["status", "created_at"])

    op.create_table(
        "run_steps",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("run_id", sa.Uuid(as_uuid=True), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("agent_role", sa.Text(), nullable=False),
        sa.Column("prompt_version_tag", sa.Text(), nullable=False, server_default="v1.1.0"),
        sa.Column("model_used", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("input_snapshot", _json_type(), nullable=False),
        sa.Column("output_snapshot", _json_type(), nullable=True),
        sa.Column("tool_calls", _json_type(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(10, 6), nullable=False, server_default="0.0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'skipped')",
            name="ck_run_steps_status",
        ),
    )
    op.create_index("idx_run_steps_run_order", "run_steps", ["run_id", "step_order"])

    op.create_table(
        "approvals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("run_id", sa.Uuid(as_uuid=True), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_id", sa.Uuid(as_uuid=True), sa.ForeignKey("run_steps.id"), nullable=True),
        sa.Column("target_system", sa.Text(), nullable=False),
        sa.Column("action_summary", sa.Text(), nullable=False),
        sa.Column("proposed_payload", _json_type(), nullable=False),
        sa.Column("payload_hash", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("risk_level IN ('low', 'medium', 'high')", name="ck_approvals_risk_level"),
        sa.CheckConstraint(
            "decision IN ('pending', 'approved', 'rejected', 'expired')",
            name="ck_approvals_decision",
        ),
    )
    op.create_index("idx_approvals_decision_expires", "approvals", ["decision", "expires_at"])

    op.create_table(
        "audit_events",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
        sa.Column("run_id", sa.Uuid(as_uuid=True), sa.ForeignKey("runs.id"), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_audit_events_run_created", "audit_events", ["run_id", "created_at"])

    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key_prefix", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('viewer', 'operator')", name="ck_api_keys_role"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Defense-in-depth: block UPDATE/DELETE on audit_events at DB trigger & privilege level
        op.execute(
            """
            CREATE OR REPLACE FUNCTION prevent_audit_events_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'audit_events table is append-only; % is prohibited', TG_OP;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_audit_events_immutable
            BEFORE UPDATE OR DELETE ON audit_events
            FOR EACH ROW EXECUTE FUNCTION prevent_audit_events_mutation();
            """
        )
        op.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'maoc_app') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO maoc_app;
                    REVOKE UPDATE, DELETE ON audit_events FROM maoc_app;
                    GRANT SELECT, INSERT ON audit_events TO maoc_app;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO maoc_app;
                END IF;
            END
            $$;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_audit_events_immutable ON audit_events;")
        op.execute("DROP FUNCTION IF EXISTS prevent_audit_events_mutation();")

    op.drop_table("api_keys")
    op.drop_index("idx_audit_events_run_created", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("idx_approvals_decision_expires", table_name="approvals")
    op.drop_table("approvals")
    op.drop_index("idx_run_steps_run_order", table_name="run_steps")
    op.drop_table("run_steps")
    op.drop_index("idx_runs_status_created", table_name="runs")
    op.drop_table("runs")
    op.drop_table("workflow_configs")
    op.drop_table("prompt_versions")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
