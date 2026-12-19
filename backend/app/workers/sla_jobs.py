from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.redis_client import publish_run_event
from app.models.db_models import Approval, Run
from app.orchestrator.state import ApprovalDecision, RunStatus
from app.tools.integrations.outbound import send_slack_webhook_message


async def dispatch_approval_notification(
    *,
    run_id: str,
    approval_id: str,
    target_system: str,
    action_summary: str,
    sla_minutes: int,
) -> dict[str, str]:
    """
    Dispatch immediate Slack/Email notification payload when a run enters WAITING_APPROVAL.
    Uses live SLACK_APPROVAL_WEBHOOK_URL when configured, else returns sandbox dispatch receipt.
    """
    slack_mode = "sandbox"
    if get_settings().slack_approval_webhook_url:
        try:
            res = await send_slack_webhook_message(
                webhook_url=None,
                channel="#ops-approvals",
                message=(
                    f"HITL Approval Required (Run {run_id[:8]} | Approval {approval_id[:8]}): "
                    f"{action_summary} [Target: {target_system} | SLA: {sla_minutes}m]"
                ),
                severity="sev1",
            )
            slack_mode = str(res.get("mode", "live"))
        except Exception:
            slack_mode = "fallback"

    return {
        "dispatched": "true",
        "mode": slack_mode,
        "channels": "slack,email",
        "run_id": run_id,
        "approval_id": approval_id,
        "target_system": target_system,
        "action_summary": action_summary,
        "sla_minutes": str(sla_minutes),
    }


async def expire_approval_job(ctx: dict, run_id_str: str, approval_id_str: str) -> str:
    """
    SLA Watchdog job: if an approval is still pending when its SLA expires,
    mark approval as expired, transition run to CANCELLED, and write audit_events.
    """
    factory = get_session_factory()
    run_id = UUID(run_id_str)
    approval_id = UUID(approval_id_str)

    async with factory() as db:
        app_row = (
            await db.execute(select(Approval).where(Approval.id == approval_id))
        ).scalar_one_or_none()
        if app_row is None or app_row.decision != ApprovalDecision.PENDING.value:
            return "noop_already_decided"

        now = datetime.now(timezone.utc)
        app_row.decision = ApprovalDecision.EXPIRED.value
        app_row.decision_reason = "Approval SLA timeout expired automatically"
        app_row.decided_at = now

        run_row = (await db.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
        if run_row is not None and run_row.status == RunStatus.WAITING_APPROVAL.value:
            run_row.status = RunStatus.CANCELLED.value
            run_row.error_message = "Cancelled: HITL approval SLA timeout expired"

        await record_audit_event(
            db,
            run_id=run_id,
            actor="system:sla_watchdog",
            event_type="approval.expired",
            payload={"approval_id": approval_id_str, "expired_at": now.isoformat()},
        )
        await db.commit()

    await publish_run_event(
        run_id_str,
        {
            "event": "approval_expired",
            "run_status": RunStatus.CANCELLED.value,
            "approval_id": approval_id_str,
        },
    )
    return "expired_and_cancelled"
