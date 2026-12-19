from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact_payload
from app.models.db_models import AuditEvent


async def record_audit_event(
    db: AsyncSession,
    *,
    actor: str,
    event_type: str,
    payload: dict[str, Any],
    run_id: UUID | None = None,
) -> AuditEvent:
    """Append an immutable audit event with pre-persistence secret/PII redaction."""
    event = AuditEvent(
        run_id=run_id,
        actor=actor,
        event_type=event_type,
        payload=redact_payload(payload),
    )
    db.add(event)
    await db.flush()
    return event
