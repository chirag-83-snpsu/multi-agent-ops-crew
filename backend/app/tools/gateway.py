from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from app.core.audit import record_audit_event
from app.core.guardrails import (
    GuardrailViolationError,
    check_and_increment_fatigue_cap,
    check_consent_opt_in,
    is_entity_frozen,
    mask_pii_output,
    scan_prompt_injection,
)
from app.core.redis_client import acquire_idempotency_lock, is_kill_switch_enabled
from app.core.vault import decrypt_credentials, scrub_known_secrets
from app.models.db_models import TenantConnectorConfig
from app.orchestrator.state import AgentRole, compute_payload_hash
from app.tools.connectors.base import ConnectorContext
from app.tools.errors import ToolPolicyError, TransientToolError
from app.tools.registry import TOOL_REGISTRY, ToolDefinition
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url


class ToolGateway:
    """
    Centralized Zero-Trust Tool Gateway.
    Enforces:
      1. Emergency Kill Switch check
      2. Role-based tool allow-list (+ optional per-workflow allow-list)
      3. Strict Pydantic v2 argument validation & SSRF blocklist
      4. Dry-Run simulation switch for write actions
      5. HITL approval & SHA-256 TOCTOU payload_hash verification for live writes
      6. Redis SETNX idempotency locks (24h TTL)
      7. Bounded Tenacity exponential-backoff retries (max 3 attempts) on transient failures
    """

    @staticmethod
    async def _audit_block(
        db: AsyncSession | None,
        *,
        run_id: str,
        actor: str,
        tool_name: str,
        reason: str,
    ) -> None:
        if db is None:
            return
        try:
            parsed_run_id = UUID(run_id)
        except Exception:
            parsed_run_id = None
        await record_audit_event(
            db,
            run_id=parsed_run_id,
            actor=actor,
            event_type="tool.blocked_by_policy",
            payload={"tool_name": tool_name, "reason": reason},
        )

    @classmethod
    async def _resolve_connector_context(
        cls,
        db: AsyncSession | None,
        tool: ToolDefinition,
        dry_run: bool,
        explicit_context: ConnectorContext | None,
        connector_id_override: str | None = None,
    ) -> ConnectorContext:
        target_cid = connector_id_override or tool.connector_id or tool.target_system
        if explicit_context is not None:
            return explicit_context
        if db is None or not target_cid:
            return ConnectorContext(connector_id=target_cid, dry_run=dry_run)

        row = (
            await db.execute(
                select(TenantConnectorConfig)
                .where(
                    TenantConnectorConfig.connector_id == target_cid,
                    TenantConnectorConfig.is_enabled.is_(True),
                )
                .order_by(TenantConnectorConfig.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            return ConnectorContext(connector_id=target_cid, dry_run=dry_run)

        if row.base_url:
            validate_outbound_url(
                row.base_url, allow_trusted_internal=row.allow_internal_service
            )
        creds = decrypt_credentials(row.encrypted_credentials) if row.encrypted_credentials else {}
        return ConnectorContext(
            connector_id=row.connector_id,
            instance_slug=row.instance_slug,
            base_url=row.base_url,
            credentials=creds,
            dry_run=dry_run or row.dry_run_default,
            allow_internal_service=row.allow_internal_service,
            extra_settings=row.extra_settings or {},
        )

    @classmethod
    async def execute(
        cls,
        *,
        run_id: str,
        step_id: str,
        agent_role: AgentRole,
        tool_name: str,
        tool_args: dict[str, Any],
        dry_run: bool = False,
        workflow_allowed_tools: dict[str, list[str]] | None = None,
        approval_granted: bool = False,
        approved_payload_hash: str | None = None,
        proposed_write_bundle: Any = None,
        db: AsyncSession | None = None,
        actor: str = "system:orchestrator",
        connector_context: ConnectorContext | None = None,
    ) -> dict[str, Any]:
        tool: ToolDefinition | None = TOOL_REGISTRY.get(tool_name)
        if tool is None:
            reason = f"Unknown tool '{tool_name}'"
            await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
            raise ToolPolicyError(reason)

        # 1. Role allow-list check
        if agent_role not in tool.allowed_roles:
            reason = f"Role '{agent_role.value}' is not permitted to invoke '{tool_name}'"
            await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
            raise ToolPolicyError(reason)

        if workflow_allowed_tools is not None:
            role_tools = workflow_allowed_tools.get(agent_role.value, [])
            if tool_name not in role_tools:
                reason = f"Tool '{tool_name}' is disabled for role '{agent_role.value}' in workflow policy"
                await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
                raise ToolPolicyError(reason)

        # 2. Strict Pydantic schema + SSRF validation
        try:
            validated_args = tool.args_schema.model_validate(tool_args)
            if "G-01" in tool.guardrails or tool.connector_id is not None:
                scan_prompt_injection(validated_args.model_dump())
        except (ValidationError, SSRFBlockedError, GuardrailViolationError) as exc:
            reason = f"Argument/SSRF validation failed for '{tool_name}': {exc}"
            await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
            raise ToolPolicyError(reason) from exc

        # 3. Emergency Kill Switch check for write actions
        if tool.is_write_action and await is_kill_switch_enabled():
            reason = f"Emergency Kill Switch active; write tool '{tool_name}' halted"
            await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
            raise ToolPolicyError(reason)

        # 3b. G-07 / G-08 automated guardrail checks on live or simulated outbound actions
        args_dump = validated_args.model_dump()
        entity_key = str(args_dump.get("ticket_id") or args_dump.get("customer_id") or args_dump.get("recipient") or "")
        recipient = str(args_dump.get("recipient") or args_dump.get("email") or args_dump.get("to") or "")
        try:
            if "G-07" in tool.guardrails and entity_key and await is_entity_frozen(entity_key):
                raise GuardrailViolationError("G-07", f"Automated actions are frozen for '{entity_key}'")
            if "G-08" in tool.guardrails and tool.is_write_action and recipient:
                await check_consent_opt_in(
                    recipient=recipient,
                    explicit_opt_in=args_dump.get("opt_in"),
                )
        except GuardrailViolationError as exc:
            reason = f"Guardrail violation for '{tool_name}': {exc}"
            await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
            raise ToolPolicyError(reason) from exc

        # 4. Dry-Run simulation switch for write actions
        if tool.is_write_action and dry_run:
            return {
                "simulated": True,
                "tool_name": tool_name,
                "target_system": tool.target_system,
                "would_execute": args_dump,
            }

        # 5. HITL & TOCTOU verification for live write actions
        if tool.is_write_action:
            if not approval_granted:
                reason = f"Write tool '{tool_name}' requires HITL approval before execution"
                await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
                raise ToolPolicyError(reason)

            if approved_payload_hash is not None:
                subject = proposed_write_bundle if proposed_write_bundle is not None else {
                    "tool_name": tool_name,
                    "tool_args": args_dump,
                }
                actual_hash = compute_payload_hash(subject)
                if actual_hash != approved_payload_hash:
                    reason = (
                        f"TOCTOU payload_hash mismatch for '{tool_name}': "
                        f"expected {approved_payload_hash}, got {actual_hash}"
                    )
                    await cls._audit_block(
                        db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason
                    )
                    raise ToolPolicyError(reason)

            # G-07 fatigue cap enforcement before live outbound dispatch
            if "G-07" in tool.guardrails and (recipient or entity_key):
                try:
                    await check_and_increment_fatigue_cap(
                        channel=tool.target_system,
                        recipient=recipient or entity_key,
                    )
                except GuardrailViolationError as exc:
                    reason = f"Guardrail violation for '{tool_name}': {exc}"
                    await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
                    raise ToolPolicyError(reason) from exc

            # 6. Redis SETNX idempotency lock (24h TTL)
            idem_key = f"{run_id}:{step_id}:{tool_name}"
            acquired = await acquire_idempotency_lock(idem_key, ttl_seconds=86400)
            if not acquired:
                return {
                    "deduplicated": True,
                    "idempotency_key": idem_key,
                    "tool_name": tool_name,
                    "status": "already_executed",
                }

        ctx: ConnectorContext | None = None
        if tool.requires_context:
            try:
                cid_override = str(args_dump.get("crm_app")) if args_dump.get("crm_app") else None
                ctx = await cls._resolve_connector_context(
                    db, tool, dry_run, connector_context, connector_id_override=cid_override
                )
            except SSRFBlockedError as exc:
                reason = f"Connector SSRF policy blocked '{tool_name}': {exc}"
                await cls._audit_block(db, run_id=run_id, actor=actor, tool_name=tool_name, reason=reason)
                raise ToolPolicyError(reason) from exc

        # 7. Bounded Tenacity retries on transient errors only
        @retry(
            retry=retry_if_exception_type(TransientToolError),
            stop=stop_after_attempt(3),
            wait=wait_exponential_jitter(multiplier=0.1, max=1.0),
            reraise=True,
        )
        async def _invoke() -> dict[str, Any]:
            if tool.requires_context:
                return await tool.handler(validated_args, ctx)
            return await tool.handler(validated_args)

        result = await _invoke()
        if ctx is not None:
            result = scrub_known_secrets(result, ctx.secret_values())
        if "G-03" in tool.guardrails:
            result = mask_pii_output(result)
        return result
