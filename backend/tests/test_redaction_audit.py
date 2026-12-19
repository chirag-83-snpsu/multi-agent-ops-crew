from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.redaction import redact_payload
from app.core.seed import seed_initial_data
from app.main import create_app
from app.models.db_models import AuditEvent, Run, RunStep
from app.orchestrator.state import RunStatus
from app.workers.retention_jobs import nightly_retention_cleanup


def test_redactor_scrubs_secrets_and_pii_before_persistence():
    raw = {
        "aws_key": "AKIAIOSFODNN7EXAMPLE",
        "gh": "ghp_1234567890abcdefghijklmnop",
        "openai": "sk-proj-abcdefghijklmnopqrstuvwxyz123456",
        "auth": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signaturepart",
        "email": "oncall.engineer@company.com",
        "password": "super-secret-db-password",
        "nested": [{"api_key": "secret-value", "note": "Contact 415-555-0199"}],
    }
    clean = redact_payload(raw)
    assert clean["aws_key"] == "[REDACTED_AWS_KEY]"
    assert clean["gh"] == "[REDACTED_GITHUB_TOKEN]"
    assert clean["openai"] == "[REDACTED_API_KEY]"
    assert clean["auth"] == "[REDACTED_BEARER_TOKEN]"
    assert clean["email"] == "[REDACTED_EMAIL]"
    assert clean["password"] == "[REDACTED_SECRET]"
    assert clean["nested"][0]["api_key"] == "[REDACTED_SECRET]"
    assert "[REDACTED_PHONE]" in clean["nested"][0]["note"]


@pytest.mark.asyncio
async def test_viewer_api_masks_sensitive_step_payloads_and_sse_rejects_jwt(db_session):
    await seed_initial_data(db_session)

    run = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.COMPLETED.value,
        trigger_source="ui",
        dry_run=True,
        input_payload={
            "incident_id": "INC-910",
            "service": "payments",
            "severity": "sev2",
            "title": "Viewer masking check",
            "summary": "Internal raw trace details",
        },
        max_steps=12,
        max_cost_usd=1.0,
    )
    db_session.add(run)
    await db_session.flush()
    db_session.add(
        RunStep(
            run_id=run.id,
            step_order=1,
            agent_role="executor",
            prompt_version_tag="v1.1.0",
            model_used="gpt-4o-mini",
            status="completed",
            input_snapshot={"raw_secret_dump": "should_not_reach_viewer"},
            output_snapshot={"incident_summary": "Safe summary", "raw_blob": "sensitive"},
            tool_calls=[
                {
                    "tool_name": "fetch_incident_logs",
                    "is_write_action": False,
                    "status": "completed",
                    "args": {"service": "payments"},
                    "response": {"top_errors": ["secret stack"]},
                }
            ],
            tokens_in=100,
            tokens_out=50,
            cost_usd=0.001,
            latency_ms=42,
        )
    )
    await db_session.commit()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        v_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "viewer@opscrew.dev", "password": "ViewerOpsCrew!2026"},
        )
        v_token = v_login.json()["access_token"]
        headers = {"Authorization": f"Bearer {v_token}"}

        detail = await client.get(f"/api/v1/runs/{run.id}", headers=headers)
        assert detail.status_code == 200
        body = detail.json()
        assert body["input_payload"]["summary"] == "[MASKED_FOR_VIEWER]"
        assert body["steps"][0]["input_snapshot"]["masked"] is True
        assert body["steps"][0]["output_snapshot"]["raw_blob"] == "[MASKED_FOR_VIEWER]"
        assert body["steps"][0]["tool_calls"][0]["response"] == "[MASKED_FOR_VIEWER]"

        # SSE rejects long-lived JWT in query string
        bad_sse = await client.get(f"/api/v1/runs/{run.id}/stream?token={v_token}")
        assert bad_sse.status_code == 401

        # Single-use 30s stream ticket works once, then rejects reuse
        ticket_resp = await client.post(f"/api/v1/runs/{run.id}/stream-ticket", headers=headers)
        assert ticket_resp.status_code == 200
        ticket = ticket_resp.json()["ticket"]

        sse_ok = await client.get(f"/api/v1/runs/{run.id}/stream?ticket={ticket}")
        assert sse_ok.status_code == 200
        assert "snapshot" in sse_ok.text

        sse_reuse = await client.get(f"/api/v1/runs/{run.id}/stream?ticket={ticket}")
        assert sse_reuse.status_code == 401


@pytest.mark.asyncio
async def test_nightly_retention_purges_old_steps_but_preserves_audit_events(db_session):
    run = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.COMPLETED.value,
        trigger_source="ui",
        dry_run=True,
        input_payload={"incident_id": "INC-OLD"},
        max_steps=12,
        max_cost_usd=1.0,
    )
    db_session.add(run)
    await db_session.flush()

    old_ts = datetime.now(timezone.utc) - timedelta(days=120)
    db_session.add(
        RunStep(
            run_id=run.id,
            step_order=1,
            agent_role="planner",
            prompt_version_tag="v1.1.0",
            status="completed",
            input_snapshot={},
            tool_calls=[],
            created_at=old_ts,
        )
    )
    db_session.add(
        AuditEvent(
            run_id=run.id,
            actor="system:test",
            event_type="run.triggered",
            payload={"old": True},
            created_at=old_ts,
        )
    )
    await db_session.commit()

    res = await nightly_retention_cleanup({})
    assert res["deleted_run_steps"] == 1

    remaining_steps = (await db_session.execute(select(RunStep))).scalars().all()
    remaining_audits = (await db_session.execute(select(AuditEvent))).scalars().all()
    assert len(remaining_steps) == 0
    assert len(remaining_audits) >= 2  # original + retention.cleanup_completed
