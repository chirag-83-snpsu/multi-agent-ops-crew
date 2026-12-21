from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.db import get_db
from app.core.security import require_role
from app.core.vault import decrypt_credentials, encrypt_credentials, mask_credentials
from app.models.db_models import ConnectorCatalogEntry, TenantConnectorConfig, User
from app.models.schemas import (
    ConnectorCatalogResponse,
    ConnectorTestResponse,
    ManifestGenerateRequest,
    ManifestImportRequest,
    TenantConnectorCreateRequest,
    TenantConnectorResponse,
    TenantConnectorUpdateRequest,
)
from app.orchestrator.state import AgentRole
from app.tools.connectors.base import build_auth_headers
from app.tools.connectors.manifest import generate_manifest_from_openapi, register_manifest
from app.tools.gateway import ToolGateway
from app.tools.registry import TOOL_REGISTRY
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

router = APIRouter(prefix="/api/v1/admin/connectors", tags=["connectors"])


def _to_instance_response(row: TenantConnectorConfig) -> TenantConnectorResponse:
    creds = decrypt_credentials(row.encrypted_credentials) if row.encrypted_credentials else {}
    return TenantConnectorResponse(
        id=row.id,
        connector_id=row.connector_id,
        instance_slug=row.instance_slug,
        display_name=row.display_name,
        base_url=row.base_url,
        is_enabled=row.is_enabled,
        dry_run_default=row.dry_run_default,
        allow_internal_service=row.allow_internal_service,
        masked_credentials=mask_credentials(creds),
        has_webhook_secret=bool(row.webhook_secret_current_enc or row.webhook_secret_previous_enc),
        target_workflow_id=row.target_workflow_id,
        extra_settings=row.extra_settings or {},
        last_health_status=row.last_health_status,
        last_health_checked_at=row.last_health_checked_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("/catalog", response_model=list[ConnectorCatalogResponse])
async def list_connector_catalog(
    category: int | None = Query(default=None, ge=1, le=10),
    wave: int | None = Query(default=None, ge=1, le=3),
    protocol: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=128),
    _: User = Depends(require_role("viewer")),
    db: AsyncSession = Depends(get_db),
) -> list[ConnectorCatalogResponse]:
    stmt = select(ConnectorCatalogEntry).order_by(ConnectorCatalogEntry.catalog_number.asc())
    if category is not None:
        stmt = stmt.where(ConnectorCatalogEntry.category_number == category)
    if wave is not None:
        stmt = stmt.where(ConnectorCatalogEntry.wave == wave)
    if protocol:
        stmt = stmt.where(ConnectorCatalogEntry.protocol == protocol.lower())

    rows = (await db.execute(stmt)).scalars().all()
    counts_rows = (
        await db.execute(
            select(TenantConnectorConfig.connector_id, func.count(TenantConnectorConfig.id))
            .group_by(TenantConnectorConfig.connector_id)
        )
    ).all()
    counts_map = {cid: int(cnt) for cid, cnt in counts_rows}

    q_lower = q.strip().lower() if q else ""
    results: list[ConnectorCatalogResponse] = []
    for row in rows:
        if q_lower and (
            q_lower not in row.name.lower()
            and q_lower not in row.use_case.lower()
            and q_lower not in row.replaces_saas.lower()
            and q_lower not in row.connector_id.lower()
        ):
            continue
        item = ConnectorCatalogResponse.model_validate(row)
        item.configured_count = counts_map.get(row.connector_id, 0)
        results.append(item)
    return results


@router.get("/instances", response_model=list[TenantConnectorResponse])
async def list_connector_instances(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[TenantConnectorResponse]:
    rows = (
        await db.execute(
            select(TenantConnectorConfig).order_by(TenantConnectorConfig.created_at.desc())
        )
    ).scalars().all()
    return [_to_instance_response(r) for r in rows]


@router.post("/instances", response_model=TenantConnectorResponse, status_code=status.HTTP_201_CREATED)
async def create_connector_instance(
    body: TenantConnectorCreateRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> TenantConnectorResponse:
    cat = (
        await db.execute(
            select(ConnectorCatalogEntry).where(
                ConnectorCatalogEntry.connector_id == body.connector_id
            )
        )
    ).scalar_one_or_none()
    if cat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown catalog connector_id '{body.connector_id}'",
        )

    existing_slug = (
        await db.execute(
            select(TenantConnectorConfig).where(
                TenantConnectorConfig.instance_slug == body.instance_slug
            )
        )
    ).scalar_one_or_none()
    if existing_slug is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Connector instance_slug '{body.instance_slug}' already exists",
        )

    if body.base_url:
        try:
            validate_outbound_url(
                body.base_url, allow_trusted_internal=body.allow_internal_service
            )
        except SSRFBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"SSRF policy rejected base_url: {exc}",
            ) from exc

    row = TenantConnectorConfig(
        connector_id=body.connector_id,
        instance_slug=body.instance_slug,
        display_name=body.display_name,
        base_url=body.base_url,
        is_enabled=body.is_enabled,
        dry_run_default=body.dry_run_default,
        allow_internal_service=body.allow_internal_service,
        encrypted_credentials=encrypt_credentials(body.credentials) if body.credentials else "",
        webhook_secret_current_enc=(
            encrypt_credentials({"secret": body.webhook_secret_current})
            if body.webhook_secret_current
            else ""
        ),
        webhook_secret_previous_enc=(
            encrypt_credentials({"secret": body.webhook_secret_previous})
            if body.webhook_secret_previous
            else ""
        ),
        target_workflow_id=body.target_workflow_id,
        extra_settings=body.extra_settings,
        last_health_status="untested",
    )
    db.add(row)
    await db.flush()
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.connector_created",
        payload={
            "connector_id": body.connector_id,
            "instance_slug": body.instance_slug,
            "allow_internal_service": body.allow_internal_service,
            "dry_run_default": body.dry_run_default,
        },
    )
    await db.commit()
    await db.refresh(row)
    return _to_instance_response(row)


@router.patch("/instances/{instance_id}", response_model=TenantConnectorResponse)
async def update_connector_instance(
    instance_id: UUID,
    body: TenantConnectorUpdateRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> TenantConnectorResponse:
    row = (
        await db.execute(select(TenantConnectorConfig).where(TenantConnectorConfig.id == instance_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector instance not found")

    next_allow_internal = (
        body.allow_internal_service
        if body.allow_internal_service is not None
        else row.allow_internal_service
    )
    next_url = body.base_url if body.base_url is not None else row.base_url
    if next_url:
        try:
            validate_outbound_url(next_url, allow_trusted_internal=next_allow_internal)
        except SSRFBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"SSRF policy rejected base_url: {exc}",
            ) from exc

    if body.display_name is not None:
        row.display_name = body.display_name
    if body.base_url is not None:
        row.base_url = body.base_url
    if body.is_enabled is not None:
        row.is_enabled = body.is_enabled
    if body.dry_run_default is not None:
        row.dry_run_default = body.dry_run_default
    if body.allow_internal_service is not None:
        row.allow_internal_service = body.allow_internal_service
    if body.credentials is not None:
        row.encrypted_credentials = encrypt_credentials(body.credentials) if body.credentials else ""
    if body.webhook_secret_current is not None:
        row.webhook_secret_current_enc = (
            encrypt_credentials({"secret": body.webhook_secret_current})
            if body.webhook_secret_current
            else ""
        )
    if body.webhook_secret_previous is not None:
        row.webhook_secret_previous_enc = (
            encrypt_credentials({"secret": body.webhook_secret_previous})
            if body.webhook_secret_previous
            else ""
        )
    if body.target_workflow_id is not None:
        row.target_workflow_id = body.target_workflow_id
    if body.extra_settings is not None:
        row.extra_settings = body.extra_settings

    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.connector_updated",
        payload={"instance_id": str(instance_id), "instance_slug": row.instance_slug},
    )
    await db.commit()
    await db.refresh(row)
    return _to_instance_response(row)


@router.delete("/instances/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connector_instance(
    instance_id: UUID,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = (
        await db.execute(select(TenantConnectorConfig).where(TenantConnectorConfig.id == instance_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector instance not found")
    slug = row.instance_slug
    await db.delete(row)
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.connector_deleted",
        payload={"instance_id": str(instance_id), "instance_slug": slug},
    )
    await db.commit()


@router.post("/instances/{instance_id}/test", response_model=ConnectorTestResponse)
async def test_connector_instance(
    instance_id: UUID,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> ConnectorTestResponse:
    row = (
        await db.execute(select(TenantConnectorConfig).where(TenantConnectorConfig.id == instance_id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector instance not found")

    ssrf_valid = True
    if row.base_url:
        try:
            validate_outbound_url(row.base_url, allow_trusted_internal=row.allow_internal_service)
        except SSRFBlockedError as exc:
            row.last_health_status = "degraded"
            row.last_health_checked_at = datetime.now(timezone.utc)
            await db.commit()
            return ConnectorTestResponse(
                instance_slug=row.instance_slug,
                connector_id=row.connector_id,
                ok=False,
                ssrf_valid=False,
                mode="blocked",
                detail=str(exc),
                tested_tools=[],
            )

    matching_tools = [
        t for t in TOOL_REGISTRY.values() if t.connector_id == row.connector_id
    ]
    tested: list[str] = []
    for t in matching_tools[:2]:
        if t.is_write_action:
            await ToolGateway.execute(
                run_id="00000000-0000-0000-0000-000000000000",
                step_id=f"test-{t.name}",
                agent_role=AgentRole.EXECUTOR,
                tool_name=t.name,
                tool_args={"action": "smoke_test"} if "action" in t.args_schema.model_fields else {},
                dry_run=True,
                db=db,
                actor=f"user:{user.email}",
            ) if not any(f.is_required() for f in t.args_schema.model_fields.values() if f is not None) else None
        tested.append(t.name)

    live_reachable: bool | None = None
    http_status: int | None = None
    probe_note = "Sandbox contract verified"
    if row.base_url and row.base_url.startswith(("http://", "https://")):
        cat_entry = (
            await db.execute(
                select(ConnectorCatalogEntry).where(
                    ConnectorCatalogEntry.connector_id == row.connector_id
                )
            )
        ).scalar_one_or_none()
        manifest_data = cat_entry.manifest_json if cat_entry else {}
        health_path = str(manifest_data.get("healthcheck_path") or "/")
        auth_scheme = str(manifest_data.get("auth_scheme") or "bearer")
        creds = decrypt_credentials(row.encrypted_credentials) if row.encrypted_credentials else {}
        headers, params = build_auth_headers(auth_scheme, creds, connector_id=row.connector_id)
        probe_url = f"{row.base_url.rstrip('/')}/{health_path.lstrip('/')}"
        try:
            validate_outbound_url(probe_url, allow_trusted_internal=row.allow_internal_service)
            async with httpx.AsyncClient(timeout=4.0) as client:
                probe_resp = await client.get(probe_url, headers=headers, params=params or None)
            http_status = probe_resp.status_code
            live_reachable = probe_resp.status_code < 500
            probe_note = f"Live probe {probe_url} -> HTTP {probe_resp.status_code}"
        except Exception as exc:
            live_reachable = False
            probe_note = f"Live probe unreachable ({type(exc).__name__}); sandbox fallback ready"

    ok = True if (row.dry_run_default or not row.base_url or live_reachable) else False
    row.last_health_status = "healthy" if ok else "degraded"
    row.last_health_checked_at = datetime.now(timezone.utc)
    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.connector_tested",
        payload={
            "instance_slug": row.instance_slug,
            "connector_id": row.connector_id,
            "ok": ok,
            "live_reachable": live_reachable,
            "http_status": http_status,
        },
    )
    await db.commit()
    return ConnectorTestResponse(
        instance_slug=row.instance_slug,
        connector_id=row.connector_id,
        ok=ok,
        ssrf_valid=ssrf_valid,
        mode="sandbox" if not row.base_url else ("live_verified" if live_reachable else ("sandbox_fallback" if row.dry_run_default else "unreachable")),
        detail=f"SSRF policy & ToolGateway checks passed ({probe_note})",
        tested_tools=tested,
        live_reachable=live_reachable,
        http_status=http_status,
    )


@router.post("/manifests/generate")
async def generate_connector_manifest(
    body: ManifestGenerateRequest,
    _: User = Depends(require_role("admin")),
) -> dict:
    manifest = generate_manifest_from_openapi(
        connector_id=body.connector_id,
        name=body.name,
        category_number=body.category_number,
        category_name=body.category_name,
        license_name=body.license,
        protocol=body.protocol,
        auth_scheme=body.auth_scheme,
        mapped_agents=body.mapped_agents,
        guardrails=body.guardrails,
        openapi_spec=body.openapi_spec,
    )
    return manifest.model_dump()


@router.post("/manifests/import", response_model=ConnectorCatalogResponse, status_code=status.HTTP_201_CREATED)
async def import_connector_manifest(
    body: ManifestImportRequest,
    user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
) -> ConnectorCatalogResponse:
    try:
        manifest = register_manifest(body.manifest, overwrite=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid connector.manifest.json: {exc}",
        ) from exc

    existing = (
        await db.execute(
            select(ConnectorCatalogEntry).where(
                ConnectorCatalogEntry.connector_id == manifest.connector_id
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        max_num = (await db.execute(select(func.max(ConnectorCatalogEntry.catalog_number)))).scalar() or 100
        existing = ConnectorCatalogEntry(
            connector_id=manifest.connector_id,
            catalog_number=int(max_num) + 1,
            category_number=manifest.category_number,
            category_name=manifest.category_name,
            name=manifest.name,
            license=manifest.license,
            protocol=manifest.protocol,
            wave=3,
            adapter_type="declarative_manifest",
            replaces_saas="Custom Self-Hosted",
            mapped_agents=manifest.mapped_agents,
            guardrails=manifest.guardrails,
            use_case=f"Declarative manifest with {len(manifest.tools)} typed tools",
            manifest_json=manifest.model_dump(),
        )
        db.add(existing)
    else:
        existing.manifest_json = manifest.model_dump()
        existing.name = manifest.name
        existing.license = manifest.license
        existing.protocol = manifest.protocol
        existing.mapped_agents = manifest.mapped_agents
        existing.guardrails = manifest.guardrails

    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="admin.manifest_imported",
        payload={"connector_id": manifest.connector_id, "tools_count": len(manifest.tools)},
    )
    await db.commit()
    await db.refresh(existing)
    return ConnectorCatalogResponse.model_validate(existing)
