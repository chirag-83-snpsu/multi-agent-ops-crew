"""
Real PostgreSQL 16 + Redis 7 integration tests (no SQLite, no InMemoryRedisFallback).
Run via: uv run --no-sync pytest integration_tests/pg_redis_suite.py -v
"""
import asyncio
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_engine, get_session_factory, reset_db_engine
from app.core.redis_client import (
    InMemoryRedisFallback,
    acquire_idempotency_lock,
    ensure_redis_available,
    get_redis,
    publish_run_event,
    set_redis_override,
    subscribe_run_events,
)
from app.core.seed import seed_initial_data
from app.core.vault import decrypt_credentials, encrypt_credentials
from app.models.db_models import Run, TenantConnectorConfig
from app.orchestrator.state import AgentRole, RunStatus
from app.tools.gateway import ToolGateway


@pytest.fixture(autouse=True)
async def require_real_pg_and_redis():
    db_url = os.environ.get("DATABASE_URL", "")
    redis_url = os.environ.get("REDIS_URL", "")
    assert db_url.startswith("postgresql"), f"Expected postgresql DATABASE_URL, got: {db_url}"
    assert redis_url.startswith("redis://"), f"Expected redis:// REDIS_URL, got: {redis_url}"

    get_settings.cache_clear()
    reset_db_engine()
    set_redis_override(None)
    client = await ensure_redis_available()
    assert not isinstance(client, InMemoryRedisFallback), "Must use real Redis 7, not fallback"
    assert await client.ping() is True
    yield
    engine = get_engine()
    await engine.dispose()
    reset_db_engine()


@pytest.mark.asyncio
async def test_postgres_jsonb_columns_and_containment_query():
    factory = get_session_factory()
    async with factory() as db:
        await seed_initial_data(db)

        # Verify actual PostgreSQL column types are JSONB
        type_rows = (
            await db.execute(
                text(
                    """
                    SELECT table_name, column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND (
                        (table_name = 'runs' AND column_name = 'input_payload')
                        OR (table_name = 'connector_catalog_entries' AND column_name = 'manifest_json')
                      )
                    """
                )
            )
        ).all()
        col_types = {(r[0], r[1]): r[2] for r in type_rows}
        assert col_types[("runs", "input_payload")] == "jsonb"
        assert col_types[("connector_catalog_entries", "manifest_json")] == "jsonb"

        # Insert Run & verify JSONB containment operator (@>)
        run_id = uuid4()
        db.add(
            Run(
                id=run_id,
                workflow_id="incident_triage",
                prompt_version_tag="v1.1.0",
                status=RunStatus.PENDING.value,
                trigger_source="ui",
                dry_run=True,
                input_payload={"incident_id": "PG-JSONB-1", "service": "pg-check"},
            )
        )
        await db.commit()

        matched = (
            await db.execute(
                text("SELECT id FROM runs WHERE input_payload @> :needle"),
                {"needle": json.dumps({"incident_id": "PG-JSONB-1"})},
            )
        ).scalars().all()
        assert run_id in matched

        # Verify 100 catalog entries seeded in PostgreSQL
        cat_count = (
            await db.execute(text("SELECT COUNT(*) FROM connector_catalog_entries"))
        ).scalar_one()
        assert cat_count >= 100


@pytest.mark.asyncio
async def test_postgres_audit_events_immutability_trigger():
    factory = get_session_factory()
    async with factory() as db:
        ev = await record_audit_event(
            db,
            actor="ci:pg_test",
            event_type="ci.immutability_probe",
            payload={"check": "append_only"},
        )
        await db.commit()
        ev_id = ev.id

        with pytest.raises(DBAPIError, match="append-only"):
            await db.execute(
                text("UPDATE audit_events SET actor = 'tampered' WHERE id = :id"),
                {"id": ev_id},
            )
        await db.rollback()

        with pytest.raises(DBAPIError, match="append-only"):
            await db.execute(
                text("DELETE FROM audit_events WHERE id = :id"),
                {"id": ev_id},
            )
        await db.rollback()


@pytest.mark.asyncio
async def test_real_redis_setnx_and_pubsub():
    redis = get_redis()
    lock_key = f"pg-redis-ci:{uuid4()}"

    first = await acquire_idempotency_lock(lock_key, ttl_seconds=120)
    second = await acquire_idempotency_lock(lock_key, ttl_seconds=120)
    assert first is True
    assert second is False
    ttl = await redis.ttl(f"idem:{lock_key}")
    assert ttl > 0

    run_id = str(uuid4())
    received: list[dict] = []

    async def _reader():
        async for raw_msg in subscribe_run_events(run_id):
            received.append(json.loads(raw_msg))
            if len(received) >= 1:
                break

    sub_task = asyncio.create_task(_reader())
    await asyncio.sleep(0.25)
    await publish_run_event(run_id, {"event": "ci_pubsub_ping", "status": "ok"})
    await asyncio.wait_for(sub_task, timeout=5.0)
    assert len(received) == 1
    assert received[0]["event"] == "ci_pubsub_ping"
    assert received[0]["run_id"] == run_id


@pytest.mark.asyncio
async def test_postgres_vault_connector_and_tool_gateway_roundtrip():
    factory = get_session_factory()
    async with factory() as db:
        await seed_initial_data(db)
        slug = f"ci-chatwoot-{uuid4().hex[:8]}"
        cfg = TenantConnectorConfig(
            connector_id="chatwoot",
            instance_slug=slug,
            display_name="CI Chatwoot",
            base_url="",
            is_enabled=True,
            dry_run_default=True,
            allow_internal_service=True,
            encrypted_credentials=encrypt_credentials({"api_key": "ci-secret-token-123"}),
            target_workflow_id="support_triage",
        )
        db.add(cfg)
        await db.commit()

        res = await ToolGateway.execute(
            run_id=str(uuid4()),
            step_id="pg-gw-1",
            agent_role=AgentRole.EXECUTOR,
            tool_name="chatwoot_create_draft_reply",
            tool_args={
                "conversation_id": 10,
                "ticket_id": "T-10",
                "content": "Diagnostic summary",
            },
            dry_run=True,
            db=db,
        )
        assert res["simulated"] is True
        assert decrypt_credentials(cfg.encrypted_credentials)["api_key"] == "ci-secret-token-123"
        entry = (
            await db.execute(
                text("SELECT connector_id FROM connector_catalog_entries WHERE connector_id = 'chatwoot'")
            )
        ).scalar_one()
        assert entry == "chatwoot"
        await db.delete(cfg)
        await db.commit()
