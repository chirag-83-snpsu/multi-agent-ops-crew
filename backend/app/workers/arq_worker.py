from datetime import timedelta
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.cron import cron
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.redis_client import get_redis, is_kill_switch_enabled
from app.models.db_models import Run, WorkflowConfig
from app.orchestrator.nodes import set_schedule_sla_callback
from app.orchestrator.runner import resume_after_approval, resume_failed_run, run_crew_execution
from app.orchestrator.state import RunStatus
from app.tools.connectors.catalog_data import register_all_connectors
from app.workers.retention_jobs import nightly_retention_cleanup
from app.workers.sla_jobs import dispatch_approval_notification, expire_approval_job

_arq_pool: ArqRedis | None = None


def parse_arq_redis_settings() -> RedisSettings:
    parsed = urlparse(get_settings().redis_url)
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        password=parsed.password,
        database=int(parsed.path.lstrip("/") or 0),
    )


async def get_arq_pool() -> ArqRedis:
    global _arq_pool
    if _arq_pool is None:
        _arq_pool = await create_pool(parse_arq_redis_settings())
    return _arq_pool


async def _try_acquire_quota(workflow_id: str, max_concurrent: int) -> bool:
    redis = get_redis()
    key = f"quota:{workflow_id}"
    current = await redis.incr(key)
    await redis.expire(key, 3600)
    if current > max_concurrent:
        await redis.decr(key)
        return False
    return True


async def _release_quota(workflow_id: str) -> None:
    redis = get_redis()
    await redis.decr(f"quota:{workflow_id}")


async def execute_run_job(ctx: dict, run_id_str: str) -> dict[str, Any]:
    if await is_kill_switch_enabled():
        return {"run_id": run_id_str, "status": "halted_by_kill_switch"}

    factory = get_session_factory()
    async with factory() as db:
        run_row = (await db.execute(select(Run).where(Run.id == UUID(run_id_str)))).scalar_one_or_none()
        if run_row is None or run_row.status == RunStatus.CANCELLED.value:
            return {"run_id": run_id_str, "status": "skipped"}

        wf = (
            await db.execute(
                select(WorkflowConfig).where(WorkflowConfig.workflow_id == run_row.workflow_id)
            )
        ).scalar_one_or_none()
        quota = wf.concurrency_quota if wf else get_settings().default_concurrency_quota
        workflow_id = run_row.workflow_id

    acquired = await _try_acquire_quota(workflow_id, quota)
    if not acquired:
        # Defer cleanly in ARQ queue when workflow concurrency semaphore is saturated
        pool = ctx.get("redis")
        if pool is not None:
            await pool.enqueue_job("execute_run_job", run_id_str, _defer_by=timedelta(seconds=5))
        return {"run_id": run_id_str, "status": "deferred_quota_full"}

    try:
        return await run_crew_execution(run_id_str)
    finally:
        await _release_quota(workflow_id)


async def resume_approval_job(ctx: dict, run_id_str: str, approval_id_str: str) -> dict[str, Any]:
    if await is_kill_switch_enabled():
        return {"run_id": run_id_str, "status": "halted_by_kill_switch"}
    return await resume_after_approval(run_id_str, approval_id_str)


async def resume_failed_run_job(
    ctx: dict, run_id_str: str, parameter_overrides: dict[str, Any] | None = None
) -> dict[str, Any]:
    if await is_kill_switch_enabled():
        return {"run_id": run_id_str, "status": "halted_by_kill_switch"}
    return await resume_failed_run(run_id_str, parameter_overrides=parameter_overrides)


async def scheduled_ops_check_cron(ctx: dict) -> str:
    """Periodic scheduled ops check guarded by kill switch and Redis concurrency lock."""
    if await is_kill_switch_enabled():
        return "skipped_kill_switch"
    redis = get_redis()
    # Prevent overlapping scheduled runs
    acquired = await redis.set("cron:lock:incident_triage", "1", ex=300, nx=True)
    if not acquired:
        return "skipped_overlap"
    return "cron_heartbeat_ok"


async def _worker_on_startup(ctx: dict) -> None:
    register_all_connectors()

    async def _schedule_sla(run_id: UUID, approval_id: UUID, sla_minutes: int) -> None:
        pool = ctx.get("redis")
        if pool is not None:
            await pool.enqueue_job(
                "expire_approval_job",
                str(run_id),
                str(approval_id),
                _defer_by=timedelta(minutes=sla_minutes),
            )
        await dispatch_approval_notification(
            run_id=str(run_id),
            approval_id=str(approval_id),
            target_system="slack,jira",
            action_summary="Pending external write requires Operator approval",
            sla_minutes=sla_minutes,
        )

    set_schedule_sla_callback(_schedule_sla)


async def _worker_on_shutdown(ctx: dict) -> None:
    set_schedule_sla_callback(None)


class WorkerSettings:
    functions = [
        execute_run_job,
        resume_approval_job,
        resume_failed_run_job,
        expire_approval_job,
        nightly_retention_cleanup,
    ]
    cron_jobs = [
        cron(scheduled_ops_check_cron, minute={0, 15, 30, 45}),
        cron(nightly_retention_cleanup, hour=2, minute=0),
    ]
    redis_settings = parse_arq_redis_settings()
    on_startup = _worker_on_startup
    on_shutdown = _worker_on_shutdown
    max_jobs = 10
