from typing import Any

from app.tools.connectors.base import ConnectorContext, http_json_request


def _interpolate_path(path_template: str, args_dict: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    remaining = dict(args_dict)
    path = path_template
    for key, val in list(remaining.items()):
        placeholder = "{" + key + "}"
        if placeholder in path:
            path = path.replace(placeholder, str(val))
            remaining.pop(key, None)
    return path, remaining


async def execute_rest_operation(
    *,
    ctx: ConnectorContext,
    tool_name: str,
    method: str,
    path_template: str,
    auth_scheme: str,
    args_dict: dict[str, Any],
    dry_run_fixture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generic REST adapter with deterministic sandbox fallback when unconfigured or dry-run."""
    if not ctx.base_url:
        fixture = dict(dry_run_fixture or {})
        return {
            "ok": True,
            "mode": "sandbox",
            "connector_id": ctx.connector_id,
            "tool_name": tool_name,
            "input_echo": args_dict,
            **fixture,
        }

    path, remaining = _interpolate_path(path_template, args_dict)
    m_upper = method.upper()
    if m_upper in {"GET", "DELETE"}:
        res = await http_json_request(
            ctx=ctx,
            method=m_upper,
            path=path,
            auth_scheme=auth_scheme,
            query_params=remaining,
        )
    else:
        res = await http_json_request(
            ctx=ctx,
            method=m_upper,
            path=path,
            auth_scheme=auth_scheme,
            json_body=remaining,
        )
    return {
        "ok": True,
        "mode": "live",
        "connector_id": ctx.connector_id,
        "tool_name": tool_name,
        "data": res,
    }


async def execute_graphql_operation(
    *,
    ctx: ConnectorContext,
    tool_name: str,
    endpoint_path: str,
    query: str,
    auth_scheme: str,
    variables: dict[str, Any],
    dry_run_fixture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generic GraphQL adapter with deterministic sandbox fallback when unconfigured."""
    if not ctx.base_url:
        fixture = dict(dry_run_fixture or {})
        return {
            "ok": True,
            "mode": "sandbox",
            "connector_id": ctx.connector_id,
            "tool_name": tool_name,
            "variables": variables,
            **fixture,
        }

    res = await http_json_request(
        ctx=ctx,
        method="POST",
        path=endpoint_path or "/graphql",
        auth_scheme=auth_scheme,
        json_body={"query": query, "variables": variables},
    )
    return {
        "ok": True,
        "mode": "live",
        "connector_id": ctx.connector_id,
        "tool_name": tool_name,
        "data": res,
    }
