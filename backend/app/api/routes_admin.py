import csv
import hashlib
import io
import json
import secrets
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.anomaly import evaluate_cost_and_latency_anomalies
from app.core.audit import record_audit_event
from app.core.db import get_db
from app.core.redis_client import is_kill_switch_enabled, set_kill_switch
from app.core.security import require_role
from app.models.db_models import ApiKey, AuditEvent, PromptVersion, User, WorkflowConfig
from app.models.schemas import (
    AnomalyReportResponse,
    ApiKeyCreatedResponse,
    ApiKeyCreateRequest,
    ApiKeyResponse,
    AuditEventResponse,
    KillSwitchRequest,
    KillSwitchResponse,
    PromptVersionCreateRequest,
    PromptVersionResponse,
    UserResponse,
    UserRoleUpdateRequest,
    WorkflowConfigResponse,
    WorkflowConfigUpdateRequest,
)
from app.tools.registry import compute_tool_schema_hash

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/kill-switch", response_model=KillSwitchResponse)
async def get_kill_switch(
    _: User = Depends(require_role("viewer")),
) -> KillSwitchResponse:
    return KillSwitchResponse(enabled=await is_kill_switch_enabled())


@router.post("/kill-switch", response_model=KillSwitchResponse)
async def toggle_kill_switch(
    body: KillSwitchRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> KillSwitchResponse:
    await set_kill_switch(body.enabled)
    now = datetime.now(timezone.utc)
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.kill_switch_toggled",
        payload={"enabled": body.enabled, "reason": body.reason},
    )
    await db.commit()
    return KillSwitchResponse(enabled=body.enabled, updated_at=now)


@router.get("/prompts", response_model=list[PromptVersionResponse])
async def list_prompts(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[PromptVersionResponse]:
    rows = (
        await db.execute(select(PromptVersion).order_by(PromptVersion.created_at.desc()))
    ).scalars().all()
    return [PromptVersionResponse.model_validate(r) for r in rows]


@router.post("/prompts", response_model=PromptVersionResponse, status_code=status.HTTP_201_CREATED)
async def create_prompt_version(
    body: PromptVersionCreateRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> PromptVersionResponse:
    existing = (
        await db.execute(
            select(PromptVersion).where(
                PromptVersion.workflow_id == body.workflow_id,
                PromptVersion.version_tag == body.version_tag,
                PromptVersion.agent_role == body.agent_role,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Prompt version '{body.version_tag}' already exists for {body.workflow_id}/{body.agent_role}",
        )

    pv = PromptVersion(
        workflow_id=body.workflow_id,
        version_tag=body.version_tag,
        agent_role=body.agent_role,
        system_prompt=body.system_prompt,
        primary_model=body.primary_model,
        fallback_model=body.fallback_model,
        tool_schema_hash=compute_tool_schema_hash(),
    )
    db.add(pv)
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.settings_updated",
        payload={
            "resource": "prompt_version",
            "workflow_id": body.workflow_id,
            "version_tag": body.version_tag,
            "agent_role": body.agent_role,
        },
    )
    await db.commit()
    await db.refresh(pv)
    return PromptVersionResponse.model_validate(pv)


@router.get("/workflows", response_model=list[WorkflowConfigResponse])
async def admin_list_workflows(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowConfigResponse]:
    rows = (await db.execute(select(WorkflowConfig).order_by(WorkflowConfig.workflow_id))).scalars().all()
    return [WorkflowConfigResponse.model_validate(r) for r in rows]


@router.patch("/workflows/{workflow_id}", response_model=WorkflowConfigResponse)
async def update_workflow_config(
    workflow_id: str,
    body: WorkflowConfigUpdateRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> WorkflowConfigResponse:
    wf = (
        await db.execute(select(WorkflowConfig).where(WorkflowConfig.workflow_id == workflow_id))
    ).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")

    if body.active_prompt_version is not None:
        wf.active_prompt_version = body.active_prompt_version
    if body.allowed_tools is not None:
        wf.allowed_tools = body.allowed_tools
    if body.max_steps is not None:
        wf.max_steps = body.max_steps
    if body.max_cost_usd is not None:
        wf.max_cost_usd = Decimal(str(body.max_cost_usd))
    if body.concurrency_quota is not None:
        wf.concurrency_quota = body.concurrency_quota
    if body.approval_sla_minutes is not None:
        wf.approval_sla_minutes = body.approval_sla_minutes

    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.settings_updated",
        payload={"resource": "workflow_config", "workflow_id": workflow_id, **body.model_dump(exclude_none=True)},
    )
    await db.commit()
    await db.refresh(wf)
    return WorkflowConfigResponse.model_validate(wf)


@router.get("/users", response_model=list[UserResponse])
async def list_users(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[UserResponse]:
    rows = (await db.execute(select(User).order_by(User.email))).scalars().all()
    return [UserResponse.model_validate(u) for u in rows]


@router.patch("/users/{user_id}/role", response_model=UserResponse)
async def update_user_role(
    user_id: UUID,
    body: UserRoleUpdateRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    target = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    old_role = target.role
    target.role = body.role
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.role_changed",
        payload={"target_user": target.email, "old_role": old_role, "new_role": body.role},
    )
    await db.commit()
    await db.refresh(target)
    return UserResponse.model_validate(target)


@router.get("/audit-events", response_model=list[AuditEventResponse])
async def list_audit_events(
    limit: int = Query(default=100, ge=1, le=500),
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[AuditEventResponse]:
    rows = (
        await db.execute(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
    ).scalars().all()
    return [AuditEventResponse.model_validate(r) for r in rows]


@router.get("/audit-events/export")
async def export_audit_events(
    format: str = Query(default="csv", pattern=r"^(csv|json)$"),
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    rows = (
        await db.execute(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(5000))
    ).scalars().all()

    if format == "json":
        payload = [AuditEventResponse.model_validate(r).model_dump(mode="json") for r in rows]
        buf = io.BytesIO(json.dumps(payload, indent=2).encode("utf-8"))
        return StreamingResponse(
            buf,
            media_type="application/json",
            headers={"Content-Disposition": "attachment; filename=maoc_audit_events.json"},
        )

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(["id", "created_at", "run_id", "actor", "event_type", "payload"])
    for r in rows:
        writer.writerow(
            [
                r.id,
                r.created_at.isoformat(),
                str(r.run_id) if r.run_id else "",
                r.actor,
                r.event_type,
                json.dumps(r.payload),
            ]
        )
    return StreamingResponse(
        io.BytesIO(csv_buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=maoc_audit_events.csv"},
    )


@router.get("/anomalies", response_model=AnomalyReportResponse)
async def get_anomalies(
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> AnomalyReportResponse:
    report = await evaluate_cost_and_latency_anomalies(db)
    if report.has_anomaly:
        await record_audit_event(
            db,
            actor=f"user:{user.email}",
            event_type="admin.anomaly_detected",
            payload={
                "cost_spike_ratio": report.cost_spike_ratio,
                "latency_spike_ratio": report.latency_spike_ratio,
                "alerts": report.alerts,
            },
        )
        await db.commit()
    return AnomalyReportResponse(
        has_anomaly=report.has_anomaly,
        baseline_cost_usd=report.baseline_cost_usd,
        recent_avg_cost_usd=report.recent_avg_cost_usd,
        cost_spike_ratio=report.cost_spike_ratio,
        baseline_latency_ms=report.baseline_latency_ms,
        recent_avg_latency_ms=report.recent_avg_latency_ms,
        latency_spike_ratio=report.latency_spike_ratio,
        alerts=report.alerts,
    )


@router.get("/api-keys", response_model=list[ApiKeyResponse])
async def list_api_keys(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[ApiKeyResponse]:
    rows = (await db.execute(select(ApiKey).order_by(ApiKey.created_at.desc()))).scalars().all()
    return [ApiKeyResponse.model_validate(r) for r in rows]


@router.post("/api-keys", response_model=ApiKeyCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: ApiKeyCreateRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> ApiKeyCreatedResponse:
    raw_key = f"maoc_live_{secrets.token_urlsafe(24)}"
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    prefix = raw_key[:16]
    row = ApiKey(
        name=body.name,
        key_prefix=prefix,
        key_hash=key_hash,
        workflow_id=body.workflow_id,
        role=body.role,
        is_active=True,
    )
    db.add(row)
    await db.flush()
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.api_key_created",
        payload={"key_id": str(row.id), "name": body.name, "role": body.role},
    )
    await db.commit()
    await db.refresh(row)
    return ApiKeyCreatedResponse(
        **ApiKeyResponse.model_validate(row).model_dump(),
        raw_key=raw_key,
    )


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: UUID,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = (await db.execute(select(ApiKey).where(ApiKey.id == key_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
    row.is_active = False
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.api_key_revoked",
        payload={"key_id": str(row.id), "name": row.name},
    )
    await db.commit()
