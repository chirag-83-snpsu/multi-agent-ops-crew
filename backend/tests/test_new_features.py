from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes_runs import set_run_enqueue_override
from app.core.config import get_settings
from app.core.seed import seed_initial_data
from app.main import create_app
from app.models.db_models import PromptVersion, Run, RunStep
from app.orchestrator.nodes import _load_prompt_config
from app.orchestrator.state import RunStatus


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return resp.json()["access_token"]


@pytest.mark.asyncio
async def test_service_api_key_lifecycle_and_audit_export(db_session):
    await seed_initial_data(db_session)
    app = create_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        adm_token = await _login(client, "admin@opscrew.dev", "AdminOpsCrew!2026")
        adm_headers = {"Authorization": f"Bearer {adm_token}"}

        # Create maoc_live_... service API key
        created = await client.post(
            "/api/v1/admin/api-keys",
            json={"name": "pagerduty-automation", "workflow_id": "incident_triage", "role": "operator"},
            headers=adm_headers,
        )
        assert created.status_code == 201
        raw_key = created.json()["raw_key"]
        key_id = created.json()["id"]
        assert raw_key.startswith("maoc_live_")

        # Authenticate using X-API-Key
        runs_resp = await client.get("/api/v1/runs", headers={"X-API-Key": raw_key})
        assert runs_resp.status_code == 200

        # Revoke API key -> subsequent calls return 401
        rev = await client.delete(f"/api/v1/admin/api-keys/{key_id}", headers=adm_headers)
        assert rev.status_code == 204
        rejected = await client.get("/api/v1/runs", headers={"X-API-Key": raw_key})
        assert rejected.status_code == 401

        # Audit export CSV & JSON
        csv_resp = await client.get("/api/v1/admin/audit-events/export?format=csv", headers=adm_headers)
        assert csv_resp.status_code == 200
        assert "admin.api_key_created" in csv_resp.text

        json_resp = await client.get("/api/v1/admin/audit-events/export?format=json", headers=adm_headers)
        assert json_resp.status_code == 200
        assert isinstance(json_resp.json(), list)


@pytest.mark.asyncio
async def test_anomaly_detection_triggers_on_2x_cost_spike(db_session):
    await seed_initial_data(db_session)
    now = datetime.now(timezone.utc)

    # 3 baseline runs at $0.005 each
    for idx in range(3):
        r = Run(
            id=uuid4(),
            workflow_id="incident_triage",
            prompt_version_tag="v1.1.0",
            status=RunStatus.COMPLETED.value,
            trigger_source="ui",
            dry_run=True,
            input_payload={"incident_id": f"INC-BASE-{idx}"},
            cost_usd=Decimal("0.005000"),
            created_at=now - timedelta(hours=10 + idx),
        )
        db_session.add(r)
        await db_session.flush()
        db_session.add(
            RunStep(
                run_id=r.id,
                step_order=1,
                agent_role="planner",
                status="completed",
                input_snapshot={},
                tool_calls=[],
                latency_ms=100,
                created_at=now - timedelta(hours=10 + idx),
            )
        )

    # 2 recent runs spiking > 2x in both cost ($0.05) and latency (800ms)
    for idx in range(2):
        r = Run(
            id=uuid4(),
            workflow_id="incident_triage",
            prompt_version_tag="v1.1.0",
            status=RunStatus.COMPLETED.value,
            trigger_source="ui",
            dry_run=True,
            input_payload={"incident_id": f"INC-SPIKE-{idx}"},
            cost_usd=Decimal("0.050000"),
            created_at=now - timedelta(minutes=5 + idx),
        )
        db_session.add(r)
        await db_session.flush()
        db_session.add(
            RunStep(
                run_id=r.id,
                step_order=1,
                agent_role="planner",
                status="completed",
                input_snapshot={},
                tool_calls=[],
                latency_ms=800,
                created_at=now - timedelta(minutes=5 + idx),
            )
        )
    await db_session.commit()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        adm_token = await _login(client, "admin@opscrew.dev", "AdminOpsCrew!2026")
        hdrs = {"Authorization": f"Bearer {adm_token}"}
        anom = await client.get("/api/v1/admin/anomalies", headers=hdrs)
        assert anom.status_code == 200
        body = anom.json()
        assert body["has_anomaly"] is True
        assert body["cost_spike_ratio"] >= 2.0
        assert body["latency_spike_ratio"] >= 2.0


@pytest.mark.asyncio
async def test_run_search_filter_and_replay(db_session):
    await seed_initial_data(db_session)
    enqueued: list[str] = []

    async def _noop(rid: str) -> None:
        enqueued.append(rid)

    set_run_enqueue_override(_noop)
    r1 = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.COMPLETED.value,
        trigger_source="ui",
        dry_run=True,
        input_payload={"incident_id": "INC-SEARCH-ALPHA", "service": "billing"},
    )
    r2 = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.COMPLETED.value,
        trigger_source="ui",
        dry_run=True,
        input_payload={"incident_id": "INC-OTHER-BETA", "service": "search"},
    )
    db_session.add_all([r1, r2])
    await db_session.commit()

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        op_token = await _login(client, "operator@opscrew.dev", "OperatorOpsCrew!2026")
        hdrs = {"Authorization": f"Bearer {op_token}"}

        filtered = await client.get("/api/v1/runs?q=ALPHA", headers=hdrs)
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["items"][0]["id"] == str(r1.id)

        replayed = await client.post(
            f"/api/v1/runs/{r1.id}/replay",
            json={"dry_run": True},
            headers=hdrs,
        )
        assert replayed.status_code == 201
        assert replayed.json()["id"] != str(r1.id)
        assert replayed.json()["input_payload"]["incident_id"] == "INC-SEARCH-ALPHA"

    set_run_enqueue_override(None)


@pytest.mark.asyncio
async def test_api_rate_limit_middleware_blocks_excess_requests(db_session, monkeypatch):
    await seed_initial_data(db_session)
    settings = get_settings()
    monkeypatch.setattr(settings, "api_rate_limit_per_minute", 3)

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for _ in range(3):
            r = await client.get("/api/v1/runs")  # 401 still counts toward rate limit
            assert r.status_code == 401
        r4 = await client.get("/api/v1/runs")
        assert r4.status_code == 429
        assert r4.headers.get("Retry-After") == "60"


@pytest.mark.asyncio
async def test_db_prompt_version_loaded_dynamically(db_session):
    db_session.add(
        PromptVersion(
            workflow_id="incident_triage",
            version_tag="v9.9.9",
            agent_role="planner",
            system_prompt="Custom DB prompt v9.9.9",
            primary_model="gpt-4o-custom",
            fallback_model="claude-custom",
            tool_schema_hash="abc123",
        )
    )
    await db_session.commit()

    cfg = await _load_prompt_config("incident_triage", "v9.9.9", "planner")
    assert cfg["system_prompt"] == "Custom DB prompt v9.9.9"
    assert cfg["primary_model"] == "gpt-4o-custom"
