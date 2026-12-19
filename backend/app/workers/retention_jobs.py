from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.models.db_models import RunStep


async def nightly_retention_cleanup(ctx: dict) -> dict[str, int]:
    """
    Purge run_steps older than RETENTION_RUN_STEPS_DAYS (default: 90d).
    Never mutates or deletes audit_events (retained >= 365d as immutable compliance archive).
    """
    settings = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_run_steps_days)

    factory = get_session_factory()
    async with factory() as db:
        result = await db.execute(delete(RunStep).where(RunStep.created_at < cutoff))
        deleted_steps = int(result.rowcount or 0)
        await record_audit_event(
            db,
            actor="system:retention_cron",
            event_type="retention.cleanup_completed",
            payload={
                "deleted_run_steps": deleted_steps,
                "retention_days": settings.retention_run_steps_days,
                "cutoff": cutoff.isoformat(),
            },
        )
        await db.commit()

    return {"deleted_run_steps": deleted_steps}
