from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.seed import seed_initial_data
from app.models.db_models import Approval, Run
from app.orchestrator.runner import resume_after_approval, run_crew_execution
from app.orchestrator.state import RunStatus
from app.tools.connectors.base import ConnectorContext
from app.tools.connectors.mcp_client import call_mcp_tool, discover_mcp_tools
from app.tools.connectors.sql_sandbox import execute_sandboxed_sql
from app.tools.errors import ToolPolicyError
from app.tools.ssrf import SSRFBlockedError
from app.workflows.domain_workflows import classify_ingress_workflow


@pytest.mark.asyncio
async def test_all_domain_workflows_execute_dry_run_end_to_end(db_session, memory_saver):
    await seed_initial_data(db_session)

    cases = [
        ("support_triage", {"ticket_id": "TKT-55", "conversation_id": 7, "subject": "Damaged order", "message": "Arrived broken"}),
        ("crm_lead_ops", {"lead_email": "vp@acme.example", "full_name": "Alex Rivera", "company": "Acme"}),
        ("finance_ops", {"client_id": "cli-77", "amount_usd": 450.0, "notes": "Q4 retainer"}),
        ("ecommerce_refund_ops", {"order_id": 8421, "amount_usd": 49.5, "reason": "Wrong item"}),
        ("data_ops", {"question": "Daily KPI check", "sql_query": "SELECT 1 AS ok"}),
        ("onboarding_ops", {"customer_email": "ceo@newco.example", "customer_name": "NewCo"}),
    ]

    for wf_id, payload in cases:
        rid = uuid4()
        db_session.add(
            Run(
                id=rid,
                workflow_id=wf_id,
                prompt_version_tag="v1.1.0",
                status=RunStatus.PENDING.value,
                trigger_source="ui",
                dry_run=True,
                input_payload=payload,
                max_steps=12,
                max_cost_usd=1.0,
            )
        )
        await db_session.commit()

        await run_crew_execution(str(rid), checkpointer_override=memory_saver)
        db_session.expire_all()
        row = (await db_session.execute(select(Run).where(Run.id == rid))).scalar_one()
        assert row.status == RunStatus.COMPLETED.value, f"{wf_id} failed: {row.error_message}"
        assert row.final_output is not None
        assert wf_id in row.final_output["headline"]


@pytest.mark.asyncio
async def test_support_triage_live_hitl_pause_and_resume(db_session, memory_saver):
    await seed_initial_data(db_session)
    rid = uuid4()
    db_session.add(
        Run(
            id=rid,
            workflow_id="support_triage",
            prompt_version_tag="v1.1.0",
            status=RunStatus.PENDING.value,
            trigger_source="webhook",
            dry_run=False,
            input_payload={
                "ticket_id": "TKT-LIVE-1",
                "conversation_id": 9,
                "subject": "Billing discrepancy",
                "message": "Charged twice on invoice",
            },
            max_steps=12,
            max_cost_usd=1.0,
        )
    )
    await db_session.commit()

    await run_crew_execution(str(rid), checkpointer_override=memory_saver)
    db_session.expire_all()
    paused = (await db_session.execute(select(Run).where(Run.id == rid))).scalar_one()
    assert paused.status == RunStatus.WAITING_APPROVAL.value

    app_row = (await db_session.execute(select(Approval).where(Approval.run_id == rid))).scalar_one()
    assert "chatwoot_create_draft_reply" in app_row.target_system
    app_row.decision = "approved"
    await db_session.commit()

    await resume_after_approval(str(rid), str(app_row.id), checkpointer_override=memory_saver)
    db_session.expire_all()
    done = (await db_session.execute(select(Run).where(Run.id == rid))).scalar_one()
    assert done.status == RunStatus.COMPLETED.value


def test_c01_ingress_classifier():
    assert classify_ingress_workflow("chatwoot", {"title": "Customer ticket"}) == "support_triage"
    assert classify_ingress_workflow("woocommerce", {"order_id": 123}) == "ecommerce_refund_ops"
    assert classify_ingress_workflow("twenty_crm", {"lead_email": "a@b.com"}) == "crm_lead_ops"
    assert classify_ingress_workflow("invoice_ninja", {"title": "Overdue invoice"}) == "finance_ops"
    assert classify_ingress_workflow("docuseal", {"title": "Contract ready"}) == "onboarding_ops"
    assert classify_ingress_workflow("metabase", {"title": "KPI spike"}) == "data_ops"
    assert classify_ingress_workflow("pagerduty", {"title": "503 surge"}) == "incident_triage"


@pytest.mark.asyncio
async def test_real_local_sql_execution_and_mcp_client_guardrails():
    ctx = ConnectorContext(connector_id="duckdb", extra_settings={"local_sql_exec": True})
    res = await execute_sandboxed_sql(
        engine_name="duckdb",
        query="SELECT 2 + 3 AS total",
        max_rows=10,
        ctx=ctx,
    )
    assert res["ok"] is True
    assert res["mode"] in {"live_duckdb", "live_embedded_sql"}
    assert res["rows"][0]["total"] == 5

    # MCP sandbox fallback
    disc = await discover_mcp_tools(ConnectorContext(connector_id="plane"))
    assert disc["mode"] == "sandbox"

    # MCP SSRF blocks metadata URL
    bad_http_ctx = ConnectorContext(
        connector_id="plane",
        extra_settings={"mcp_url": "http://169.254.169.254/mcp"},
    )
    with pytest.raises(SSRFBlockedError):
        await call_mcp_tool(bad_http_ctx, "plane_create_issue", {})

    # MCP stdio blocks non-allowlisted binary
    bad_stdio_ctx = ConnectorContext(
        connector_id="plane",
        extra_settings={"mcp_command": ["bash", "-c", "id"]},
    )
    with pytest.raises(ToolPolicyError, match="not in allow-list"):
        await call_mcp_tool(bad_stdio_ctx, "plane_create_issue", {})
