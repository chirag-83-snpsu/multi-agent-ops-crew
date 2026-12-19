"""Add connector catalog & encrypted tenant connector configuration tables.

Revision ID: 0002_connector_platform
Revises: 0001_initial_schema
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_connector_platform"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _json_type():
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "connector_catalog_entries",
        sa.Column("connector_id", sa.Text(), primary_key=True),
        sa.Column("catalog_number", sa.Integer(), nullable=False, unique=True),
        sa.Column("category_number", sa.Integer(), nullable=False),
        sa.Column("category_name", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("license", sa.Text(), nullable=False),
        sa.Column("protocol", sa.Text(), nullable=False),
        sa.Column("wave", sa.Integer(), nullable=False),
        sa.Column("adapter_type", sa.Text(), nullable=False, server_default="declarative_manifest"),
        sa.Column("replaces_saas", sa.Text(), nullable=False, server_default=""),
        sa.Column("mapped_agents", _json_type(), nullable=False),
        sa.Column("guardrails", _json_type(), nullable=False),
        sa.Column("use_case", sa.Text(), nullable=False),
        sa.Column("manifest_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("wave IN (1, 2, 3)", name="ck_connector_catalog_wave"),
        sa.CheckConstraint("category_number BETWEEN 1 AND 10", name="ck_connector_catalog_category"),
    )
    op.create_index("idx_connector_catalog_wave_cat", "connector_catalog_entries", ["wave", "category_number"])

    op.create_table(
        "tenant_connector_configs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "connector_id",
            sa.Text(),
            sa.ForeignKey("connector_catalog_entries.connector_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("instance_slug", sa.Text(), nullable=False, unique=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("dry_run_default", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("allow_internal_service", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False, server_default=""),
        sa.Column("webhook_secret_current_enc", sa.Text(), nullable=False, server_default=""),
        sa.Column("webhook_secret_previous_enc", sa.Text(), nullable=False, server_default=""),
        sa.Column("target_workflow_id", sa.Text(), nullable=False, server_default="incident_triage"),
        sa.Column("extra_settings", _json_type(), nullable=False),
        sa.Column("last_health_status", sa.Text(), nullable=False, server_default="untested"),
        sa.Column("last_health_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_tenant_connector_cid_enabled", "tenant_connector_configs", ["connector_id", "is_enabled"])


def downgrade() -> None:
    op.drop_index("idx_tenant_connector_cid_enabled", table_name="tenant_connector_configs")
    op.drop_table("tenant_connector_configs")
    op.drop_index("idx_connector_catalog_wave_cat", table_name="connector_catalog_entries")
    op.drop_table("connector_catalog_entries")
