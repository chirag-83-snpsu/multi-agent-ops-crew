from dataclasses import dataclass, field
from typing import Any

import httpx

from app.tools.errors import TransientToolError
from app.tools.ssrf import validate_outbound_url


@dataclass
class ConnectorContext:
    """Runtime execution context resolved from the Control Plane Vault for a connector."""

    connector_id: str
    instance_slug: str = "sandbox"
    base_url: str = ""
    credentials: dict[str, Any] = field(default_factory=dict)
    dry_run: bool = False
    allow_internal_service: bool = False
    extra_settings: dict[str, Any] = field(default_factory=dict)

    def secret_values(self) -> list[str]:
        """Return all string secret values so the Gateway can scrub them from any output."""
        return [str(v) for v in self.credentials.values() if isinstance(v, str) and v]


def build_auth_headers(
    auth_scheme: str, credentials: dict[str, Any]
) -> tuple[dict[str, str], dict[str, str]]:
    """Build HTTP headers and query params for common OSS authentication schemes."""
    headers: dict[str, str] = {"Accept": "application/json"}
    params: dict[str, str] = {}

    if auth_scheme == "bearer":
        token = str(credentials.get("token") or credentials.get("api_key") or "")
        if token:
            headers["Authorization"] = f"Bearer {token}"
    elif auth_scheme == "api_key_header":
        header_name = str(credentials.get("header_name") or "X-API-Key")
        api_key = str(credentials.get("api_key") or credentials.get("token") or "")
        if api_key:
            headers[header_name] = api_key
    elif auth_scheme == "basic":
        import base64

        username = str(credentials.get("username") or credentials.get("email") or "")
        password = str(credentials.get("password") or credentials.get("api_token") or "")
        if username or password:
            raw = f"{username}:{password}".encode("utf-8")
            headers["Authorization"] = f"Basic {base64.b64encode(raw).decode('ascii')}"
    elif auth_scheme == "query_key":
        param_name = str(credentials.get("param_name") or "api_key")
        api_key = str(credentials.get("api_key") or "")
        if api_key:
            params[param_name] = api_key

    return headers, params


async def http_json_request(
    *,
    ctx: ConnectorContext,
    method: str,
    path: str,
    auth_scheme: str = "bearer",
    json_body: dict[str, Any] | None = None,
    query_params: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """
    Execute an SSRF-validated HTTP request against a configured connector base_url,
    mapping 429/5xx/transport failures to TransientToolError for bounded Tenacity retries.
    """
    base = ctx.base_url.rstrip("/")
    target = path if path.startswith(("http://", "https://")) else f"{base}/{path.lstrip('/')}"
    validate_outbound_url(
        target, resolve_dns=True, allow_trusted_internal=ctx.allow_internal_service
    )

    headers, auth_params = build_auth_headers(auth_scheme, ctx.credentials)
    if extra_headers:
        headers.update(extra_headers)
    merged_params = {**auth_params, **(query_params or {})}

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.request(
                method=method.upper(),
                url=target,
                json=json_body,
                params=merged_params or None,
                headers=headers,
            )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TransientToolError(f"Connector '{ctx.connector_id}' transport error: {exc}") from exc

    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientToolError(
            f"Connector '{ctx.connector_id}' transient HTTP {resp.status_code}"
        )
    resp.raise_for_status()

    if not resp.content:
        return {"status_code": resp.status_code, "ok": True}
    try:
        parsed = resp.json()
    except Exception:
        return {"status_code": resp.status_code, "text": resp.text[:4000]}
    if isinstance(parsed, dict):
        return parsed
    return {"items": parsed, "count": len(parsed) if isinstance(parsed, list) else 1}
