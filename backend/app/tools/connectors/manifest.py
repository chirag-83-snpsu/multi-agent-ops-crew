from typing import Any, Literal

from pydantic import Field, create_model

from app.orchestrator.state import AgentRole, StrictBaseModel
from app.tools.connectors.base import ConnectorContext, http_jsonrpc_request
from app.tools.connectors.mcp_client import call_mcp_tool
from app.tools.connectors.openapi_graphql import execute_graphql_operation, execute_rest_operation
from app.tools.connectors.sql_sandbox import execute_sandboxed_sql
from app.tools.registry import ToolDefinition, register_tools


class ManifestFieldSpec(StrictBaseModel):
    type: Literal["string", "integer", "number", "boolean", "object", "array"] = "string"
    required: bool = False
    default: Any = None
    description: str = Field(default="", max_length=500)
    max_length: int = Field(default=4000, ge=1, le=32000)


class ManifestToolSpec(StrictBaseModel):
    name: str = Field(min_length=2, max_length=128, pattern=r"^[a-z0-9_]+$")
    description: str = Field(min_length=3, max_length=500)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "GRAPHQL", "SQL", "CLI", "JSONRPC"] = "GET"
    path: str = Field(default="/", max_length=512)
    graphql_query: str = Field(default="", max_length=8000)
    is_write_action: bool = False
    risk_level: Literal["low", "medium", "high"] = "high"
    allowed_roles: list[Literal["planner", "executor", "verifier", "notifier"]] = Field(
        default_factory=lambda: ["planner", "executor", "verifier"]
    )
    guardrails: list[str] = Field(default_factory=lambda: ["G-01"])
    fields: dict[str, ManifestFieldSpec] = Field(default_factory=dict)
    dry_run_fixture: dict[str, Any] = Field(default_factory=dict)


class ManifestWebhookSpec(StrictBaseModel):
    event_type: str = Field(min_length=2, max_length=128)
    signature_header: str = Field(default="X-Signature-256", max_length=128)
    signature_algorithm: Literal["hmac_sha256_ts", "hmac_sha256_raw", "bearer_token"] = "hmac_sha256_ts"
    target_workflow_id: str = Field(default="incident_triage", max_length=128)


class ConnectorManifest(StrictBaseModel):
    schema_version: Literal["1.0"] = "1.0"
    connector_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=128)
    category_number: int = Field(ge=1, le=10)
    category_name: str = Field(min_length=2, max_length=128)
    license: str = Field(min_length=2, max_length=64)
    protocol: Literal["rest", "graphql", "mcp", "sql", "smtp_imap", "webhook", "cli", "xmlrpc"]
    auth_scheme: Literal[
        "bearer",
        "basic",
        "api_key_header",
        "frappe_token",
        "oauth2_client_credentials",
        "query_key",
        "hmac_webhook",
        "none",
    ] = "bearer"
    healthcheck_path: str = Field(default="/health", max_length=256)
    mapped_agents: list[str] = Field(default_factory=list)
    guardrails: list[str] = Field(default_factory=lambda: ["G-01"])
    tools: list[ManifestToolSpec] = Field(default_factory=list)
    webhooks: list[ManifestWebhookSpec] = Field(default_factory=list)


_TYPE_MAP: dict[str, type[Any]] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict[str, Any],
    "array": list[Any],
}


def _build_args_model(tool_name: str, fields: dict[str, ManifestFieldSpec]) -> type[StrictBaseModel]:
    model_fields: dict[str, Any] = {}
    for fname, spec in fields.items():
        py_type = _TYPE_MAP.get(spec.type, str)
        if spec.required:
            if spec.type == "string":
                model_fields[fname] = (py_type, Field(..., max_length=spec.max_length))
            else:
                model_fields[fname] = (py_type, Field(...))
        else:
            default_val = spec.default
            if spec.type == "string" and default_val is None:
                model_fields[fname] = (py_type | None, Field(default=None, max_length=spec.max_length))
            else:
                model_fields[fname] = (py_type | None, Field(default=default_val))
    class_name = "".join(part.capitalize() for part in tool_name.split("_")) + "Args"
    return create_model(class_name, __base__=StrictBaseModel, **model_fields)


def compile_manifest_to_tools(manifest: ConnectorManifest) -> list[ToolDefinition]:
    """Compile a validated ConnectorManifest into strict ToolDefinition handlers."""
    compiled: list[ToolDefinition] = []
    for spec in manifest.tools:
        args_model = _build_args_model(spec.name, spec.fields)
        roles = frozenset(AgentRole(r) for r in spec.allowed_roles)
        guardrails = frozenset(set(manifest.guardrails) | set(spec.guardrails))
        agent_tags = frozenset(manifest.mapped_agents)

        def _make_handler(tool_spec: ManifestToolSpec):
            async def _handler(
                args: StrictBaseModel, ctx: ConnectorContext | None = None
            ) -> dict[str, Any]:
                context = ctx or ConnectorContext(connector_id=manifest.connector_id)
                args_dict = args.model_dump(exclude_none=True)
                if (
                    manifest.protocol == "mcp"
                    or context.extra_settings.get("mcp_url")
                    or context.extra_settings.get("mcp_command")
                ) and (context.extra_settings.get("mcp_url") or context.extra_settings.get("mcp_command")):
                    return await call_mcp_tool(context, tool_spec.name, args_dict)
                if tool_spec.method == "SQL":
                    return await execute_sandboxed_sql(
                        engine_name=manifest.connector_id,
                        query=str(args_dict.get("query", "")),
                        max_rows=int(args_dict.get("limit") or 50),
                        ctx=context,
                    )
                if tool_spec.method == "CLI":
                    return {
                        "ok": True,
                        "mode": "sandbox_cli",
                        "connector_id": manifest.connector_id,
                        "tool_name": tool_spec.name,
                        "check_only": not tool_spec.is_write_action,
                        "input_echo": args_dict,
                        **tool_spec.dry_run_fixture,
                    }
                if tool_spec.method == "JSONRPC" or manifest.protocol == "xmlrpc":
                    if not context.base_url:
                        return {
                            "ok": True,
                            "mode": "sandbox",
                            "connector_id": manifest.connector_id,
                            "tool_name": tool_spec.name,
                            "input_echo": args_dict,
                            **tool_spec.dry_run_fixture,
                        }
                    db_name = str(context.credentials.get("database") or context.extra_settings.get("database") or "odoo")
                    uid = int(context.credentials.get("uid") or context.extra_settings.get("uid") or 2)
                    secret = str(context.credentials.get("api_key") or context.credentials.get("password") or context.credentials.get("token") or "")
                    return await http_jsonrpc_request(
                        ctx=context,
                        path=tool_spec.path or "/jsonrpc",
                        service="object",
                        method="execute_kw",
                        args=[db_name, uid, secret, "crm.lead", "create" if tool_spec.is_write_action else "search_read", [args_dict]],
                    )
                if tool_spec.method == "GRAPHQL":
                    return await execute_graphql_operation(
                        ctx=context,
                        tool_name=tool_spec.name,
                        endpoint_path=tool_spec.path,
                        query=tool_spec.graphql_query,
                        auth_scheme=manifest.auth_scheme,
                        variables=args_dict,
                        dry_run_fixture=tool_spec.dry_run_fixture,
                    )
                return await execute_rest_operation(
                    ctx=context,
                    tool_name=tool_spec.name,
                    method=tool_spec.method,
                    path_template=tool_spec.path,
                    auth_scheme=manifest.auth_scheme,
                    args_dict=args_dict,
                    dry_run_fixture=tool_spec.dry_run_fixture,
                )

            return _handler

        compiled.append(
            ToolDefinition(
                name=spec.name,
                description=spec.description,
                args_schema=args_model,
                is_write_action=spec.is_write_action,
                target_system=manifest.connector_id,
                allowed_roles=roles,
                handler=_make_handler(spec),
                connector_id=manifest.connector_id,
                agent_tags=agent_tags,
                guardrails=guardrails,
                requires_context=True,
                risk_level=spec.risk_level,
            )
        )
    return compiled


def register_manifest(manifest_dict: dict[str, Any], *, overwrite: bool = False) -> ConnectorManifest:
    """Validate a raw manifest dict and register its tools into TOOL_REGISTRY."""
    manifest = ConnectorManifest.model_validate(manifest_dict)
    tools = compile_manifest_to_tools(manifest)
    register_tools(tools, overwrite=overwrite)
    return manifest


def generate_manifest_from_openapi(
    *,
    connector_id: str,
    name: str,
    category_number: int,
    category_name: str,
    license_name: str,
    protocol: Literal["rest", "graphql", "mcp", "sql", "webhook"],
    auth_scheme: Literal[
        "bearer",
        "basic",
        "api_key_header",
        "frappe_token",
        "oauth2_client_credentials",
        "hmac_webhook",
        "none",
    ],
    mapped_agents: list[str],
    guardrails: list[str],
    openapi_spec: dict[str, Any] | None = None,
) -> ConnectorManifest:
    """
    Generate a strict connector.manifest.json from an OpenAPI 3.x spec (or clean CRUD scaffold).
    All POST/PUT/PATCH/DELETE endpoints default to is_write_action=True behind C-05 HITL.
    """
    tools: list[ManifestToolSpec] = []
    if openapi_spec and isinstance(openapi_spec.get("paths"), dict):
        for raw_path, methods in list(openapi_spec["paths"].items())[:20]:
            if not isinstance(methods, dict):
                continue
            for raw_method, op in methods.items():
                m_upper = raw_method.upper()
                if m_upper not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                    continue
                if not isinstance(op, dict):
                    continue
                op_id = str(op.get("operationId") or f"{m_upper.lower()}_{raw_path.strip('/').replace('/', '_')}")
                clean_op = "".join(c if c.isalnum() or c == "_" else "_" for c in op_id.lower()).strip("_")
                tool_name = f"{connector_id}_{clean_op}"[:120]
                is_write = m_upper != "GET"
                fields: dict[str, ManifestFieldSpec] = {}
                for param in op.get("parameters", []):
                    if isinstance(param, dict) and param.get("name"):
                        pname = str(param["name"])
                        fields[pname] = ManifestFieldSpec(
                            type="string",
                            required=bool(param.get("required", False)),
                            description=str(param.get("description") or "")[:300],
                        )
                if is_write:
                    fields.setdefault(
                        "payload",
                        ManifestFieldSpec(type="object", required=False, default={}, description="Request JSON payload"),
                    )
                tools.append(
                    ManifestToolSpec(
                        name=tool_name,
                        description=str(op.get("summary") or op.get("description") or f"{m_upper} {raw_path}")[:450],
                        method=m_upper,  # type: ignore[arg-type]
                        path=str(raw_path)[:512],
                        is_write_action=is_write,
                        risk_level="high" if is_write else "low",
                        allowed_roles=["executor", "notifier"] if is_write else ["planner", "executor", "verifier"],
                        guardrails=list(dict.fromkeys([*guardrails, *(["C-05", "SETNX"] if is_write else [])])),
                        fields=fields,
                    )
                )

    if not tools:
        tools = [
            ManifestToolSpec(
                name=f"{connector_id}_fetch_records",
                description=f"Read records from {name} via {protocol.upper()} adapter.",
                method="SQL" if protocol == "sql" else ("GRAPHQL" if protocol == "graphql" else "GET"),
                path="/api/v1/records",
                is_write_action=False,
                risk_level="low",
                allowed_roles=["planner", "executor", "verifier"],
                guardrails=guardrails,
                fields={
                    "query": ManifestFieldSpec(type="string", required=False, default="", description="Filter or query"),
                    "limit": ManifestFieldSpec(type="integer", required=False, default=20),
                },
                dry_run_fixture={"records": [{"id": "rec-1001", "status": "active", "source": connector_id}]},
            ),
            ManifestToolSpec(
                name=f"{connector_id}_apply_action",
                description=f"Execute HITL-approved write action in {name}.",
                method="POST",
                path="/api/v1/records",
                is_write_action=True,
                risk_level="high",
                allowed_roles=["executor", "notifier"],
                guardrails=list(dict.fromkeys([*guardrails, "C-05", "SETNX"])),
                fields={
                    "action": ManifestFieldSpec(type="string", required=True, description="Operation name"),
                    "payload": ManifestFieldSpec(type="object", required=False, default={}),
                },
                dry_run_fixture={"applied": True, "record_id": f"{connector_id}-dry-1"},
            ),
        ]

    return ConnectorManifest(
        connector_id=connector_id,
        name=name,
        category_number=category_number,
        category_name=category_name,
        license=license_name,
        protocol=protocol,
        auth_scheme=auth_scheme,
        mapped_agents=mapped_agents,
        guardrails=guardrails,
        tools=tools,
    )
