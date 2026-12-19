from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_db
from app.core.redis_client import is_kill_switch_enabled, publish_run_event
from app.core.security import require_role
from app.models.db_models import Approval, Run, User
from app.models.schemas import ApprovalDecideRequest, ApprovalResponse
from app.orchestrator.runner import resume_after_approval
from app.orchestrator.state import ApprovalDecision, RunStatus, compute_payload_hash

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalResponse])
async def list_approvals(
    decision: str = Query(default="pending", pattern=r"^(pending|all)$"),
    _: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
) -> list[ApprovalResponse]:
    stmt = select(Approval).order_by(Approval.created_at.desc())
    if decision == "pending":
        stmt = stmt.where(Approval.decision == ApprovalDecision.PENDING.value)
    rows = (await db.execute(stmt)).scalars().all()
    return [ApprovalResponse.model_validate(r) for r in rows]


@router.post("/{approval_id}/decide", response_model=ApprovalResponse)
async def decide_approval(
    approval_id: UUID,
    body: ApprovalDecideRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
) -> ApprovalResponse:
    approval = (await db.execute(select(Approval).where(Approval.id == approval_id))).scalar_one_or_none()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found")

    if approval.decision != ApprovalDecision.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval already decided as '{approval.decision}'",
        )

    now = datetime.now(timezone.utc)
    expires_at = approval.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    run = (await db.execute(select(Run).where(Run.id == approval.run_id))).scalar_one_or_none()

    if now > expires_at:
        approval.decision = ApprovalDecision.EXPIRED.value
        approval.decision_reason = "SLA window elapsed before decision"
        approval.decided_at = now
        if run is not None:
            run.status = RunStatus.CANCELLED.value
            run.error_message = "Approval SLA expired"
        await record_audit_event(
            db,
            run_id=approval.run_id,
            actor=f"user:{user.email}",
            event_type="approval.expired",
            payload={"approval_id": str(approval.id)},
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval SLA has expired")

    # TOCTOU Integrity Verification before approving
    recomputed_hash = compute_payload_hash(approval.proposed_payload)
    if recomputed_hash != approval.payload_hash:
        await record_audit_event(
            db,
            run_id=approval.run_id,
            actor=f"user:{user.email}",
            event_type="tool.blocked_by_policy",
            payload={
                "reason": "TOCTOU payload_hash mismatch on approval decision",
                "expected": approval.payload_hash,
                "actual": recomputed_hash,
            },
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approval payload integrity verification (TOCTOU hash) failed",
        )

    if body.decision == "approved" and await is_kill_switch_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Emergency Kill Switch active; cannot approve live execution",
        )

    approval.decision = body.decision
    approval.decided_by = user.id
    approval.decision_reason = body.reason
    approval.decided_at = now

    if run is not None:
        if body.decision == "approved":
            run.status = RunStatus.RUNNING.value
        else:
            run.status = RunStatus.CANCELLED.value
            run.error_message = f"Rejected at HITL gate: {body.reason or 'No reason supplied'}"

    await record_audit_event(
        db,
        run_id=approval.run_id,
        actor=f"user:{user.email}",
        event_type=f"approval.{body.decision}",
        payload={
            "approval_id": str(approval.id),
            "payload_hash": approval.payload_hash,
            "reason": body.reason,
        },
    )
    await db.commit()
    await db.refresh(approval)

    await publish_run_event(
        str(approval.run_id),
        {
            "event": f"approval_{body.decision}",
            "approval_id": str(approval.id),
            "run_status": run.status if run else RunStatus.RUNNING.value,
        },
    )

    if body.decision == "approved" and run is not None:
        settings = get_settings()
        if settings.app_env != "test" and not settings.database_url.startswith("sqlite"):
            try:
                from app.workers.arq_worker import get_arq_pool

                pool = await get_arq_pool()
                await pool.enqueue_job("resume_approval_job", str(run.id), str(approval.id))
                return ApprovalResponse.model_validate(approval)
            except Exception:
                pass
        background_tasks.add_task(resume_after_approval, str(run.id), str(approval.id))

    return ApprovalResponse.model_validate(approval)
