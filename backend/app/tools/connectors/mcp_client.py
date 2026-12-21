import asyncio
import json
from typing import Any

import httpx

from app.tools.connectors.base import ConnectorContext, build_auth_headers
from app.tools.errors import ToolPolicyError, TransientToolError
from app.tools.ssrf import validate_outbound_url

ALLOWED_STDIO_BINARIES = frozenset({"uvx", "npx", "python", "python3", "node"})


async def _stdio_jsonrpc_call(
    command: list[str],
    method: str,
    params: dict[str, Any],
    timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    """Execute a bounded MCP JSON-RPC 2.0 request over stdio using an allow-listed binary."""
    if not command or command[0] not in ALLOWED_STDIO_BINARIES:
        raise ToolPolicyError(
            f"MCP stdio binary '{command[0] if command else ''}' is not in allow-list {sorted(ALLOWED_STDIO_BINARIES)}"
        )

    proc = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    init_req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "maoc-gateway", "version": "1.1.0"},
        },
    }
    call_req = {"jsonrpc": "2.0", "id": 2, "method": method, "params": params}
    payload = (json.dumps(init_req) + "\n" + json.dumps(call_req) + "\n").encode("utf-8")

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(input=payload), timeout=timeout_seconds
        )
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise TransientToolError(f"MCP stdio request '{method}' timed out") from exc

    lines = [ln.strip() for ln in stdout_bytes.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    for ln in reversed(lines):
        try:
            msg = json.loads(ln)
            if msg.get("id") == 2:
                if "error" in msg:
                    raise ToolPolicyError(f"MCP server error: {msg['error']}")
                return msg.get("result", {})
        except json.JSONDecodeError:
            continue
    err_txt = stderr_bytes.decode("utf-8", errors="replace")[:400]
    raise TransientToolError(f"MCP stdio '{method}' returned no JSON-RPC response: {err_txt}")


async def _http_jsonrpc_call(
    ctx: ConnectorContext,
    mcp_url: str,
    method: str,
    params: dict[str, Any],
    timeout_seconds: float = 12.0,
) -> dict[str, Any]:
    """Execute a Streamable-HTTP MCP JSON-RPC 2.0 call with strict SSRF validation."""
    validate_outbound_url(
        mcp_url, resolve_dns=True, allow_trusted_internal=ctx.allow_internal_service
    )
    headers, _ = build_auth_headers("bearer", ctx.credentials)
    headers["Content-Type"] = "application/json"
    headers["Accept"] = "application/json, text/event-stream"

    rpc_body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(mcp_url, json=rpc_body, headers=headers)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TransientToolError(f"MCP HTTP transport error for '{ctx.connector_id}': {exc}") from exc

    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientToolError(f"MCP server HTTP {resp.status_code}")
    resp.raise_for_status()

    data = resp.json()
    if "error" in data:
        raise ToolPolicyError(f"MCP JSON-RPC error: {data['error']}")
    return data.get("result", data)


async def discover_mcp_tools(ctx: ConnectorContext) -> dict[str, Any]:
    """Discover tools exposed by an OSS app's native MCP server (or return sandbox manifest)."""
    mcp_url = str(ctx.extra_settings.get("mcp_url") or "")
    mcp_cmd = ctx.extra_settings.get("mcp_command")
    if mcp_url:
        res = await _http_jsonrpc_call(ctx, mcp_url, "tools/list", {})
        return {"mode": "live_mcp_http", "connector_id": ctx.connector_id, **res}
    if isinstance(mcp_cmd, list) and mcp_cmd:
        res = await _stdio_jsonrpc_call([str(x) for x in mcp_cmd], "tools/list", {})
        return {"mode": "live_mcp_stdio", "connector_id": ctx.connector_id, **res}
    return {
        "mode": "sandbox",
        "connector_id": ctx.connector_id,
        "tools": [{"name": f"{ctx.connector_id}_read", "description": "Sandboxed MCP tool"}],
    }


async def call_mcp_tool(
    ctx: ConnectorContext, tool_name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Invoke a tool via Streamable-HTTP or stdio MCP transport, falling back cleanly to sandbox."""
    mcp_url = str(ctx.extra_settings.get("mcp_url") or "")
    mcp_cmd = ctx.extra_settings.get("mcp_command")
    params = {"name": tool_name, "arguments": arguments}
    if mcp_url:
        res = await _http_jsonrpc_call(ctx, mcp_url, "tools/call", params)
        return {"ok": True, "mode": "live_mcp_http", "connector_id": ctx.connector_id, "result": res}
    if isinstance(mcp_cmd, list) and mcp_cmd:
        res = await _stdio_jsonrpc_call([str(x) for x in mcp_cmd], "tools/call", params)
        return {"ok": True, "mode": "live_mcp_stdio", "connector_id": ctx.connector_id, "result": res}
    return {
        "ok": True,
        "mode": "sandbox",
        "connector_id": ctx.connector_id,
        "tool_name": tool_name,
        "arguments": arguments,
    }
