import copy
import re
from typing import Any

# Sensitive key names whose values must always be scrubbed before persistence
SENSITIVE_KEYS = {
    "password",
    "passwd",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "secret",
    "client_secret",
    "authorization",
    "private_key",
    "x-api-key",
}

REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Bearer & Basic auth headers
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "[REDACTED_BEARER_TOKEN]"),
    (re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/=]{8,}"), "[REDACTED_BASIC_AUTH]"),
    # JWTs (three base64url segments)
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    # AWS Access Key IDs
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # GitHub tokens
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    # Slack tokens
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "[REDACTED_SLACK_TOKEN]"),
    # OpenAI / Anthropic / Stripe-like prefixed keys
    (re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    # MAOC service keys
    (re.compile(r"\bmaoc_(?:live|test)_[A-Za-z0-9_-]{12,}\b"), "[REDACTED_SERVICE_KEY]"),
    # Email addresses
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    # US SSNs
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    # Phone numbers (international / US formats)
    (re.compile(r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b"), "[REDACTED_PHONE]"),
    # Credit card numbers (13-19 digits with optional spaces/dashes)
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_CARD]"),
]


def redact_text(text: str) -> str:
    """Replace secrets and PII in a string with deterministic [REDACTED_<TYPE>] markers."""
    result = text
    for pattern, replacement in REDACTION_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_payload(value: Any, *, key_hint: str | None = None) -> Any:
    """Recursively scrub secrets and PII from dicts, lists, and strings."""
    if key_hint and key_hint.lower() in SENSITIVE_KEYS:
        return "[REDACTED_SECRET]"

    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            str(k): redact_payload(v, key_hint=str(k))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, tuple):
        return [redact_payload(item) for item in value]
    return value


def mask_for_viewer(run_detail: dict[str, Any]) -> dict[str, Any]:
    """
    Mask raw sensitive tool payloads, headers, and detailed input/output snapshots
    for Viewer RBAC responses while keeping timeline, status, latency, and summaries.
    """
    masked = copy.deepcopy(run_detail)
    if isinstance(masked.get("input_payload"), dict):
        summary_keys = {"incident_id", "service", "severity", "title"}
        masked["input_payload"] = {
            k: (v if k in summary_keys else "[MASKED_FOR_VIEWER]")
            for k, v in masked["input_payload"].items()
        }

    steps = masked.get("steps") or []
    for step in steps:
        if isinstance(step, dict):
            step["input_snapshot"] = {"masked": True, "reason": "Viewer role redaction"}
            if isinstance(step.get("output_snapshot"), dict):
                safe_keys = {"verdict", "status", "headline", "incident_summary"}
                step["output_snapshot"] = {
                    k: (v if k in safe_keys else "[MASKED_FOR_VIEWER]")
                    for k, v in step["output_snapshot"].items()
                }
            if isinstance(step.get("tool_calls"), list):
                step["tool_calls"] = [
                    {
                        "tool_name": tc.get("tool_name"),
                        "is_write_action": tc.get("is_write_action", False),
                        "status": tc.get("status", "completed"),
                        "simulated": tc.get("simulated", False),
                        "args": "[MASKED_FOR_VIEWER]",
                        "response": "[MASKED_FOR_VIEWER]",
                    }
                    for tc in step["tool_calls"]
                    if isinstance(tc, dict)
                ]
    return masked
