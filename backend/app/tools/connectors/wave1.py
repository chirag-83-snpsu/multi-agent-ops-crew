import asyncio
import smtplib
from email.message import EmailMessage
from typing import Any, Literal

from pydantic import Field

from app.core.guardrails import check_refund_threshold
from app.orchestrator.state import AgentRole, StrictBaseModel
from app.tools.connectors.base import ConnectorContext, http_json_request
from app.tools.connectors.mcp_client import call_mcp_tool
from app.tools.connectors.sql_sandbox import execute_sandboxed_sql
from app.tools.registry import ToolDefinition, register_tools


# ---------------------------------------------------------------------------
# Wave 1 Pydantic v2 Strict Argument Schemas (extra="forbid")
# ---------------------------------------------------------------------------


class TwentySearchLeadsArgs(StrictBaseModel):
    query: str = Field(min_length=1, max_length=256)
    limit: int = Field(default=10, ge=1, le=50)


class TwentyUpsertLeadArgs(StrictBaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=200)
    company: str = Field(default="", max_length=200)
    stage: Literal["NEW", "QUALIFIED", "PROPOSAL", "NEGOTIATION", "CLOSED_WON"] = "NEW"


class EspoGetAccountArgs(StrictBaseModel):
    account_id: str = Field(min_length=1, max_length=128)


class EspoEnrichLeadArgs(StrictBaseModel):
    lead_id: str = Field(min_length=1, max_length=128)
    territory: str = Field(min_length=1, max_length=128)
    notes: str = Field(default="", max_length=2000)


class TelegramHitlApprovalArgs(StrictBaseModel):
    chat_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=2, max_length=64)
    summary: str = Field(min_length=3, max_length=2000)
    payload_hash: str = Field(min_length=8, max_length=128)


class MattermostPostMessageArgs(StrictBaseModel):
    channel_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    root_id: str | None = Field(default=None, max_length=128)


class PostalSendReplyArgs(StrictBaseModel):
    recipient: str = Field(min_length=3, max_length=255)
    subject: str = Field(min_length=1, max_length=256)
    body_text: str = Field(min_length=1, max_length=8000)
    opt_in: bool = True


class ChatwootGetConversationArgs(StrictBaseModel):
    account_id: int = Field(default=1, ge=1)
    conversation_id: int = Field(ge=1)


class ChatwootDraftReplyArgs(StrictBaseModel):
    account_id: int = Field(default=1, ge=1)
    conversation_id: int = Field(ge=1)
    ticket_id: str = Field(min_length=1, max_length=64)
    content: str = Field(min_length=1, max_length=4000)
    private_note: bool = True


class ZammadGetTicketArgs(StrictBaseModel):
    ticket_id: int = Field(ge=1)


class ZammadUpdateTicketArgs(StrictBaseModel):
    ticket_id: int = Field(ge=1)
    state: Literal["open", "pending reminder", "closed"] = "open"
    note: str = Field(min_length=1, max_length=4000)


class GitLabPipelineLogsArgs(StrictBaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    job_id: int = Field(ge=1)


class GitLabCreateIssueArgs(StrictBaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=3, max_length=256)
    description: str = Field(min_length=3, max_length=4000)
    labels: list[str] = Field(default_factory=list)


class GiteaGetPrDiffArgs(StrictBaseModel):
    owner: str = Field(min_length=1, max_length=128)
    repo: str = Field(min_length=1, max_length=128)
    pr_index: int = Field(ge=1)


class GiteaCreateRollbackPrArgs(StrictBaseModel):
    owner: str = Field(min_length=1, max_length=128)
    repo: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=3, max_length=256)
    head_branch: str = Field(min_length=1, max_length=128)
    base_branch: str = Field(default="main", min_length=1, max_length=128)


class PrometheusQueryRangeArgs(StrictBaseModel):
    promql: str = Field(min_length=1, max_length=1000)
    lookback_minutes: int = Field(default=30, ge=1, le=1440)


class LokiQueryLogsArgs(StrictBaseModel):
    logql: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=50, ge=1, le=500)


class UptimeKumaStatusArgs(StrictBaseModel):
    monitor_slug: str = Field(default="default", min_length=1, max_length=128)


class GlitchTipListIssuesArgs(StrictBaseModel):
    organization_slug: str = Field(min_length=1, max_length=128)
    project_slug: str = Field(min_length=1, max_length=128)
    query: str = Field(default="is:unresolved", max_length=256)


class PlaneCreateIssueArgs(StrictBaseModel):
    workspace_slug: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=3, max_length=256)
    description_html: str = Field(min_length=3, max_length=4000)
    priority: Literal["urgent", "high", "medium", "low", "none"] = "high"


class BookStackSearchArgs(StrictBaseModel):
    query: str = Field(min_length=1, max_length=256)
    count: int = Field(default=10, ge=1, le=50)


class InvoiceNinjaCreateArgs(StrictBaseModel):
    client_id: str = Field(min_length=1, max_length=128)
    line_items: list[dict[str, Any]] = Field(min_length=1, max_length=25)
    notes: str = Field(default="", max_length=2000)


class WooIssueRefundArgs(StrictBaseModel):
    order_id: int = Field(ge=1)
    amount_usd: float = Field(gt=0.0, le=50000.0)
    reason: str = Field(min_length=3, max_length=500)


class SqlReadonlyQueryArgs(StrictBaseModel):
    query: str = Field(min_length=6, max_length=4000)
    limit: int = Field(default=50, ge=1, le=200)


class MetabaseRunCardArgs(StrictBaseModel):
    card_id: int = Field(ge=1)


class CalcomListBookingsArgs(StrictBaseModel):
    status: Literal["upcoming", "past", "cancelled"] = "upcoming"
    limit: int = Field(default=10, ge=1, le=50)


class DocuSealCreateSubmissionArgs(StrictBaseModel):
    template_id: int = Field(ge=1)
    recipient_email: str = Field(min_length=3, max_length=255)
    recipient_name: str = Field(min_length=1, max_length=200)
    send_email: bool = False


# ---------------------------------------------------------------------------
# Wave 1 Native Typed Handlers (Live HTTP/SQL when configured, Sandbox otherwise)
# ---------------------------------------------------------------------------


async def _handle_twenty_search(args: TwentySearchLeadsArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {
            "mode": "sandbox",
            "connector": "twenty_crm",
            "query": args.query,
            "leads": [
                {"id": "lead-201", "name": "Acme Ops", "email": "ops@acme.example", "stage": "QUALIFIED"}
            ],
        }
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/graphql",
        auth_scheme="bearer",
        json_body={
            "query": "query SearchPeople($limit: Int) { people(first: $limit) { edges { node { id name { firstName lastName } } } } }",
            "variables": {"limit": args.limit},
        },
    )


async def _handle_twenty_upsert(args: TwentyUpsertLeadArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "upserted": True, "email": args.email, "stage": args.stage}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/rest/people",
        auth_scheme="bearer",
        json_body=args.model_dump(),
    )


async def _handle_espocrm_get(args: EspoGetAccountArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "account_id": args.account_id, "name": "Northstar Corp", "tier": "enterprise"}
    return await http_json_request(
        ctx=ctx, method="GET", path=f"/api/v1/Account/{args.account_id}", auth_scheme="api_key_header"
    )


async def _handle_espocrm_enrich(args: EspoEnrichLeadArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "enriched": True, "lead_id": args.lead_id, "territory": args.territory}
    return await http_json_request(
        ctx=ctx,
        method="PUT",
        path=f"/api/v1/Lead/{args.lead_id}",
        auth_scheme="api_key_header",
        json_body={"territory": args.territory, "description": args.notes},
    )


async def _handle_telegram_hitl(args: TelegramHitlApprovalArgs, ctx: ConnectorContext) -> dict[str, Any]:
    bot_token = str(ctx.credentials.get("bot_token") or "")
    if not bot_token:
        return {"mode": "sandbox", "sent": True, "chat_id": args.chat_id, "run_id": args.run_id}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"https://api.telegram.org/bot{bot_token}/sendMessage",
        auth_scheme="none",
        json_body={
            "chat_id": args.chat_id,
            "text": f"[OPS//CREW HITL] Run {args.run_id}\n{args.summary}\nHash: {args.payload_hash[:12]}",
        },
    )


async def _handle_mattermost_post(args: MattermostPostMessageArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "posted": True, "channel_id": args.channel_id}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/api/v4/posts",
        auth_scheme="bearer",
        json_body={"channel_id": args.channel_id, "message": args.message, "root_id": args.root_id or ""},
    )


def _send_smtp_sync(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    sender: str,
    recipient: str,
    subject: str,
    body_text: str,
    use_ssl: bool,
) -> None:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body_text)
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=10) as smtp:
            if username:
                smtp.login(username, password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.ehlo()
            if port in (587, 2525):
                try:
                    smtp.starttls()
                except smtplib.SMTPNotSupportedError:
                    pass
            if username:
                smtp.login(username, password)
            smtp.send_message(msg)


async def _handle_postal_send(args: PostalSendReplyArgs, ctx: ConnectorContext) -> dict[str, Any]:
    smtp_host = str(ctx.credentials.get("smtp_host") or ctx.extra_settings.get("smtp_host") or "")
    if smtp_host:
        smtp_port = int(ctx.credentials.get("smtp_port") or ctx.extra_settings.get("smtp_port") or 587)
        username = str(ctx.credentials.get("username") or "")
        password = str(ctx.credentials.get("password") or "")
        sender = str(ctx.credentials.get("from_email") or username or "opscrew@localhost")
        use_ssl = bool(ctx.extra_settings.get("smtp_ssl", smtp_port == 465))
        await asyncio.to_thread(
            _send_smtp_sync,
            host=smtp_host,
            port=smtp_port,
            username=username,
            password=password,
            sender=sender,
            recipient=args.recipient,
            subject=args.subject,
            body_text=args.body_text,
            use_ssl=use_ssl,
        )
        return {"mode": "live_smtp", "queued": True, "recipient": args.recipient, "subject": args.subject}
    if not ctx.base_url:
        return {"mode": "sandbox", "queued": True, "recipient": args.recipient, "subject": args.subject}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/api/v1/send/message",
        auth_scheme="api_key_header",
        json_body={"to": [args.recipient], "subject": args.subject, "plain_body": args.body_text},
    )


async def _handle_chatwoot_get(args: ChatwootGetConversationArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if ctx.extra_settings.get("mcp_url") or ctx.extra_settings.get("mcp_command"):
        return await call_mcp_tool(ctx, "chatwoot_get_conversation", args.model_dump())
    if not ctx.base_url:
        return {
            "mode": "sandbox",
            "conversation_id": args.conversation_id,
            "status": "open",
            "messages": [{"sender": "customer", "content": "Order #8421 arrived damaged"}],
        }
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path=f"/api/v1/accounts/{args.account_id}/conversations/{args.conversation_id}",
        auth_scheme="api_key_header",
    )


async def _handle_chatwoot_draft(args: ChatwootDraftReplyArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "created": True, "conversation_id": args.conversation_id, "private": args.private_note}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"/api/v1/accounts/{args.account_id}/conversations/{args.conversation_id}/messages",
        auth_scheme="api_key_header",
        json_body={"content": args.content, "private": args.private_note},
    )


async def _handle_zammad_get(args: ZammadGetTicketArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "ticket_id": args.ticket_id, "state": "open", "priority": "2 normal"}
    return await http_json_request(
        ctx=ctx, method="GET", path=f"/api/v1/tickets/{args.ticket_id}", auth_scheme="bearer"
    )


async def _handle_zammad_update(args: ZammadUpdateTicketArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "updated": True, "ticket_id": args.ticket_id, "state": args.state}
    return await http_json_request(
        ctx=ctx,
        method="PUT",
        path=f"/api/v1/tickets/{args.ticket_id}",
        auth_scheme="bearer",
        json_body={"state": args.state, "article": {"body": args.note, "internal": True}},
    )


async def _handle_gitlab_logs(args: GitLabPipelineLogsArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "project_id": args.project_id, "job_id": args.job_id, "tail": "ERROR: exit code 1"}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path=f"/api/v4/projects/{args.project_id}/jobs/{args.job_id}/trace",
        auth_scheme="bearer",
    )


async def _handle_gitlab_issue(args: GitLabCreateIssueArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "created": True, "project_id": args.project_id, "title": args.title}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"/api/v4/projects/{args.project_id}/issues",
        auth_scheme="bearer",
        json_body={"title": args.title, "description": args.description, "labels": ",".join(args.labels)},
    )


async def _handle_gitea_diff(args: GiteaGetPrDiffArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "repo": f"{args.owner}/{args.repo}", "pr_index": args.pr_index, "files_changed": 3}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path=f"/api/v1/repos/{args.owner}/{args.repo}/pulls/{args.pr_index}/files",
        auth_scheme="bearer",
    )


async def _handle_gitea_rollback_pr(args: GiteaCreateRollbackPrArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "created": True, "title": args.title, "head": args.head_branch}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"/api/v1/repos/{args.owner}/{args.repo}/pulls",
        auth_scheme="bearer",
        json_body={"title": args.title, "head": args.head_branch, "base": args.base_branch},
    )


async def _handle_prometheus_query(args: PrometheusQueryRangeArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if ctx.extra_settings.get("mcp_url") or ctx.extra_settings.get("mcp_command"):
        return await call_mcp_tool(ctx, "prometheus_query_range", args.model_dump())
    if not ctx.base_url:
        return {"mode": "sandbox", "promql": args.promql, "status": "success", "samples": [[1734500000, "0.94"]]}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path="/api/v1/query",
        auth_scheme="bearer",
        query_params={"query": args.promql},
    )


async def _handle_loki_query(args: LokiQueryLogsArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if ctx.extra_settings.get("mcp_url") or ctx.extra_settings.get("mcp_command"):
        return await call_mcp_tool(ctx, "loki_query_logs", args.model_dump())
    if not ctx.base_url:
        return {"mode": "sandbox", "logql": args.logql, "matched_lines": 12, "sample": "502 bad gateway upstream"}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path="/loki/api/v1/query_range",
        auth_scheme="bearer",
        query_params={"query": args.logql, "limit": args.limit},
    )


async def _handle_uptime_kuma(args: UptimeKumaStatusArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "slug": args.monitor_slug, "uptime_24h": 99.95, "status": "up"}
    return await http_json_request(
        ctx=ctx, method="GET", path=f"/api/status-page/{args.monitor_slug}", auth_scheme="none"
    )


async def _handle_glitchtip_issues(args: GlitchTipListIssuesArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "project": args.project_slug, "issues": [{"id": "gt-91", "title": "ZeroDivisionError"}]}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path=f"/api/0/projects/{args.organization_slug}/{args.project_slug}/issues/",
        auth_scheme="bearer",
        query_params={"query": args.query},
    )


async def _handle_plane_issue(args: PlaneCreateIssueArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "created": True, "workspace": args.workspace_slug, "name": args.name}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"/api/v1/workspaces/{args.workspace_slug}/projects/{args.project_id}/issues/",
        auth_scheme="api_key_header",
        json_body={
            "name": args.name,
            "description_html": args.description_html,
            "priority": args.priority,
        },
    )


async def _handle_bookstack_search(args: BookStackSearchArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "query": args.query, "pages": [{"id": 14, "name": "DB Pool Runbook"}]}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path="/api/search",
        auth_scheme="bearer",
        query_params={"query": args.query, "count": args.count},
    )


async def _handle_invoiceninja_create(args: InvoiceNinjaCreateArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "created": True, "client_id": args.client_id, "invoice_number": "INV-2026-009"}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/api/v1/invoices",
        auth_scheme="api_key_header",
        json_body={"client_id": args.client_id, "line_items": args.line_items, "public_notes": args.notes},
    )


async def _handle_woo_refund(args: WooIssueRefundArgs, ctx: ConnectorContext) -> dict[str, Any]:
    gate = check_refund_threshold(args.amount_usd)
    if not ctx.base_url:
        return {"mode": "sandbox", "refunded": True, "order_id": args.order_id, "threshold_gate": gate}
    res = await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"/wp-json/wc/v3/orders/{args.order_id}/refunds",
        auth_scheme="basic",
        json_body={"amount": f"{args.amount_usd:.2f}", "reason": args.reason},
    )
    return {"mode": "live", "threshold_gate": gate, "data": res}


async def _handle_pg_readonly(args: SqlReadonlyQueryArgs, ctx: ConnectorContext) -> dict[str, Any]:
    return await execute_sandboxed_sql(
        engine_name="postgresql_pgvector", query=args.query, max_rows=args.limit, ctx=ctx
    )


async def _handle_duckdb_readonly(args: SqlReadonlyQueryArgs, ctx: ConnectorContext) -> dict[str, Any]:
    return await execute_sandboxed_sql(
        engine_name="duckdb", query=args.query, max_rows=args.limit, ctx=ctx
    )


async def _handle_metabase_card(args: MetabaseRunCardArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "card_id": args.card_id, "rows": [{"mrr_usd": 48200, "churn_pct": 1.4}]}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path=f"/api/card/{args.card_id}/query/json",
        auth_scheme="api_key_header",
    )


async def _handle_calcom_bookings(args: CalcomListBookingsArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "status": args.status, "bookings": [{"id": "cal-55", "title": "Discovery Call"}]}
    return await http_json_request(
        ctx=ctx,
        method="GET",
        path="/v2/bookings",
        auth_scheme="bearer",
        query_params={"status": args.status, "take": args.limit},
    )


async def _handle_docuseal_submission(args: DocuSealCreateSubmissionArgs, ctx: ConnectorContext) -> dict[str, Any]:
    if not ctx.base_url:
        return {"mode": "sandbox", "created": True, "template_id": args.template_id, "status": "awaiting_signature"}
    return await http_json_request(
        ctx=ctx,
        method="POST",
        path="/api/submissions",
        auth_scheme="api_key_header",
        json_body={
            "template_id": args.template_id,
            "send_email": args.send_email,
            "submitters": [{"email": args.recipient_email, "name": args.recipient_name}],
        },
    )


def register_wave1_tools() -> int:
    """Register all Wave 1 native typed connector tools into TOOL_REGISTRY."""
    tools = [
        ToolDefinition(
            name="twenty_search_leads",
            description="Search CRM leads and accounts in self-hosted Twenty CRM.",
            args_schema=TwentySearchLeadsArgs,
            is_write_action=False,
            target_system="twenty_crm",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_twenty_search,
            connector_id="twenty_crm",
            agent_tags=frozenset({"D-15", "D-16", "D-18", "D-19", "D-20", "D-23"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="twenty_upsert_lead",
            description="Create or update a qualified lead in Twenty CRM (HITL + SETNX).",
            args_schema=TwentyUpsertLeadArgs,
            is_write_action=True,
            target_system="twenty_crm",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_twenty_upsert,
            connector_id="twenty_crm",
            agent_tags=frozenset({"D-15", "D-16"}),
            guardrails=frozenset({"G-01", "G-03", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="espocrm_get_account",
            description="Fetch account context and deal history from EspoCRM.",
            args_schema=EspoGetAccountArgs,
            is_write_action=False,
            target_system="espocrm",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_espocrm_get,
            connector_id="espocrm",
            agent_tags=frozenset({"D-15", "D-16", "D-19"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="espocrm_enrich_lead",
            description="Enrich lead territory and notes in EspoCRM.",
            args_schema=EspoEnrichLeadArgs,
            is_write_action=True,
            target_system="espocrm",
            allowed_roles=frozenset({AgentRole.EXECUTOR}),
            handler=_handle_espocrm_enrich,
            connector_id="espocrm",
            agent_tags=frozenset({"D-15", "D-16"}),
            guardrails=frozenset({"G-01", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="telegram_send_hitl_approval",
            description="Dispatch a zero-cost Telegram HITL approval notification.",
            args_schema=TelegramHitlApprovalArgs,
            is_write_action=True,
            target_system="telegram_bot",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_telegram_hitl,
            connector_id="telegram_bot",
            agent_tags=frozenset({"C-05", "C-06", "D-11"}),
            guardrails=frozenset({"G-01", "G-07", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="mattermost_post_message",
            description="Post an incident update or HITL prompt to self-hosted Mattermost.",
            args_schema=MattermostPostMessageArgs,
            is_write_action=True,
            target_system="mattermost",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_mattermost_post,
            connector_id="mattermost",
            agent_tags=frozenset({"C-05", "C-06", "D-01"}),
            guardrails=frozenset({"G-01", "G-07", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="postal_send_reply",
            description="Send verified email reply via self-hosted Postal/SMTP (G-07 & G-08 gated).",
            args_schema=PostalSendReplyArgs,
            is_write_action=True,
            target_system="postal_smtp",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_postal_send,
            connector_id="postal_smtp",
            agent_tags=frozenset({"C-01", "D-17", "D-24"}),
            guardrails=frozenset({"G-01", "G-07", "G-08", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="chatwoot_get_conversation",
            description="Read customer support conversation context from Chatwoot.",
            args_schema=ChatwootGetConversationArgs,
            is_write_action=False,
            target_system="chatwoot",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_chatwoot_get,
            connector_id="chatwoot",
            agent_tags=frozenset({"D-05", "D-06", "D-07", "D-08", "D-22"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="chatwoot_create_draft_reply",
            description="Post a cited draft reply or private note in Chatwoot.",
            args_schema=ChatwootDraftReplyArgs,
            is_write_action=True,
            target_system="chatwoot",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_chatwoot_draft,
            connector_id="chatwoot",
            agent_tags=frozenset({"D-05", "D-06"}),
            guardrails=frozenset({"G-01", "G-07", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="zammad_get_ticket",
            description="Read helpdesk ticket metadata and SLA state from Zammad.",
            args_schema=ZammadGetTicketArgs,
            is_write_action=False,
            target_system="zammad",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_zammad_get,
            connector_id="zammad",
            agent_tags=frozenset({"D-05", "D-06", "D-07", "D-08"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="zammad_update_ticket",
            description="Update Zammad ticket status and internal triage note.",
            args_schema=ZammadUpdateTicketArgs,
            is_write_action=True,
            target_system="zammad",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_zammad_update,
            connector_id="zammad",
            agent_tags=frozenset({"D-05", "D-08"}),
            guardrails=frozenset({"G-01", "G-07", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="gitlab_get_pipeline_logs",
            description="Read failed CI pipeline job trace from GitLab CE.",
            args_schema=GitLabPipelineLogsArgs,
            is_write_action=False,
            target_system="gitlab_ce",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_gitlab_logs,
            connector_id="gitlab_ce",
            agent_tags=frozenset({"D-02", "D-03"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="gitlab_create_issue",
            description="Create a correlated bug/incident issue in GitLab CE.",
            args_schema=GitLabCreateIssueArgs,
            is_write_action=True,
            target_system="gitlab_ce",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_gitlab_issue,
            connector_id="gitlab_ce",
            agent_tags=frozenset({"D-02", "D-08"}),
            guardrails=frozenset({"G-01", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="gitea_get_pr_diff",
            description="Inspect pull request diff files in self-hosted Gitea.",
            args_schema=GiteaGetPrDiffArgs,
            is_write_action=False,
            target_system="gitea",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_gitea_diff,
            connector_id="gitea",
            agent_tags=frozenset({"D-02", "D-03"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="gitea_create_rollback_pr",
            description="Open a HITL-gated rollback PR in Gitea.",
            args_schema=GiteaCreateRollbackPrArgs,
            is_write_action=True,
            target_system="gitea",
            allowed_roles=frozenset({AgentRole.EXECUTOR}),
            handler=_handle_gitea_rollback_pr,
            connector_id="gitea",
            agent_tags=frozenset({"D-02", "D-03"}),
            guardrails=frozenset({"G-01", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="prometheus_query_range",
            description="Execute read-only PromQL metric diagnostic queries on Prometheus.",
            args_schema=PrometheusQueryRangeArgs,
            is_write_action=False,
            target_system="prometheus",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_prometheus_query,
            connector_id="prometheus",
            agent_tags=frozenset({"C-01", "D-01", "D-04"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="loki_query_logs",
            description="Query error log streams via LogQL in Grafana Loki.",
            args_schema=LokiQueryLogsArgs,
            is_write_action=False,
            target_system="grafana_loki",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_loki_query,
            connector_id="grafana_loki",
            agent_tags=frozenset({"D-01", "D-02"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="uptime_kuma_get_monitors",
            description="Fetch monitor status and uptime metrics from Uptime Kuma.",
            args_schema=UptimeKumaStatusArgs,
            is_write_action=False,
            target_system="uptime_kuma",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_uptime_kuma,
            connector_id="uptime_kuma",
            agent_tags=frozenset({"C-01", "D-01", "C-06"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="glitchtip_list_issues",
            description="List unresolved exception groups from GlitchTip (OSS Sentry).",
            args_schema=GlitchTipListIssuesArgs,
            is_write_action=False,
            target_system="glitchtip",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_glitchtip_issues,
            connector_id="glitchtip",
            agent_tags=frozenset({"C-01", "D-01", "D-02"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="plane_create_issue",
            description="Create an idempotent engineering issue in self-hosted Plane.",
            args_schema=PlaneCreateIssueArgs,
            is_write_action=True,
            target_system="plane",
            allowed_roles=frozenset({AgentRole.EXECUTOR, AgentRole.NOTIFIER}),
            handler=_handle_plane_issue,
            connector_id="plane",
            agent_tags=frozenset({"D-08", "D-21", "C-06"}),
            guardrails=frozenset({"G-01", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="bookstack_search_runbooks",
            description="Search IT runbooks and SOP pages in BookStack.",
            args_schema=BookStackSearchArgs,
            is_write_action=False,
            target_system="bookstack",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_bookstack_search,
            connector_id="bookstack",
            agent_tags=frozenset({"G-03", "D-01", "D-06"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="invoiceninja_create_invoice",
            description="Create an idempotent invoice in self-hosted Invoice Ninja behind C-05 HITL.",
            args_schema=InvoiceNinjaCreateArgs,
            is_write_action=True,
            target_system="invoice_ninja",
            allowed_roles=frozenset({AgentRole.EXECUTOR}),
            handler=_handle_invoiceninja_create,
            connector_id="invoice_ninja",
            agent_tags=frozenset({"D-12", "D-20", "D-24"}),
            guardrails=frozenset({"G-01", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="woo_issue_refund",
            description="Issue a WooCommerce refund with threshold gate & C-05 HITL lock.",
            args_schema=WooIssueRefundArgs,
            is_write_action=True,
            target_system="woocommerce",
            allowed_roles=frozenset({AgentRole.EXECUTOR}),
            handler=_handle_woo_refund,
            connector_id="woocommerce",
            agent_tags=frozenset({"D-05", "D-07", "D-15"}),
            guardrails=frozenset({"G-01", "G-08", "SETNX", "C-05"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="pg_readonly_query",
            description="Run a strictly sandboxed read-only SQL query against PostgreSQL 16 + pgvector.",
            args_schema=SqlReadonlyQueryArgs,
            is_write_action=False,
            target_system="postgresql_pgvector",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_pg_readonly,
            connector_id="postgresql_pgvector",
            agent_tags=frozenset({"D-09", "D-10", "G-03"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="duckdb_query_file",
            description="Run a read-only analytical SQL query via embedded DuckDB.",
            args_schema=SqlReadonlyQueryArgs,
            is_write_action=False,
            target_system="duckdb",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_duckdb_readonly,
            connector_id="duckdb",
            agent_tags=frozenset({"D-10", "D-11", "D-12"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="metabase_run_card",
            description="Execute a saved BI question/card in self-hosted Metabase OSS.",
            args_schema=MetabaseRunCardArgs,
            is_write_action=False,
            target_system="metabase",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_metabase_card,
            connector_id="metabase",
            agent_tags=frozenset({"D-10", "D-11"}),
            guardrails=frozenset({"G-01"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="calcom_list_bookings",
            description="Fetch upcoming or past bookings from self-hosted Cal.com.",
            args_schema=CalcomListBookingsArgs,
            is_write_action=False,
            target_system="calcom",
            allowed_roles=frozenset({AgentRole.PLANNER, AgentRole.EXECUTOR, AgentRole.VERIFIER}),
            handler=_handle_calcom_bookings,
            connector_id="calcom",
            agent_tags=frozenset({"D-18", "D-16"}),
            guardrails=frozenset({"G-01", "G-03"}),
            requires_context=True,
        ),
        ToolDefinition(
            name="docuseal_create_submission",
            description="Create a DocuSeal contract signature submission behind C-05 HITL lock.",
            args_schema=DocuSealCreateSubmissionArgs,
            is_write_action=True,
            target_system="docuseal",
            allowed_roles=frozenset({AgentRole.EXECUTOR}),
            handler=_handle_docuseal_submission,
            connector_id="docuseal",
            agent_tags=frozenset({"D-13", "D-20", "D-21"}),
            guardrails=frozenset({"G-01", "G-03", "SETNX", "C-05"}),
            requires_context=True,
        ),
    ]
    return register_tools(tools, overwrite=False)
