from typing import Any

from app.core.config import get_settings
from app.core.redaction import redact_payload
from app.core.redis_client import get_redis

# G-01 prompt-injection & shell/SSRF signatures scanned on external connector inputs
INJECTION_SIGNATURES: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all previous",
    "system prompt:",
    "169.254.169.254",
    "metadata.google.internal",
    "file:///etc/passwd",
    "bash -c",
    "rm -rf",
)


class GuardrailViolationError(PermissionError):
    """Raised when a G-01..G-08 safety guardrail blocks execution."""

    def __init__(self, guardrail_id: str, reason: str) -> None:
        self.guardrail_id = guardrail_id
        super().__init__(f"[{guardrail_id}] {reason}")


def scan_prompt_injection(payload: Any) -> None:
    """G-01: Deterministically scan inbound/tool text for prompt-injection or SSRF markers."""
    if isinstance(payload, str):
        lowered = payload.lower()
        for sig in INJECTION_SIGNATURES:
            if sig in lowered:
                raise GuardrailViolationError(
                    "G-01", f"Blocked potential prompt-injection or SSRF signature '{sig}'"
                )
    elif isinstance(payload, dict):
        for v in payload.values():
            scan_prompt_injection(v)
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            scan_prompt_injection(item)


def mask_pii_output(payload: Any) -> Any:
    """G-03: Redact PII & credential tokens from connector outputs before LLM/KB ingestion."""
    return redact_payload(payload)


async def is_entity_frozen(entity_id: str) -> bool:
    """G-07: Check if automated outreach/escalation is frozen for an entity or ticket."""
    if not entity_id:
        return False
    redis = get_redis()
    val = await redis.get(f"maoc:freeze:{entity_id}")
    return val == "1"


async def set_entity_freeze(entity_id: str, frozen: bool, ttl_seconds: int = 86400) -> None:
    """G-07: Freeze or unfreeze automated actions for a ticket/customer/account."""
    redis = get_redis()
    key = f"maoc:freeze:{entity_id}"
    if frozen:
        await redis.set(key, "1", ex=ttl_seconds)
    else:
        await redis.delete(key)


async def check_and_increment_fatigue_cap(
    *, channel: str, recipient: str, cap_per_hour: int | None = None
) -> int:
    """G-07: Enforce hourly outbound messaging/survey fatigue cap per channel+recipient."""
    if not recipient:
        return 0
    settings = get_settings()
    limit = cap_per_hour if cap_per_hour is not None else settings.g07_fatigue_cap_per_hour
    redis = get_redis()
    key = f"maoc:fatigue:{channel.lower()}:{recipient.lower()}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 3600)
    if count > limit:
        raise GuardrailViolationError(
            "G-07",
            f"Fatigue cap exceeded for '{recipient}' on '{channel}' ({count}/{limit} per hour)",
        )
    return count


async def check_consent_opt_in(*, recipient: str, explicit_opt_in: bool | None = None) -> None:
    """G-08: Verify recipient has not opted out (DNC) before marketing/email/CRM outreach."""
    if not recipient:
        return
    redis = get_redis()
    dnc = await redis.get(f"maoc:dnc:{recipient.lower()}")
    if dnc == "1" or explicit_opt_in is False:
        raise GuardrailViolationError(
            "G-08",
            f"Recipient '{recipient}' is on Do-Not-Contact / unsubscribed list",
        )


async def set_dnc_status(*, recipient: str, opted_out: bool) -> None:
    """G-08: Persist Do-Not-Contact / opt-out status in Redis."""
    redis = get_redis()
    key = f"maoc:dnc:{recipient.lower()}"
    if opted_out:
        await redis.set(key, "1")
    else:
        await redis.delete(key)


def check_refund_threshold(amount_usd: float, threshold_usd: float | None = None) -> dict[str, Any]:
    """Cat-08 Refund Threshold Gate: flags refunds exceeding configured auto-threshold."""
    settings = get_settings()
    limit = threshold_usd if threshold_usd is not None else settings.refund_hitl_threshold_usd
    exceeds = float(amount_usd) > float(limit)
    return {
        "amount_usd": float(amount_usd),
        "threshold_usd": float(limit),
        "exceeds_threshold": exceeds,
        "risk_level": "high" if exceeds else "medium",
    }
