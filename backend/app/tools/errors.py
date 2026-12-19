class ToolPolicyError(PermissionError):
    """Raised on allow-list, kill switch, SSRF, schema, guardrail, or TOCTOU policy violations."""


class TransientToolError(RuntimeError):
    """Raised on transient network/5xx/429 errors eligible for bounded Tenacity retries."""
