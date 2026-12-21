from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.anomaly import evaluate_cost_and_latency_anomalies
from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_db
from app.core.redaction import mask_for_viewer, redact_payload
from app.core.redis_client import is_kill_switch_enabled, publish_run_event
from app.core.security import require_role
from app.models.db_models import Approval, Run, RunStep, User, WorkflowConfig
from app.models.schemas import (
    ApprovalResponse,
    IncidentTriggerPayload,
    OverviewMetricsResponse,
    RunCancelRequest,
    RunCreateRequest,
    RunDetailResponse,
    RunListResponse,
    RunReplayRequest,
    RunResponse,
    RunResumeRequest,
    RunStepResponse,
    WorkflowConfigResponse,
)
from app.orchestrator.runner import resume_failed_run, run_crew_execution
from app.orchestrator.state import ApprovalDecision, RunStatus
from app.workflows.domain_workflows import DOMAIN_WORKFLOW_DEFINITIONS

router = APIRouter(prefix="/api/v1", tags=["runs"])

EnqueueRunFn = Callable[[str], Awaitable[None]]
_enqueue_override: EnqueueRunFn | None = None


def set_run_enqueue_override(fn: EnqueueRunFn | None) -> None:
    global _enqueue_override
    _enqueue_override = fn


async def _dispatch_run_background(run_id_str: str, background_tasks: BackgroundTasks) -> None:
    if _enqueue_override is not None:
        await _enqueue_override(run_id_str)
        return

    settings = get_settings()
    if settings.app_env != "test" and not settings.database_url.startswith("sqlite"):
        try:
            from app.workers.arq_worker import get_arq_pool

            pool = await get_arq_pool()
            await pool.enqueue_job("execute_run_job", run_id_str)
            return
        except Exception:
            pass

    background_tasks.add_task(run_crew_execution, run_id_str)


@router.get("/workflows", response_model=list[WorkflowConfigResponse])
async def list_workflows(
    _: User = Depends(require_role("viewer")),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowConfigResponse]:
    rows = (await db.execute(select(WorkflowConfig).order_by(WorkflowConfig.workflow_id))).scalars().all()
    return [WorkflowConfigResponse.model_validate(r) for r in rows]


@router.get("/overview", response_model=OverviewMetricsResponse)
async def get_overview_metrics(
    _: User = Depends(require_role("viewer")),
    db: AsyncSession = Depends(get_db),
) -> OverviewMetricsResponse:
    active_statuses = [RunStatus.PENDING.value, RunStatus.RUNNING.value, RunStatus.RETRYING.value]
    active_runs = (
        await db.execute(select(func.count(Run.id)).where(Run.status.in_(active_statuses)))
    ).scalar_one()
    pending_approvals = (
        await db.execute(
            select(func.count(Approval.id)).where(Approval.decision == ApprovalDecision.PENDING.value)
        )
    ).scalar_one()

    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)
    terminal_runs = (
        await db.execute(
            select(Run.status).where(
                Run.created_at >= seven_days_ago,
                Run.status.in_([RunStatus.COMPLETED.value, RunStatus.FAILED.value]),
            )
        )
    ).scalars().all()
    if terminal_runs:
        completed_count = sum(1 for s in terminal_runs if s == RunStatus.COMPLETED.value)
        success_rate = round((completed_count / len(terminal_runs)) * 100.0, 2)
    else:
        success_rate = 100.0

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    spend_today = (
        await db.execute(
            select(func.coalesce(func.sum(Run.cost_usd), 0)).where(Run.created_at >= today_start)
        )
    ).scalar_one()
    tokens_today = (
        await db.execute(
            select(func.coalesce(func.sum(RunStep.tokens_in + RunStep.tokens_out), 0)).where(
                RunStep.created_at >= today_start
            )
        )
    ).scalar_one()

    anomaly = await evaluate_cost_and_latency_anomalies(db)

    return OverviewMetricsResponse(
        active_runs=int(active_runs or 0),
        pending_approvals=int(pending_approvals or 0),
        success_rate_7d=success_rate,
        token_spend_today_usd=float(spend_today or 0.0),
        total_tokens_today=int(tokens_today or 0),
        kill_switch_enabled=await is_kill_switch_enabled(),
        anomaly_detected=anomaly.has_anomaly,
        anomaly_alerts=anomaly.alerts,
    )


@router.post("/runs", response_model=RunResponse, status_code=status.HTTP_201_CREATED)
async def create_run(
    body: RunCreateRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
) -> RunResponse:
    if not body.dry_run and await is_kill_switch_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Emergency Kill Switch is active; live runs are halted",
        )

    wf = (
        await db.execute(select(WorkflowConfig).where(WorkflowConfig.workflow_id == body.workflow_id))
    ).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")

    if body.workflow_id == "incident_triage":
        try:
            validated = IncidentTriggerPayload.model_validate(body.input_payload)
            clean_payload = validated.model_dump()
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=exc.errors(),
            ) from exc
    elif body.workflow_id in DOMAIN_WORKFLOW_DEFINITIONS:
        domain_schema = DOMAIN_WORKFLOW_DEFINITIONS[body.workflow_id]["schema"]
        try:
            clean_payload = domain_schema.model_validate(body.input_payload).model_dump()
        except ValidationError:
            try:
                clean_payload = IncidentTriggerPayload.model_validate(body.input_payload).model_dump()
            except ValidationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=exc.errors(),
                ) from exc
    else:
        clean_payload = body.input_payload

    settings = get_settings()
    run = Run(
        workflow_id=wf.workflow_id,
        prompt_version_tag=wf.active_prompt_version,
        status=RunStatus.PENDING.value,
        trigger_source="ui",
        triggered_by=user.id,
        dry_run=body.dry_run,
        input_payload=redact_payload(clean_payload),
        max_steps=body.max_steps or wf.max_steps or settings.default_max_steps,
        max_cost_usd=Decimal(str(body.max_cost_usd or wf.max_cost_usd or settings.default_max_cost_usd)),
    )
    db.add(run)
    await db.flush()

    await record_audit_event(
        db,
        run_id=run.id,
        actor=f"user:{user.email}",
        event_type="run.triggered",
        payload={
            "trigger_source": "ui",
            "workflow_id": run.workflow_id,
            "dry_run": run.dry_run,
            "prompt_version_tag": run.prompt_version_tag,
        },
    )
    await db.commit()
    await db.refresh(run)

    await _dispatch_run_background(str(run.id), background_tasks)
    return RunResponse.model_validate(run)


@router.get("/runs", response_model=RunListResponse)
async def list_runs(
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    workflow_id: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=128),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_role("viewer")),
    db: AsyncSession = Depends(get_db),
) -> RunListResponse:
    stmt = select(Run)

    if status_filter is not None:
        stmt = stmt.where(Run.status == status_filter.value)
    if workflow_id:
        stmt = stmt.where(Run.workflow_id == workflow_id)
    if date_from is not None:
        stmt = stmt.where(Run.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(Run.created_at <= date_to)

    rows = (await db.execute(stmt.order_by(Run.created_at.desc()))).scalars().all()
    if q:
        needle = q.strip().lower()
        rows = [
            r
            for r in rows
            if needle in str(r.id).lower()
            or needle in str(r.workflow_id).lower()
            or needle in str(r.input_payload).lower()
        ]

    total = len(rows)
    start = (page - 1) * page_size
    paged = rows[start : start + page_size]

    return RunListResponse(
        items=[RunResponse.model_validate(r) for r in paged],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/runs/{run_id}", response_model=RunDetailResponse)
async def get_run_detail(
    run_id: UUID,
    user: User = Depends(require_role("viewer")),
    db: AsyncSession = Depends(get_db),
) -> RunDetailResponse | dict[str, Any]:
    run = (await db.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    steps = (
        await db.execute(
            select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.step_order.asc())
        )
    ).scalars().all()
    pending_app = (
        await db.execute(
            select(Approval)
            .where(Approval.run_id == run_id, Approval.decision == ApprovalDecision.PENDING.value)
            .order_by(Approval.created_at.desc())
        )
    ).scalar_one_or_none()

    detail = RunDetailResponse(
        **RunResponse.model_validate(run).model_dump(),
        steps=[RunStepResponse.model_validate(s) for s in steps],
        pending_approval=ApprovalResponse.model_validate(pending_app) if pending_app else None,
    )
    if user.role == "viewer":
        return mask_for_viewer(detail.model_dump(mode="json"))
    return detail


@router.post("/runs/{run_id}/resume", response_model=RunResponse)
async def resume_run(
    run_id: UUID,
    body: RunResumeRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
) -> RunResponse:
    if await is_kill_switch_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Emergency Kill Switch is active; cannot resume run",
        )

    run = (await db.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.status != RunStatus.FAILED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only FAILED runs can be resumed (current status: {run.status})",
        )

    run.status = RunStatus.RUNNING.value
    run.error_message = None
    if body.parameter_overrides:
        run.input_payload = redact_payload({**run.input_payload, **body.parameter_overrides})

    await record_audit_event(
        db,
        run_id=run.id,
        actor=f"user:{user.email}",
        event_type="run.resumed",
        payload={"reason": body.reason, "overrides": redact_payload(body.parameter_overrides)},
    )
    await db.commit()
    await db.refresh(run)

    settings = get_settings()
    if settings.app_env != "test" and not settings.database_url.startswith("sqlite"):
        try:
            from app.workers.arq_worker import get_arq_pool

            pool = await get_arq_pool()
            await pool.enqueue_job("resume_failed_run_job", str(run.id), body.parameter_overrides)
            return RunResponse.model_validate(run)
        except Exception:
            pass

    background_tasks.add_task(resume_failed_run, str(run.id), body.parameter_overrides)
    return RunResponse.model_validate(run)


@router.post("/runs/{run_id}/cancel", response_model=RunResponse)
async def cancel_run(
    run_id: UUID,
    body: RunCancelRequest | None = None,
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
) -> RunResponse:
    run = (await db.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    if run.status in {RunStatus.COMPLETED.value, RunStatus.CANCELLED.value}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel run in terminal status '{run.status}'",
        )

    reason = body.reason if body else "Cancelled by operator"
    run.status = RunStatus.CANCELLED.value
    run.error_message = reason

    pending_approvals = (
        await db.execute(
            select(Approval).where(
                Approval.run_id == run_id, Approval.decision == ApprovalDecision.PENDING.value
            )
        )
    ).scalars().all()
    now = datetime.now(timezone.utc)
    for app_row in pending_approvals:
        app_row.decision = ApprovalDecision.REJECTED.value
        app_row.decided_by = user.id
        app_row.decision_reason = f"Run cancelled: {reason}"
        app_row.decided_at = now

    await record_audit_event(
        db,
        run_id=run.id,
        actor=f"user:{user.email}",
        event_type="run.cancelled",
        payload={"reason": reason},
    )
    await db.commit()
    await db.refresh(run)

    await publish_run_event(
        str(run.id),
        {"event": "run_cancelled", "run_status": RunStatus.CANCELLED.value, "reason": reason},
    )
    return RunResponse.model_validate(run)


@router.post("/runs/{run_id}/replay", response_model=RunResponse, status_code=status.HTTP_201_CREATED)
async def replay_run(
    run_id: UUID,
    background_tasks: BackgroundTasks,
    body: RunReplayRequest | None = None,
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
) -> RunResponse:
    source = (await db.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source run not found")

    dry_run = source.dry_run if body is None or body.dry_run is None else body.dry_run
    if not dry_run and await is_kill_switch_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Emergency Kill Switch is active; live replays are halted",
        )

    replayed = Run(
        workflow_id=source.workflow_id,
        prompt_version_tag=source.prompt_version_tag,
        status=RunStatus.PENDING.value,
        trigger_source="ui",
        triggered_by=user.id,
        dry_run=dry_run,
        input_payload=dict(source.input_payload),
        max_steps=source.max_steps,
        max_cost_usd=source.max_cost_usd,
    )
    db.add(replayed)
    await db.flush()

    await record_audit_event(
        db,
        run_id=replayed.id,
        actor=f"user:{user.email}",
        event_type="run.triggered",
        payload={
            "trigger_source": "ui",
            "replayed_from": str(source.id),
            "dry_run": dry_run,
            "prompt_version_tag": replayed.prompt_version_tag,
        },
    )
    await db.commit()
    await db.refresh(replayed)

    await _dispatch_run_background(str(replayed.id), background_tasks)
    return RunResponse.model_validate(replayed)
