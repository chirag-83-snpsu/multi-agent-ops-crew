import hashlib
import hmac
import json
import time
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_db
from app.core.guardrails import GuardrailViolationError, scan_prompt_injection
from app.core.redaction import redact_payload
from app.core.redis_client import acquire_idempotency_lock, is_kill_switch_enabled
from app.core.vault import decrypt_credentials
from app.models.db_models import Run, TenantConnectorConfig, WorkflowConfig
from app.models.schemas import IncidentTriggerPayload, RunResponse
from app.orchestrator.runner import run_crew_execution
from app.orchestrator.state import RunStatus
from app.workflows.domain_workflows import (
    DOMAIN_WORKFLOW_DEFINITIONS,
    classify_ingress_workflow,
)

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


async def _resolve_provider_config(
    db: AsyncSession, provider: str
) -> tuple[list[str], str, bool]:
    """
    Resolve HMAC secrets, target workflow_id, and whether provider is a dynamic connector.
    Returns (secrets_list, workflow_id, is_dynamic_connector).
    """
    settings = get_settings()
    mapping = {
        "pagerduty": [
            settings.webhook_pagerduty_current_secret,
            settings.webhook_pagerduty_previous_secret,
        ],
        "github": [
            settings.webhook_github_current_secret,
            settings.webhook_github_previous_secret,
        ],
        "slack": [
            settings.webhook_slack_current_secret,
            settings.webhook_slack_previous_secret,
        ],
    }
    if provider in mapping:
        return [s for s in mapping[provider] if s], "incident_triage", False

    connector_cfg = (
        await db.execute(
            select(TenantConnectorConfig)
            .where(
                TenantConnectorConfig.is_enabled.is_(True),
                (TenantConnectorConfig.instance_slug == provider)
                | (TenantConnectorConfig.connector_id == provider),
            )
            .order_by(TenantConnectorConfig.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if connector_cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown webhook provider")

    secrets_list: list[str] = []
    for enc in (connector_cfg.webhook_secret_current_enc, connector_cfg.webhook_secret_previous_enc):
        if enc:
            raw_map = decrypt_credentials(enc)
            if raw_map.get("secret"):
                secrets_list.append(str(raw_map["secret"]))
    wf_target = connector_cfg.target_workflow_id or "incident_triage"
    return secrets_list, wf_target, True


def _normalize_connector_payload(provider: str, parsed_json: dict) -> dict:
    """Normalize generic OSS webhook payloads into an IncidentTriggerPayload-compatible shape."""
    if {"incident_id", "service", "severity", "title", "summary"}.issubset(parsed_json.keys()):
        return parsed_json
    event_id = str(
        parsed_json.get("event_id")
        or parsed_json.get("id")
        or parsed_json.get("alert_id")
        or f"{provider.upper()}-{int(time.time())}"
    )[:64]
    clean_id = "".join(c if c.isalnum() or c in "-_" else "-" for c in event_id)
    if len(clean_id) < 2:
        clean_id = f"EVT-{int(time.time())}"
    return {
        "incident_id": clean_id,
        "service": str(parsed_json.get("service") or provider)[:128],
        "severity": parsed_json.get("severity") if parsed_json.get("severity") in {"sev1", "sev2", "sev3", "sev4"} else "sev2",
        "title": str(parsed_json.get("title") or parsed_json.get("event") or f"{provider} webhook event")[:256],
        "summary": str(parsed_json.get("summary") or json.dumps(parsed_json)[:1500])[:4000],
        "channel": str(parsed_json.get("channel") or "#ops-incidents")[:128],
        "jira_project": str(parsed_json.get("jira_project") or "OPS")[:32],
    }


def _verify_hmac_signature(
    *, secrets_list: list[str], timestamp: str, raw_body: bytes, signature_header: str
) -> bool:
    if not signature_header.startswith("sha256="):
        return False
    provided_sig = signature_header.split("=", 1)[1].strip()
    signed_payload = timestamp.encode("utf-8") + b"." + raw_body
    for secret in secrets_list:
        expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, provided_sig):
            return True
    return False


@router.post("/{provider}", response_model=RunResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_webhook(
    provider: str,
    request: Request,
    background_tasks: BackgroundTasks,
    x_signature_256: str | None = Header(default=None, alias="X-Signature-256"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    db: AsyncSession = Depends(get_db),
) -> RunResponse:
    settings = get_settings()
    provider_norm = provider.lower()
    secrets_list, target_workflow_id, is_dynamic_connector = await _resolve_provider_config(
        db, provider_norm
    )

    # 1. Enforce 256 KB payload cap before reading/DB/Redis
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > settings.webhook_max_body_bytes:
        raise HTTPException(
            status_code=413,
            detail="Webhook payload exceeds 256 KB cap",
        )
    raw_body = await request.body()
    if len(raw_body) > settings.webhook_max_body_bytes:
        raise HTTPException(
            status_code=413,
            detail="Webhook payload exceeds 256 KB cap",
        )

    # 2. Enforce +- 5 min timestamp replay window
    if not x_timestamp or not x_signature_256:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Signature-256 or X-Timestamp header",
        )
    try:
        ts_val = int(x_timestamp)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-Timestamp header",
        ) from exc

    now_ts = int(time.time())
    if abs(now_ts - ts_val) > settings.webhook_replay_window_seconds:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Webhook timestamp outside +/- 5 minute replay window",
        )

    # 3. Constant-time HMAC-SHA256 verification (supports dual-key rotation)
    if not _verify_hmac_signature(
        secrets_list=secrets_list,
        timestamp=x_timestamp,
        raw_body=raw_body,
        signature_header=x_signature_256,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook HMAC signature",
        )

    # 4. Kill switch check
    if await is_kill_switch_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Emergency Kill Switch is active; webhook triggers paused",
        )

    try:
        parsed_json = json.loads(raw_body.decode("utf-8"))
        resolved_workflow_id = (
            classify_ingress_workflow(provider_norm, parsed_json)
            if target_workflow_id == "auto" and isinstance(parsed_json, dict)
            else target_workflow_id
        )
        if is_dynamic_connector and isinstance(parsed_json, dict):
            if resolved_workflow_id in DOMAIN_WORKFLOW_DEFINITIONS:
                domain_schema = DOMAIN_WORKFLOW_DEFINITIONS[resolved_workflow_id]["schema"]
                try:
                    clean_input = domain_schema.model_validate(parsed_json).model_dump()
                except Exception:
                    normalized = _normalize_connector_payload(provider_norm, parsed_json)
                    clean_input = IncidentTriggerPayload.model_validate(normalized).model_dump()
            else:
                normalized = _normalize_connector_payload(provider_norm, parsed_json)
                clean_input = IncidentTriggerPayload.model_validate(normalized).model_dump()
            dedup_id = str(
                clean_input.get("incident_id")
                or clean_input.get("ticket_id")
                or clean_input.get("lead_email")
                or clean_input.get("order_id")
                or clean_input.get("client_id")
                or clean_input.get("customer_email")
                or f"{provider_norm}-{int(time.time())}"
            )
        else:
            clean_input = IncidentTriggerPayload.model_validate(parsed_json).model_dump()
            dedup_id = str(clean_input["incident_id"])
        scan_prompt_injection(clean_input)
    except GuardrailViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Webhook blocked by guardrail: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid webhook payload schema: {exc}",
        ) from exc

    # Redis SETNX deduplication for dynamic connector events carrying an incident/event ID
    if is_dynamic_connector:
        dedup_ok = await acquire_idempotency_lock(
            f"webhook:{provider_norm}:{dedup_id}", ttl_seconds=300
        )
        if not dedup_ok:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate webhook event deduplicated",
            )

    wf = (
        await db.execute(select(WorkflowConfig).where(WorkflowConfig.workflow_id == resolved_workflow_id))
    ).scalar_one_or_none()

    run = Run(
        workflow_id=resolved_workflow_id,
        prompt_version_tag=wf.active_prompt_version if wf else "v1.1.0",
        status=RunStatus.PENDING.value,
        trigger_source="webhook",
        dry_run=False,
        input_payload=redact_payload(clean_input),
        max_steps=wf.max_steps if wf else settings.default_max_steps,
        max_cost_usd=wf.max_cost_usd if wf else Decimal(str(settings.default_max_cost_usd)),
    )
    db.add(run)
    await db.flush()

    await record_audit_event(
        db,
        run_id=run.id,
        actor=f"webhook:{provider_norm}",
        event_type="run.triggered",
        payload={
            "trigger_source": "webhook",
            "provider": provider_norm,
            "incident_id": dedup_id,
            "prompt_version_tag": run.prompt_version_tag,
        },
    )
    await db.commit()
    await db.refresh(run)

    if settings.app_env != "test" and not settings.database_url.startswith("sqlite"):
        try:
            from app.workers.arq_worker import get_arq_pool

            pool = await get_arq_pool()
            await pool.enqueue_job("execute_run_job", str(run.id))
            return RunResponse.model_validate(run)
        except Exception:
            pass

    background_tasks.add_task(run_crew_execution, str(run.id))
    return RunResponse.model_validate(run)
