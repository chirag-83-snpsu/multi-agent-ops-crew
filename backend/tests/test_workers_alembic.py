from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.redis_client import set_kill_switch
from app.workers.arq_worker import (
    _release_quota,
    _try_acquire_quota,
    execute_run_job,
    parse_arq_redis_settings,
)


def test_arq_redis_settings_parser():
    cfg = parse_arq_redis_settings()
    assert cfg.host
    assert isinstance(cfg.port, int)


@pytest.mark.asyncio
async def test_arq_quota_semaphore_and_kill_switch():
    assert await _try_acquire_quota("incident_triage", 1) is True
    assert await _try_acquire_quota("incident_triage", 1) is False
    await _release_quota("incident_triage")
    assert await _try_acquire_quota("incident_triage", 1) is True

    await set_kill_switch(True)
    res = await execute_run_job({}, str(uuid4()))
    assert res["status"] == "halted_by_kill_switch"
    await set_kill_switch(False)


def test_alembic_upgrade_and_downgrade_migrations(tmp_path: Path, monkeypatch):
    from app.core.config import get_settings

    db_file = tmp_path / "alembic_check.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("MIGRATION_DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    try:
        command.upgrade(alembic_cfg, "head")
        sync_engine = create_engine(f"sqlite:///{db_file.as_posix()}")
        tables = set(inspect(sync_engine).get_table_names())
        assert {
            "users",
            "prompt_versions",
            "workflow_configs",
            "runs",
            "run_steps",
            "approvals",
            "audit_events",
            "api_keys",
            "connector_catalog_entries",
            "tenant_connector_configs",
        }.issubset(tables)

        command.downgrade(alembic_cfg, "0001_initial_schema")
        tables_after = set(inspect(sync_engine).get_table_names())
        assert "connector_catalog_entries" not in tables_after
        assert "tenant_connector_configs" not in tables_after
        assert "runs" in tables_after
        sync_engine.dispose()
    finally:
        get_settings.cache_clear()
