from typing import Any, Literal

from pydantic import Field

from app.orchestrator.state import AgentRole, StrictBaseModel
from app.tools.connectors.base import ConnectorContext, http_json_request, http_jsonrpc_request
from app.tools.registry import ToolDefinition, register_tools

CRMAppId = Literal[
    "twenty_crm",
    "espocrm",
    "suitecrm",
    "frappe_crm",
    "odoo_crm",
    "dolibarr_crm",
    "krayin_crm",
    "civicrm",
    "monica_crm",
    "mautic",
]


class CrmSearchRecordsArgs(StrictBaseModel):
    crm_app: CRMAppId = "twenty_crm"
    query: str = Field(min_length=1, max_length=256)
    limit: int = Field(default=10, ge=1, le=50)


class CrmUpsertRecordArgs(StrictBaseModel):
    crm_app: CRMAppId = "twenty_crm"
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=200)
    company: str = Field(default="Acme Corp", max_length=200)
    stage: Literal["NEW", "QUALIFIED", "PROPOSAL", "NEGOTIATION", "CLOSED_WON"] = "QUALIFIED"
    notes: str = Field(default="", max_length=2000)


def _split_name(full_name: str) -> tuple[str, str]:
    parts = [p for p in full_name.strip().split() if p]
    if not parts:
        return "Lead", "Contact"
    if len(parts) == 1:
        return parts[0], "Lead"
    return parts[0], " ".join(parts[1:])


async def execute_crm_search(
    crm_app: CRMAppId, query: str, limit: int, ctx: ConnectorContext
) -> dict[str, Any]:
    """Search leads/contacts in any of the 10 Free OSS CRM integrations."""
    if not ctx.base_url:
        return {
            "ok": True,
            "mode": "sandbox",
            "connector": crm_app,
            "query": query,
            "leads": [
                {
                    "id": f"{crm_app}-lead-101",
                    "name": "Acme Ops",
                    "email": query if "@" in query else "ops@acme.example",
                    "company": "Acme Corp",
                    "stage": "QUALIFIED",
                    "source": crm_app,
                }
            ],
        }

    if crm_app == "twenty_crm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/graphql",
            auth_scheme="bearer",
            json_body={
                "query": (
                    "query SearchPeople($limit: Int, $filter: PersonFilterInput) { "
                    "people(first: $limit, filter: $filter) { "
                    "edges { node { id name { firstName lastName } emails { primaryEmail } } } } }"
                ),
                "variables": {
                    "limit": limit,
                    "filter": (
                        {"emails": {"primaryEmail": {"ilike": f"%{query}%"}}}
                        if "@" in query
                        else {"name": {"lastName": {"ilike": f"%{query}%"}}}
                    ),
                },
            },
        )
    if crm_app == "espocrm":
        return await http_json_request(
            ctx=ctx,
            method="GET",
            path="/api/v1/Lead",
            auth_scheme="api_key_header",
            query_params={"maxSize": limit, "where[0][type]": "contains", "where[0][attribute]": "emailAddress" if "@" in query else "name", "where[0][value]": query},
        )
    if crm_app == "suitecrm":
        return await http_json_request(
            ctx=ctx,
            method="GET",
            path="/Api/V8/module/Leads",
            auth_scheme="oauth2_client_credentials",
            query_params={"page[size]": limit, "filter[email1][eq]" if "@" in query else "filter[last_name][lk]": query},
        )
    if crm_app == "frappe_crm":
        return await http_json_request(
            ctx=ctx,
            method="GET",
            path="/api/resource/CRM Lead",
            auth_scheme="frappe_token",
            query_params={
                "fields": '["name","lead_name","email","organization","status"]',
                "limit_page_length": limit,
            },
        )
    if crm_app == "odoo_crm":
        db_name = str(ctx.credentials.get("database") or ctx.extra_settings.get("database") or "odoo")
        uid = int(ctx.credentials.get("uid") or ctx.extra_settings.get("uid") or 2)
        api_key = str(ctx.credentials.get("api_key") or ctx.credentials.get("password") or ctx.credentials.get("token") or "")
        return await http_jsonrpc_request(
            ctx=ctx,
            path="/jsonrpc",
            service="object",
            method="execute_kw",
            args=[
                db_name,
                uid,
                api_key,
                "crm.lead",
                "search_read",
                [[["email_from" if "@" in query else "name", "ilike", query]]],
                {"fields": ["id", "name", "email_from", "partner_name", "stage_id"], "limit": limit},
            ],
        )
    if crm_app == "dolibarr_crm":
        return await http_json_request(
            ctx=ctx,
            method="GET",
            path="/api/index.php/thirdparties",
            auth_scheme="api_key_header",
            query_params={"limit": limit, "sqlfilters": f"(t.nom:like:'%{query}%') or (t.email:like:'%{query}%')"},
        )
    if crm_app == "krayin_crm":
        return await http_json_request(
            ctx=ctx,
            method="GET",
            path="/api/v1/leads",
            auth_scheme="bearer",
            query_params={"search": query, "limit": limit},
        )
    if crm_app == "civicrm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/civicrm/ajax/api4/Contact/get",
            auth_scheme="api_key_header",
            json_body={
                "select": ["id", "display_name", "email_primary.email"],
                "where": [["display_name", "CONTAINS", query]],
                "limit": limit,
            },
        )
    if crm_app == "monica_crm":
        return await http_json_request(
            ctx=ctx,
            method="GET",
            path="/api/contacts",
            auth_scheme="bearer",
            query_params={"query": query, "limit": limit},
        )
    # mautic
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path="/api/contacts",
        auth_scheme="oauth2_client_credentials",
        query_params={"search": query, "limit": limit},
    )


async def execute_crm_upsert(
    *,
    crm_app: CRMAppId,
    email: str,
    full_name: str,
    company: str,
    stage: str,
    notes: str,
    ctx: ConnectorContext,
) -> dict[str, Any]:
    """Create or update a qualified lead/contact in any of the 10 Free OSS CRMs."""
    if not ctx.base_url:
        return {
            "ok": True,
            "mode": "sandbox",
            "upserted": True,
            "connector": crm_app,
            "email": email,
            "full_name": full_name,
            "company": company,
            "stage": stage,
        }

    first_name, last_name = _split_name(full_name)
    if crm_app == "twenty_crm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/rest/people",
            auth_scheme="bearer",
            json_body={
                "name": {"firstName": first_name, "lastName": last_name},
                "emails": {"primaryEmail": email},
                "jobTitle": f"{stage} ({company})",
            },
        )
    if crm_app == "espocrm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/api/v1/Lead",
            auth_scheme="api_key_header",
            json_body={
                "firstName": first_name,
                "lastName": last_name,
                "emailAddress": email,
                "accountName": company,
                "status": "Assigned" if stage == "QUALIFIED" else "New",
                "description": notes,
            },
        )
    if crm_app == "suitecrm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/Api/V8/module",
            auth_scheme="oauth2_client_credentials",
            json_body={
                "data": {
                    "type": "Leads",
                    "attributes": {
                        "first_name": first_name,
                        "last_name": last_name,
                        "email1": email,
                        "account_name": company,
                        "status": stage,
                        "description": notes,
                    },
                }
            },
        )
    if crm_app == "frappe_crm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/api/resource/CRM Lead",
            auth_scheme="frappe_token",
            json_body={
                "first_name": first_name,
                "last_name": last_name,
                "lead_name": full_name,
                "email": email,
                "organization": company,
                "status": "Qualified" if stage == "QUALIFIED" else "New",
            },
        )
    if crm_app == "odoo_crm":
        db_name = str(ctx.credentials.get("database") or ctx.extra_settings.get("database") or "odoo")
        uid = int(ctx.credentials.get("uid") or ctx.extra_settings.get("uid") or 2)
        api_key = str(ctx.credentials.get("api_key") or ctx.credentials.get("password") or ctx.credentials.get("token") or "")
        return await http_jsonrpc_request(
            ctx=ctx,
            path="/jsonrpc",
            service="object",
            method="execute_kw",
            args=[
                db_name,
                uid,
                api_key,
                "crm.lead",
                "create",
                [{
                    "name": f"{company} — {full_name}",
                    "contact_name": full_name,
                    "partner_name": company,
                    "email_from": email,
                    "description": notes or f"Stage: {stage}",
                }],
            ],
        )
    if crm_app == "dolibarr_crm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/api/index.php/thirdparties",
            auth_scheme="api_key_header",
            json_body={
                "name": company,
                "name_alias": full_name,
                "email": email,
                "client": "2" if stage in {"NEW", "QUALIFIED"} else "1",
                "note_private": notes or stage,
            },
        )
    if crm_app == "krayin_crm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/api/v1/leads",
            auth_scheme="bearer",
            json_body={
                "title": f"{company} - {full_name}",
                "description": notes or f"Stage: {stage}",
                "person": {"name": full_name, "emails": [{"value": email, "label": "work"}]},
            },
        )
    if crm_app == "civicrm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/civicrm/ajax/api4/Contact/create",
            auth_scheme="api_key_header",
            json_body={
                "values": {
                    "contact_type": "Individual",
                    "first_name": first_name,
                    "last_name": last_name,
                    "organization_name": company,
                    "email_primary.email": email,
                }
            },
        )
    if crm_app == "monica_crm":
        return await http_json_request(
            ctx=ctx,
            method="POST",
            path="/api/contacts",
            auth_scheme="bearer",
            json_body={
                "first_name": first_name,
                "last_name": last_name,
                "gender_id": 1,
                "is_partial": False,
                "email": email,
            },
        )
    # mautic
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/api/contacts/new",
        auth_scheme="oauth2_client_credentials",
        json_body={
            "firstname": first_name,
            "lastname": last_name,
            "email": email,
            "company": company,
            "tags": [stage.lower()],
        },
    )


async def _handle_crm_search(args: CrmSearchRecordsArgs, ctx: ConnectorContext) -> dict[str, Any]:
    return await execute_crm_search(args.crm_app, args.query, args.limit, ctx)


async def _handle_crm_upsert(args: CrmUpsertRecordArgs, ctx: ConnectorContext) -> dict[str, Any]:
    return await execute_crm_upsert(
        crm_app=args.crm_app,
        email=args.email,
        full_name=args.full_name,
        company=args.company,
        stage=args.stage,
        notes=args.notes,
        ctx=ctx,
    )


def register_crm_tools() -> int:
    """Register unified multi-CRM read/write tools covering all 10 Free Category 01 CRMs."""
    tools = [
        ToolDefinition(
            name="crm_search_records",
            description="Read/deduplicate leads and accounts across any Category 01 OSS CRM (Twenty, Espo, Suite, Frappe, Odoo, Dolibarr, Krayin, CiviCRM, Monica, Mautic).",
            args_schema=CrmSearchRecordsArgs,
            is_write_action=False,
            target_system="crm_hub",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_crm_search,
            connector_id="twenty_crm",
            agent_tags=frozenset({"D-15", "D-16", "D-18", "D-23"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="crm_upsert_record",
            description="Create or qualify a lead/contact across any Category 01 OSS CRM behind C-05 HITL + SETNX idempotency.",
            args_schema=CrmUpsertRecordArgs,
            is_write_action=True,
            target_system="crm_hub",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_crm_upsert,
            connector_id="twenty_crm",
            agent_tags=frozenset({"D-15", "D-19", "D-20"}),
            guardrails=frozenset({"G-01", "G-03", "SETNX", "C-05"}),
            requires_context=True,
        ),
    ]
    return register_tools(tools, overwrite=False)
