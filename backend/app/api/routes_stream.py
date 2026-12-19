import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core.db import get_db
from app.core.redis_client import consume_stream_ticket, issue_stream_ticket, subscribe_run_events
from app.core.security import require_role
from app.models.db_models import Run, User
from app.models.schemas import StreamTicketResponse
from app.orchestrator.state import RunStatus

router = APIRouter(prefix="/api/v1/runs", tags=["stream"])


@router.post("/{run_id}/stream-ticket", response_model=StreamTicketResponse)
async def create_stream_ticket(
    run_id: UUID,
    user: User = Depends(require_role("viewer")),
    db: AsyncSession = Depends(get_db),
) -> StreamTicketResponse:
    run = (await db.execute(select(Run.id).where(Run.id == run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    ticket = await issue_stream_ticket(str(run_id), str(user.id), user.role, ttl_seconds=30)
    return StreamTicketResponse(ticket=ticket, expires_in_seconds=30)


@router.get("/{run_id}/stream")
async def stream_run_events(
    run_id: UUID,
    request: Request,
    ticket: str | None = Query(default=None),
    token: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    # Explicitly reject long-lived JWTs passed in URL query strings (Security §2.1 & OPS-12)
    if token is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Long-lived JWTs in query strings are forbidden; request a single-use stream ticket",
        )
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing single-use stream ticket",
        )

    ticket_data = await consume_stream_ticket(ticket)
    if not ticket_data or ticket_data.get("run_id") != str(run_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or already consumed stream ticket",
        )

    run = (await db.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    async def event_generator():
        yield {
            "event": "snapshot",
            "data": json.dumps(
                {
                    "run_id": str(run.id),
                    "run_status": run.status,
                    "step_count": run.step_count,
                    "cost_usd": float(run.cost_usd),
                }
            ),
        }
        if run.status in {
            RunStatus.COMPLETED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELLED.value,
        }:
            return

        async for msg in subscribe_run_events(str(run_id)):
            if await request.is_disconnected():
                break
            yield {"event": "run_update", "data": msg}
            try:
                parsed = json.loads(msg)
                if parsed.get("run_status") in {
                    RunStatus.COMPLETED.value,
                    RunStatus.FAILED.value,
                    RunStatus.CANCELLED.value,
                }:
                    break
            except Exception:
                pass

    return EventSourceResponse(event_generator())
