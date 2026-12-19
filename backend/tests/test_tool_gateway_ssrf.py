from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.db_models import AuditEvent
from app.orchestrator.state import AgentRole, compute_payload_hash
from app.tools.gateway import ToolGateway, ToolPolicyError, TransientToolError
from app.tools.registry import TOOL_REGISTRY, ToolDefinition
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url


@pytest.mark.asyncio
async def test_planner_and_verifier_blocked_from_write_tools(db_session):
    run_id = str(uuid4())
    for role in (AgentRole.PLANNER, AgentRole.VERIFIER):
        with pytest.raises(ToolPolicyError, match="not permitted"):
            await ToolGateway.execute(
                run_id=run_id,
                step_id="step-1",
                agent_role=role,
                tool_name="post_slack_alert",
                tool_args={"channel": "#ops", "message": "hello", "severity": "sev2"},
                db=db_session,
            )

    await db_session.commit()
    audits = (await db_session.execute(select(AuditEvent))).scalars().all()
    assert len(audits) == 2
    assert all(a.event_type == "tool.blocked_by_policy" for a in audits)


@pytest.mark.asyncio
async def test_dry_run_mocks_write_tools():
    res = await ToolGateway.execute(
        run_id=str(uuid4()),
        step_id="step-2",
        agent_role=AgentRole.EXECUTOR,
        tool_name="create_jira_ticket",
        tool_args={
            "project_key": "OPS",
            "summary": "DB connection exhaustion",
            "description": "Investigate p99 spike",
            "priority": "High",
        },
        dry_run=True,
    )
    assert res["simulated"] is True
    assert res["target_system"] == "jira"
    assert res["would_execute"]["project_key"] == "OPS"


@pytest.mark.asyncio
async def test_ssrf_blocks_metadata_loopback_and_unapproved_domains(db_session):
    for bad_url in [
        "http://169.254.169.254/latest/meta-data/",
        "https://169.254.169.254/latest/meta-data/",
        "https://127.0.0.1:8000/admin",
        "https://10.0.0.5/internal",
        "https://localhost/secret",
        "https://evil-exfil.example.com/steal",
        "file:///etc/passwd",
    ]:
        with pytest.raises(SSRFBlockedError):
            validate_outbound_url(bad_url)

        with pytest.raises(ToolPolicyError):
            await ToolGateway.execute(
                run_id=str(uuid4()),
                step_id="step-ssrf",
                agent_role=AgentRole.EXECUTOR,
                tool_name="fetch_external_reference",
                tool_args={"url": bad_url},
                db=db_session,
            )

    # Allow-listed HTTPS domains pass
    assert validate_outbound_url("https://api.github.com/repos/org/repo")
    assert validate_outbound_url("https://myorg.atlassian.net/rest/api/3/issue")


@pytest.mark.asyncio
async def test_idempotency_lock_prevents_duplicate_writes():
    run_id = str(uuid4())
    args = {"channel": "#ops", "message": "Incident resolved", "severity": "sev3"}
    bundle = {"tool_name": "post_slack_alert", "tool_args": args}
    p_hash = compute_payload_hash(bundle)

    first = await ToolGateway.execute(
        run_id=run_id,
        step_id="step-notify",
        agent_role=AgentRole.NOTIFIER,
        tool_name="post_slack_alert",
        tool_args=args,
        dry_run=False,
        approval_granted=True,
        approved_payload_hash=p_hash,
        proposed_write_bundle=bundle,
    )
    assert first["delivered"] is True

    second = await ToolGateway.execute(
        run_id=run_id,
        step_id="step-notify",
        agent_role=AgentRole.NOTIFIER,
        tool_name="post_slack_alert",
        tool_args=args,
        dry_run=False,
        approval_granted=True,
        approved_payload_hash=p_hash,
        proposed_write_bundle=bundle,
    )
    assert second["deduplicated"] is True


@pytest.mark.asyncio
async def test_tenacity_retries_transient_errors(monkeypatch):
    attempts = {"count": 0}
    orig_tool = TOOL_REGISTRY["get_service_metrics"]

    async def flaky_handler(args):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise TransientToolError("503 upstream temporary failure")
        return {"service": args.service, "ok": True}

    monkeypatch.setitem(
        TOOL_REGISTRY,
        "get_service_metrics",
        ToolDefinition(
            name=orig_tool.name,
            description=orig_tool.description,
            args_schema=orig_tool.args_schema,
            is_write_action=orig_tool.is_write_action,
            target_system=orig_tool.target_system,
            allowed_roles=orig_tool.allowed_roles,
            handler=flaky_handler,
        ),
    )

    res = await ToolGateway.execute(
        run_id=str(uuid4()),
        step_id="step-retry",
        agent_role=AgentRole.EXECUTOR,
        tool_name="get_service_metrics",
        tool_args={"service": "checkout"},
    )
    assert res["ok"] is True
    assert attempts["count"] == 3
