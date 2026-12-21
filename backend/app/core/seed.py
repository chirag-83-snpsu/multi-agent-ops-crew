from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.db_models import ConnectorCatalogEntry, PromptVersion, User, WorkflowConfig
from app.tools.connectors.catalog_data import get_all_catalog_records, register_all_connectors
from app.workflows.domain_workflows import get_domain_workflow_seeds
from app.workflows.incident_triage import (
    DEFAULT_PROMPTS,
    DEFAULT_PROMPT_VERSION,
    DEFAULT_WORKFLOW_ID,
    get_incident_triage_workflow_seed,
)


async def seed_initial_data(db: AsyncSession) -> None:
    """Idempotently seed workflows, 100-app connector catalog, prompt versions, and dev RBAC users."""
    register_all_connectors()
    settings = get_settings()
    seed = get_incident_triage_workflow_seed()

    existing_wf = (
        await db.execute(
            select(WorkflowConfig).where(WorkflowConfig.workflow_id == DEFAULT_WORKFLOW_ID)
        )
    ).scalar_one_or_none()
    if existing_wf is None:
        db.add(
            WorkflowConfig(
                workflow_id=seed["workflow_id"],
                name=seed["name"],
                description=seed["description"],
                active_prompt_version=seed["active_prompt_version"],
                input_schema=seed["input_schema"],
                allowed_tools=seed["allowed_tools"],
                max_steps=seed["max_steps"],
                max_cost_usd=Decimal(str(seed["max_cost_usd"])),
                concurrency_quota=seed["concurrency_quota"],
                approval_sla_minutes=seed["approval_sla_minutes"],
            )
        )

    for role, cfg in DEFAULT_PROMPTS.items():
        existing_pv = (
            await db.execute(
                select(PromptVersion).where(
                    PromptVersion.workflow_id == DEFAULT_WORKFLOW_ID,
                    PromptVersion.version_tag == DEFAULT_PROMPT_VERSION,
                    PromptVersion.agent_role == role,
                )
            )
        ).scalar_one_or_none()
        if existing_pv is None:
            db.add(
                PromptVersion(
                    workflow_id=DEFAULT_WORKFLOW_ID,
                    version_tag=DEFAULT_PROMPT_VERSION,
                    agent_role=role,
                    system_prompt=cfg["system_prompt"],
                    primary_model=cfg["primary_model"],
                    fallback_model=cfg["fallback_model"],
                    tool_schema_hash=seed["tool_schema_hash"],
                )
            )

    # Seed domain workflows for CRM, Support, Finance, E-Commerce, Data, and Onboarding
    for dwf in get_domain_workflow_seeds():
        existing_dwf = (
            await db.execute(
                select(WorkflowConfig).where(WorkflowConfig.workflow_id == dwf["workflow_id"])
            )
        ).scalar_one_or_none()
        if existing_dwf is None:
            db.add(
                WorkflowConfig(
                    workflow_id=dwf["workflow_id"],
                    name=dwf["name"],
                    description=dwf["description"],
                    active_prompt_version=DEFAULT_PROMPT_VERSION,
                    input_schema=dwf["input_schema"],
                    allowed_tools=dwf["allowed_tools"],
                    max_steps=12,
                    max_cost_usd=Decimal("1.0"),
                    concurrency_quota=5,
                    approval_sla_minutes=60,
                )
            )
        for role, cfg in DEFAULT_PROMPTS.items():
            existing_dpv = (
                await db.execute(
                    select(PromptVersion).where(
                        PromptVersion.workflow_id == dwf["workflow_id"],
                        PromptVersion.version_tag == DEFAULT_PROMPT_VERSION,
                        PromptVersion.agent_role == role,
                    )
                )
            ).scalar_one_or_none()
            if existing_dpv is None:
                db.add(
                    PromptVersion(
                        workflow_id=dwf["workflow_id"],
                        version_tag=DEFAULT_PROMPT_VERSION,
                        agent_role=role,
                        system_prompt=dwf["prompts"].get(role, cfg["system_prompt"]),
                        primary_model=cfg["primary_model"],
                        fallback_model=cfg["fallback_model"],
                        tool_schema_hash=dwf["tool_schema_hash"],
                    )
                )

    # Idempotently seed all 100 free & open-source connector catalog entries
    existing_ids = set(
        (await db.execute(select(ConnectorCatalogEntry.connector_id))).scalars().all()
    )
    for rec in get_all_catalog_records():
        if rec["connector_id"] not in existing_ids:
            db.add(ConnectorCatalogEntry(**rec))

    if settings.seed_demo_users:
        demo_accounts = [
            ("admin@opscrew.dev", settings.seed_admin_password, "admin"),
            ("operator@opscrew.dev", settings.seed_operator_password, "operator"),
            ("viewer@opscrew.dev", settings.seed_viewer_password, "viewer"),
        ]
        for email, pwd, role in demo_accounts:
            existing_user = (
                await db.execute(select(User).where(User.email == email))
            ).scalar_one_or_none()
            if existing_user is None:
                db.add(
                    User(
                        email=email,
                        password_hash=hash_password(pwd),
                        role=role,
                        is_active=True,
                    )
                )

    await db.commit()
