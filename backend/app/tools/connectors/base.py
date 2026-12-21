from dataclasses import dataclass, field
import time
from typing import Any

import httpx

from app.tools.errors import TransientToolError
from app.tools.ssrf import validate_outbound_url

_OAUTH_TOKEN_CACHE: dict[str, tuple[str, float]] = {}

DEFAULT_API_KEY_HEADERS: dict[str, str] = {
    "espocrm": "X-Api-Key",
    "dolibarr_crm": "DOLAPIKEY",
    "civicrm": "X-Civi-Auth",
    "gitlab_ce": "PRIVATE-TOKEN",
    "chatwoot": "api_access_token",
    "plane": "X-API-Key",
    "invoice_ninja": "X-Ninja-Token",
    "docuseal": "X-Auth-Token",
    "documenso": "Authorization",
    "metabase": "X-Metabase-Session",
    "grafana_oss": "Authorization",
    "uptime_kuma": "Authorization",
}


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
    auth_scheme: str,
    credentials: dict[str, Any],
    connector_id: str = "",
) -> tuple[dict[str, str], dict[str, str]]:
    """Build HTTP headers and query params for all supported OSS authentication schemes."""
    headers: dict[str, str] = {"Accept": "application/json"}
    params: dict[str, str] = {}

    if auth_scheme in {"bearer", "oauth2_client_credentials"}:
        token = str(
            credentials.get("access_token")
            or credentials.get("token")
            or credentials.get("api_key")
            or ""
        )
        if token:
            headers["Authorization"] = f"Bearer {token}"
    elif auth_scheme == "api_key_header":
        header_name = str(
            credentials.get("header_name")
            or DEFAULT_API_KEY_HEADERS.get(connector_id, "X-API-Key")
        )
        api_key = str(credentials.get("api_key") or credentials.get("token") or "")
        if api_key:
            if connector_id == "civicrm" and not api_key.startswith("Bearer "):
                headers[header_name] = f"Bearer {api_key}"
            else:
                headers[header_name] = api_key
    elif auth_scheme == "frappe_token":
        api_key = str(credentials.get("api_key") or credentials.get("token") or "")
        api_secret = str(credentials.get("api_secret") or credentials.get("password") or "")
        if api_key and api_secret:
            headers["Authorization"] = f"token {api_key}:{api_secret}"
        elif api_key and ":" in api_key:
            headers["Authorization"] = f"token {api_key}"
        elif api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    elif auth_scheme == "basic":
        import base64

        username = str(credentials.get("username") or credentials.get("email") or "")
        password = str(
            credentials.get("password")
            or credentials.get("api_token")
            or credentials.get("token")
            or ""
        )
        if username or password:
            raw = f"{username}:{password}".encode("utf-8")
            headers["Authorization"] = f"Basic {base64.b64encode(raw).decode('ascii')}"
    elif auth_scheme == "query_key":
        param_name = str(credentials.get("param_name") or "api_key")
        api_key = str(credentials.get("api_key") or credentials.get("token") or "")
        if api_key:
            params[param_name] = api_key

    return headers, params


async def _resolve_oauth2_token(ctx: ConnectorContext) -> str:
    """Exchange OAuth2 client_id + client_secret for a short-lived Bearer access token."""
    direct = str(
        ctx.credentials.get("access_token")
        or ctx.credentials.get("token")
        or ""
    )
    if direct:
        return direct

    client_id = str(ctx.credentials.get("client_id") or "")
    client_secret = str(ctx.credentials.get("client_secret") or "")
    token_path = str(
        ctx.credentials.get("token_url")
        or ctx.extra_settings.get("token_url")
        or "/oauth/token"
    )
    if not (client_id and client_secret and ctx.base_url):
        return ""

    cache_key = f"{ctx.connector_id}:{ctx.instance_slug}"
    cached = _OAUTH_TOKEN_CACHE.get(cache_key)
    if cached and cached[1] > time.time() + 15:
        return cached[0]

    base = ctx.base_url.rstrip("/")
    token_url = token_path if token_path.startswith(("http://", "https://")) else f"{base}/{token_path.lstrip('/')}"
    validate_outbound_url(
        token_url, resolve_dns=True, allow_trusted_internal=ctx.allow_internal_service
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        payload = resp.json()
        access_token = str(payload.get("access_token") or "")
        expires_in = int(payload.get("expires_in") or 300)
        if access_token:
            _OAUTH_TOKEN_CACHE[cache_key] = (access_token, time.time() + max(30, expires_in))
        return access_token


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

    headers, auth_params = build_auth_headers(
        auth_scheme, ctx.credentials, connector_id=ctx.connector_id
    )
    if auth_scheme == "oauth2_client_credentials" and "Authorization" not in headers:
        oauth_token = await _resolve_oauth2_token(ctx)
        if oauth_token:
            headers["Authorization"] = f"Bearer {oauth_token}"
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


async def http_jsonrpc_request(
    *,
    ctx: ConnectorContext,
    path: str = "/jsonrpc",
    service: str = "object",
    method: str = "execute_kw",
    args: list[Any] | None = None,
    rpc_id: int = 1,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Execute a JSON-RPC 2.0 request (used by Odoo Community CRM and Zabbix)."""
    payload = {
        "jsonrpc": "2.0",
        "method": "call",
        "params": {
            "service": service,
            "method": method,
            "args": args or [],
        },
        "id": rpc_id,
    }
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=path,
        auth_scheme="none",
        json_body=payload,
        timeout_seconds=timeout_seconds,
    )
