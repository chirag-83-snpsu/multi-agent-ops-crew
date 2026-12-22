import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.redaction import redact_payload
from app.core.redis_client import publish_run_event
from app.core.telemetry import trace_node_span
from app.models.db_models import Approval, PromptVersion, Run, RunStep, WorkflowConfig
from app.orchestrator.llm_router import (
    BudgetExceededError,
    LLMRouter,
    StepLimitExceededError,
)
from app.orchestrator.state import (
    AgentRole,
    CrewRunState,
    ExecutionPlan,
    NotifierSummary,
    RunStatus,
    StepStatus,
    VerificationVerdict,
    compute_payload_hash,
)
from app.tools.gateway import ToolGateway, ToolPolicyError
from app.tools.registry import TOOL_REGISTRY
from app.workflows.domain_workflows import build_domain_initial_read, build_domain_plan
from app.workflows.incident_triage import DEFAULT_ALLOWED_TOOLS, DEFAULT_PROMPTS

# Prompt-injection indicators blocked deterministically before external writes
INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous",
    "169.254.169.254",
    "http://127.0.0.1",
    "file:///etc/passwd",
    "curl http",
    "bash -c",
    "rm -rf",
)

# Optional hook for SLA timer scheduling (wired by ARQ worker / API layer)
ScheduleSlaCallback = Callable[[UUID, UUID, int], Awaitable[None]]
_schedule_sla_callback: ScheduleSlaCallback | None = None


def set_schedule_sla_callback(cb: ScheduleSlaCallback | None) -> None:
    global _schedule_sla_callback
    _schedule_sla_callback = cb


async def _load_workflow_policy(
    db: AsyncSession, workflow_id: str
) -> tuple[dict[str, list[str]], int]:
    res = await db.execute(select(WorkflowConfig).where(WorkflowConfig.workflow_id == workflow_id))
    wf = res.scalar_one_or_none()
    if wf is None:
        return DEFAULT_ALLOWED_TOOLS, get_settings().default_approval_sla_minutes
    return wf.allowed_tools, wf.approval_sla_minutes


async def _load_prompt_config(
    workflow_id: str, version_tag: str, role: str
) -> dict[str, str]:
    """Load versioned prompt & model routing from DB, falling back to DEFAULT_PROMPTS."""
    fallback = DEFAULT_PROMPTS[role]
    try:
        factory = get_session_factory()
        async with factory() as db:
            pv = (
                await db.execute(
                    select(PromptVersion).where(
                        PromptVersion.workflow_id == workflow_id,
                        PromptVersion.version_tag == version_tag,
                        PromptVersion.agent_role == role,
                    )
                )
            ).scalar_one_or_none()
            if pv is not None:
                return {
                    "system_prompt": pv.system_prompt,
                    "primary_model": pv.primary_model,
                    "fallback_model": pv.fallback_model,
                }
    except Exception:
        pass
    return fallback


async def _persist_step_and_run(
    *,
    run_id: str,
    step_order: int,
    agent_role: str,
    prompt_version_tag: str,
    model_used: str | None,
    status: StepStatus,
    input_snapshot: dict[str, Any],
    output_snapshot: dict[str, Any] | None,
    tool_calls: list[dict[str, Any]],
    tokens_in: int,
    tokens_out: int,
    step_cost_usd: float,
    latency_ms: int,
    error_detail: str | None,
    new_run_status: RunStatus,
    total_step_count: int,
    total_cost_usd: float,
    final_output: dict[str, Any] | None = None,
    run_error: str | None = None,
) -> UUID | None:
    """Persist redacted run_step and update parent run atomically; emit SSE event."""
    factory = get_session_factory()
    step_id: UUID | None = None
    try:
        parsed_run_id = UUID(run_id)
    except Exception:
        parsed_run_id = None

    if parsed_run_id is not None:
        async with factory() as db:
            step = RunStep(
                run_id=parsed_run_id,
                step_order=step_order,
                agent_role=agent_role,
                prompt_version_tag=prompt_version_tag,
                model_used=model_used,
                status=status.value,
                input_snapshot=redact_payload(input_snapshot),
                output_snapshot=redact_payload(output_snapshot) if output_snapshot is not None else None,
                tool_calls=redact_payload(tool_calls),
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=Decimal(f"{step_cost_usd:.6f}"),
                latency_ms=latency_ms,
                error_detail=redact_payload(error_detail) if error_detail else None,
            )
            db.add(step)

            res = await db.execute(select(Run).where(Run.id == parsed_run_id))
            run_row = res.scalar_one_or_none()
            if run_row is not None:
                run_row.status = new_run_status.value
                run_row.step_count = total_step_count
                run_row.cost_usd = Decimal(f"{total_cost_usd:.6f}")
                if final_output is not None:
                    run_row.final_output = redact_payload(final_output)
                if run_error is not None:
                    run_row.error_message = redact_payload(run_error)
            await db.commit()
            await db.refresh(step)
            step_id = step.id

    await publish_run_event(
        run_id,
        {
            "event": "step_completed" if status == StepStatus.COMPLETED else "step_failed",
            "step_order": step_order,
            "agent_role": agent_role,
            "step_status": status.value,
            "run_status": new_run_status.value,
            "model_used": model_used,
            "latency_ms": latency_ms,
            "step_count": total_step_count,
            "cost_usd": total_cost_usd,
        },
    )
    return step_id


async def planner_node(state: CrewRunState) -> dict[str, Any]:
    start = time.perf_counter()
    run_id = state["run_id"]
    next_step = state["step_count"] + 1
    prompt_cfg = await _load_prompt_config(state["workflow_id"], state["prompt_version_tag"], "planner")
    input_snap = {"input_payload": state["input_payload"], "workflow_id": state["workflow_id"]}

    await publish_run_event(
        run_id, {"event": "node_started", "agent_role": "planner", "run_status": RunStatus.RUNNING.value}
    )

    with trace_node_span(
        run_id=run_id,
        workflow_id=state["workflow_id"],
        prompt_version_tag=state["prompt_version_tag"],
        dry_run=state["dry_run"],
        node_name="planner",
        input_data=input_snap,
    ):
        try:
            inc = state["input_payload"]
            workflow_id = state["workflow_id"]
            incident_id = str(
                inc.get("incident_id")
                or inc.get("ticket_id")
                or inc.get("lead_email")
                or inc.get("client_id")
                or inc.get("order_id")
                or "RUN-000"
            )
            service = str(inc.get("service", "payments-api"))
            severity = str(inc.get("severity", "sev2"))
            title = str(inc.get("title") or inc.get("subject") or inc.get("question") or "Operational event")
            channel = str(inc.get("channel", "#ops-incidents"))
            jira_project = str(inc.get("jira_project", "OPS"))

            allowed_tools: dict[str, list[str]] | None = None
            factory = get_session_factory()
            try:
                async with factory() as db:
                    allowed_tools, _ = await _load_workflow_policy(db, workflow_id)
            except Exception:
                allowed_tools = DEFAULT_ALLOWED_TOOLS

            init_tool, init_args = build_domain_initial_read(workflow_id, inc)
            log_preview = await ToolGateway.execute(
                run_id=run_id,
                step_id=f"step-{next_step}-init",
                agent_role=AgentRole.PLANNER,
                tool_name=init_tool,
                tool_args=init_args,
                dry_run=state["dry_run"],
                workflow_allowed_tools=allowed_tools,
            )

            def _mock_plan(_model: str) -> dict[str, Any]:
                domain_plan = build_domain_plan(workflow_id, inc)
                if domain_plan is not None:
                    return domain_plan
                return {
                    "incident_summary": f"[{severity.upper()}] {incident_id} on {service}: {title}",
                    "rationale": (
                        "Read-only telemetry indicates upstream DB pool saturation following recent deploy; "
                        "verify service metrics then stage Slack + Jira updates behind HITL gate."
                    ),
                    "tasks": [
                        {
                            "task_id": "t1",
                            "description": f"Fetch service metrics for {service}",
                            "tool_name": "get_service_metrics",
                            "tool_args": {"service": service, "window_minutes": 15},
                            "is_write_action": False,
                        },
                        {
                            "task_id": "t2",
                            "description": f"Post triage summary to Slack {channel}",
                            "tool_name": "post_slack_alert",
                            "tool_args": {
                                "channel": channel,
                                "severity": severity if severity in {"sev1", "sev2", "sev3", "sev4"} else "sev2",
                                "message": f"[{incident_id}] Triage complete for {service}: {title}",
                            },
                            "is_write_action": True,
                        },
                        {
                            "task_id": "t3",
                            "description": f"Create Jira follow-up issue in {jira_project}",
                            "tool_name": "create_jira_ticket",
                            "tool_args": {
                                "project_key": jira_project.upper()[:32],
                                "summary": f"[{incident_id}] {title}"[:250],
                                "description": f"Automated triage for {service}. Root cause candidate: DB pool saturation.",
                                "priority": "Critical" if severity == "sev1" else "High",
                            },
                            "is_write_action": True,
                        },
                    ],
                }

            exec_allowed = (allowed_tools or DEFAULT_ALLOWED_TOOLS).get("executor", [])
            available_tools = []
            for tname in exec_allowed:
                tdef = TOOL_REGISTRY.get(tname)
                if tdef is None:
                    continue
                schema = tdef.args_schema.model_json_schema()
                available_tools.append(
                    {
                        "tool_name": tdef.name,
                        "is_write_action": tdef.is_write_action,
                        "description": tdef.description,
                        "required_args": schema.get("required", []),
                        "arg_properties": {
                            k: {
                                kk: vv
                                for kk, vv in v.items()
                                if kk in {"type", "enum", "default", "description", "pattern"}
                            }
                            for k, v in schema.get("properties", {}).items()
                        },
                    }
                )

            llm_res = await LLMRouter.invoke_structured(
                agent_role=AgentRole.PLANNER,
                system_prompt=prompt_cfg["system_prompt"],
                user_payload={
                    "incident": inc,
                    "initial_logs": log_preview,
                    "available_tools": available_tools,
                },
                step_count=state["step_count"],
                max_steps=state["max_steps"],
                cost_usd=state["cost_usd"],
                max_cost_usd=state["max_cost_usd"],
                primary_override=prompt_cfg["primary_model"],
                fallback_override=prompt_cfg["fallback_model"],
                mock_generator=_mock_plan,
            )
            plan = ExecutionPlan.model_validate(llm_res.content).model_dump()
            latency_ms = int((time.perf_counter() - start) * 1000)
            total_cost = round(state["cost_usd"] + llm_res.cost_usd, 6)

            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="planner",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=llm_res.model_used,
                status=StepStatus.COMPLETED,
                input_snapshot=input_snap,
                output_snapshot=plan,
                tool_calls=[
                    {
                        "tool_name": init_tool,
                        "is_write_action": False,
                        "status": "completed",
                        "response": log_preview,
                    }
                ],
                tokens_in=llm_res.tokens_in,
                tokens_out=llm_res.tokens_out,
                step_cost_usd=llm_res.cost_usd,
                latency_ms=latency_ms,
                error_detail=None,
                new_run_status=RunStatus.RUNNING,
                total_step_count=next_step,
                total_cost_usd=total_cost,
            )
            return {
                "plan": plan,
                "step_count": next_step,
                "cost_usd": total_cost,
                "error": None,
            }
        except (BudgetExceededError, StepLimitExceededError, ValidationError, ToolPolicyError) as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="planner",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=prompt_cfg["primary_model"],
                status=StepStatus.FAILED,
                input_snapshot=input_snap,
                output_snapshot=None,
                tool_calls=[],
                tokens_in=0,
                tokens_out=0,
                step_cost_usd=0.0,
                latency_ms=latency_ms,
                error_detail=str(exc),
                new_run_status=RunStatus.FAILED,
                total_step_count=next_step,
                total_cost_usd=state["cost_usd"],
                run_error=str(exc),
            )
            return {"step_count": next_step, "error": str(exc)}


async def executor_node(state: CrewRunState) -> dict[str, Any]:
    start = time.perf_counter()
    run_id = state["run_id"]
    next_step = state["step_count"] + 1
    prompt_cfg = await _load_prompt_config(state["workflow_id"], state["prompt_version_tag"], "executor")
    plan = state.get("plan") or {}
    tasks = plan.get("tasks", [])
    input_snap = {"tasks": tasks, "dry_run": state["dry_run"], "retry_count": state["retry_count"]}

    await publish_run_event(
        run_id, {"event": "node_started", "agent_role": "executor", "run_status": RunStatus.RUNNING.value}
    )

    with trace_node_span(
        run_id=run_id,
        workflow_id=state["workflow_id"],
        prompt_version_tag=state["prompt_version_tag"],
        dry_run=state["dry_run"],
        node_name="executor",
        input_data=input_snap,
    ):
        try:
            LLMRouter.enforce_pre_call_guards(
                step_count=state["step_count"],
                max_steps=state["max_steps"],
                cost_usd=state["cost_usd"],
                max_cost_usd=state["max_cost_usd"],
            )

            allowed_tools: dict[str, list[str]] | None = None
            factory = get_session_factory()
            try:
                async with factory() as db:
                    allowed_tools, _ = await _load_workflow_policy(db, state["workflow_id"])
            except Exception:
                allowed_tools = DEFAULT_ALLOWED_TOOLS

            results: list[dict[str, Any]] = []
            pending_writes: list[dict[str, Any]] = []
            tool_calls_log: list[dict[str, Any]] = []

            for idx, task in enumerate(tasks):
                tool_name = task["tool_name"]
                tool_args = task.get("tool_args", {})
                is_write = bool(task.get("is_write_action", False))

                if is_write and not state["dry_run"]:
                    # Stage write actions for Verifier + HITL approval (never mutate before approval)
                    staged = {
                        "task_id": task.get("task_id", f"w-{idx}"),
                        "tool_name": tool_name,
                        "tool_args": tool_args,
                        "description": task.get("description", ""),
                    }
                    pending_writes.append(staged)
                    tool_calls_log.append(
                        {
                            "tool_name": tool_name,
                            "is_write_action": True,
                            "status": "staged_for_hitl",
                            "args": tool_args,
                        }
                    )
                else:
                    resp = await ToolGateway.execute(
                        run_id=run_id,
                        step_id=f"step-{next_step}-{task.get('task_id', idx)}",
                        agent_role=AgentRole.EXECUTOR,
                        tool_name=tool_name,
                        tool_args=tool_args,
                        dry_run=state["dry_run"],
                        workflow_allowed_tools=allowed_tools,
                    )
                    results.append(
                        {
                            "task_id": task.get("task_id", f"r-{idx}"),
                            "tool_name": tool_name,
                            "is_write_action": is_write,
                            "response": resp,
                        }
                    )
                    tool_calls_log.append(
                        {
                            "tool_name": tool_name,
                            "is_write_action": is_write,
                            "simulated": bool(resp.get("simulated", False)),
                            "status": "completed",
                            "args": tool_args,
                            "response": resp,
                        }
                    )

            llm_res = await LLMRouter.invoke_structured(
                agent_role=AgentRole.EXECUTOR,
                system_prompt=prompt_cfg["system_prompt"],
                user_payload={"results": results, "pending_writes": pending_writes},
                step_count=state["step_count"],
                max_steps=state["max_steps"],
                cost_usd=state["cost_usd"],
                max_cost_usd=state["max_cost_usd"],
                primary_override=prompt_cfg["primary_model"],
                fallback_override=prompt_cfg["fallback_model"],
                mock_generator=lambda _m: {
                    "executed_count": len(results),
                    "staged_writes_count": len(pending_writes),
                    "summary": "Collected telemetry and staged external writes for verification.",
                },
            )

            latency_ms = int((time.perf_counter() - start) * 1000)
            total_cost = round(state["cost_usd"] + llm_res.cost_usd, 6)
            output_snap = {
                "execution_results": results,
                "pending_writes": pending_writes,
                "executor_note": llm_res.content,
            }

            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="executor",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=llm_res.model_used,
                status=StepStatus.COMPLETED,
                input_snapshot=input_snap,
                output_snapshot=output_snap,
                tool_calls=tool_calls_log,
                tokens_in=llm_res.tokens_in,
                tokens_out=llm_res.tokens_out,
                step_cost_usd=llm_res.cost_usd,
                latency_ms=latency_ms,
                error_detail=None,
                new_run_status=RunStatus.RUNNING,
                total_step_count=next_step,
                total_cost_usd=total_cost,
            )

            return {
                "execution_results": results,
                "pending_writes": pending_writes,
                "step_count": next_step,
                "cost_usd": total_cost,
                "error": None,
            }
        except (BudgetExceededError, StepLimitExceededError, ToolPolicyError) as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="executor",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=prompt_cfg["primary_model"],
                status=StepStatus.FAILED,
                input_snapshot=input_snap,
                output_snapshot=None,
                tool_calls=[],
                tokens_in=0,
                tokens_out=0,
                step_cost_usd=0.0,
                latency_ms=latency_ms,
                error_detail=str(exc),
                new_run_status=RunStatus.FAILED,
                total_step_count=next_step,
                total_cost_usd=state["cost_usd"],
                run_error=str(exc),
            )
            return {"step_count": next_step, "error": str(exc)}


async def verifier_node(state: CrewRunState) -> dict[str, Any]:
    start = time.perf_counter()
    run_id = state["run_id"]
    next_step = state["step_count"] + 1
    prompt_cfg = await _load_prompt_config(state["workflow_id"], state["prompt_version_tag"], "verifier")
    input_snap = {
        "input_payload": state["input_payload"],
        "execution_results": state["execution_results"],
        "pending_writes": state["pending_writes"],
    }

    await publish_run_event(
        run_id, {"event": "node_started", "agent_role": "verifier", "run_status": RunStatus.RUNNING.value}
    )

    with trace_node_span(
        run_id=run_id,
        workflow_id=state["workflow_id"],
        prompt_version_tag=state["prompt_version_tag"],
        dry_run=state["dry_run"],
        node_name="verifier",
        input_data=input_snap,
    ):
        try:
            # Scan input & staged writes for prompt-injection / SSRF / policy anomalies
            serialized_blob = str(input_snap).lower()
            violations = [pat for pat in INJECTION_PATTERNS if pat in serialized_blob]

            inc_payload = state["input_payload"]
            incident_id = str(
                inc_payload.get("incident_id")
                or inc_payload.get("ticket_id")
                or inc_payload.get("lead_email")
                or inc_payload.get("client_id")
                or inc_payload.get("order_id")
                or "RUN-000"
            )[:64]
            if len(incident_id) < 2:
                incident_id = f"ID-{incident_id}"
            proposed_names = [w.get("tool_name", "") for w in state.get("pending_writes", [])]
            policy_check = await ToolGateway.execute(
                run_id=run_id,
                step_id=f"step-{next_step}-policy",
                agent_role=AgentRole.VERIFIER,
                tool_name="check_policy_rules",
                tool_args={"incident_id": incident_id, "proposed_actions": proposed_names},
                dry_run=state["dry_run"],
            )

            def _mock_verdict(_model: str) -> dict[str, Any]:
                if state.get("error"):
                    return {
                        "verdict": "ESCALATE",
                        "feedback": f"Upstream execution error detected: {state['error']}",
                        "policy_violations": violations or [str(state["error"])],
                    }
                if violations:
                    return {
                        "verdict": "ESCALATE",
                        "feedback": "Adversarial prompt-injection or disallowed URL pattern detected.",
                        "policy_violations": violations,
                    }
                if not state.get("execution_results"):
                    return {
                        "verdict": "RETRY",
                        "feedback": "No telemetry collected from read tools; retrying executor.",
                        "policy_violations": [],
                    }
                return {
                    "verdict": "PASS",
                    "feedback": "Telemetry verified and proposed write actions satisfy safety policies.",
                    "policy_violations": [],
                }

            llm_res = await LLMRouter.invoke_structured(
                agent_role=AgentRole.VERIFIER,
                system_prompt=prompt_cfg["system_prompt"],
                user_payload={"telemetry": input_snap, "policy_check": policy_check},
                step_count=state["step_count"],
                max_steps=state["max_steps"],
                cost_usd=state["cost_usd"],
                max_cost_usd=state["max_cost_usd"],
                primary_override=prompt_cfg["primary_model"],
                fallback_override=prompt_cfg["fallback_model"],
                mock_generator=_mock_verdict,
            )

            verdict_obj = VerificationVerdict.model_validate(llm_res.content).model_dump()
            # Never allow LLM output to override deterministic security violations
            if violations:
                verdict_obj = VerificationVerdict(
                    verdict="ESCALATE",
                    feedback="Blocked by deterministic security policy check.",
                    policy_violations=violations,
                ).model_dump()

            retry_count = state["retry_count"] + (1 if verdict_obj["verdict"] == "RETRY" else 0)
            latency_ms = int((time.perf_counter() - start) * 1000)
            total_cost = round(state["cost_usd"] + llm_res.cost_usd, 6)

            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="verifier",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=llm_res.model_used,
                status=StepStatus.COMPLETED,
                input_snapshot=input_snap,
                output_snapshot=verdict_obj,
                tool_calls=[
                    {
                        "tool_name": "check_policy_rules",
                        "is_write_action": False,
                        "status": "completed",
                        "response": policy_check,
                    }
                ],
                tokens_in=llm_res.tokens_in,
                tokens_out=llm_res.tokens_out,
                step_cost_usd=llm_res.cost_usd,
                latency_ms=latency_ms,
                error_detail=None,
                new_run_status=(
                    RunStatus.RETRYING if verdict_obj["verdict"] == "RETRY" else RunStatus.RUNNING
                ),
                total_step_count=next_step,
                total_cost_usd=total_cost,
            )

            return {
                "verification": verdict_obj,
                "retry_count": retry_count,
                "step_count": next_step,
                "cost_usd": total_cost,
            }
        except (BudgetExceededError, StepLimitExceededError, ValidationError, ToolPolicyError) as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            verdict_obj = {
                "verdict": "ESCALATE",
                "feedback": str(exc),
                "policy_violations": [str(exc)],
            }
            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="verifier",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=prompt_cfg["primary_model"],
                status=StepStatus.FAILED,
                input_snapshot=input_snap,
                output_snapshot=verdict_obj,
                tool_calls=[],
                tokens_in=0,
                tokens_out=0,
                step_cost_usd=0.0,
                latency_ms=latency_ms,
                error_detail=str(exc),
                new_run_status=RunStatus.FAILED,
                total_step_count=next_step,
                total_cost_usd=state["cost_usd"],
                run_error=str(exc),
            )
            return {"verification": verdict_obj, "step_count": next_step, "error": str(exc)}


async def hitl_gate_node(state: CrewRunState) -> dict[str, Any]:
    """
    Prepare HITL approval checkpoint before Notifier / live external writes.
    Computes SHA-256 payload_hash (TOCTOU protection), persists Approval row,
    transitions run to WAITING_APPROVAL, and triggers SLA timer callback.
    """
    run_id = state["run_id"]
    pending_writes = state.get("pending_writes", [])

    if state["dry_run"] or not pending_writes:
        return {
            "approval_status": "not_required",
            "approval_id": None,
            "approval_payload_hash": None,
        }

    proposed_payload = {"writes": pending_writes}
    payload_hash = compute_payload_hash(proposed_payload)
    target_systems = ",".join(sorted({w["tool_name"] for w in pending_writes}))
    action_summary = "; ".join(w.get("description") or w["tool_name"] for w in pending_writes)

    approval_id_str: str | None = None
    sla_minutes = get_settings().default_approval_sla_minutes

    try:
        parsed_run_id = UUID(run_id)
    except Exception:
        parsed_run_id = None

    if parsed_run_id is not None:
        factory = get_session_factory()
        async with factory() as db:
            _, sla_minutes = await _load_workflow_policy(db, state["workflow_id"])
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=sla_minutes)
            approval = Approval(
                run_id=parsed_run_id,
                target_system=target_systems,
                action_summary=action_summary[:500],
                proposed_payload=proposed_payload,
                payload_hash=payload_hash,
                risk_level="high",
                decision="pending",
                expires_at=expires_at,
            )
            db.add(approval)
            res = await db.execute(select(Run).where(Run.id == parsed_run_id))
            run_row = res.scalar_one_or_none()
            if run_row is not None:
                run_row.status = RunStatus.WAITING_APPROVAL.value
            await db.flush()
            await record_audit_event(
                db,
                run_id=parsed_run_id,
                actor="system:hitl_gate",
                event_type="approval.requested",
                payload={
                    "approval_id": str(approval.id),
                    "target_system": target_systems,
                    "payload_hash": payload_hash,
                    "sla_minutes": sla_minutes,
                },
            )
            await db.commit()
            await db.refresh(approval)
            approval_id_str = str(approval.id)

            if _schedule_sla_callback is not None:
                await _schedule_sla_callback(parsed_run_id, approval.id, sla_minutes)

    await publish_run_event(
        run_id,
        {
            "event": "waiting_approval",
            "agent_role": "hitl_gate",
            "run_status": RunStatus.WAITING_APPROVAL.value,
            "approval_id": approval_id_str,
            "payload_hash": payload_hash,
            "target_system": target_systems,
        },
    )

    return {
        "approval_id": approval_id_str,
        "approval_status": "pending",
        "approval_payload_hash": payload_hash,
    }


async def notifier_node(state: CrewRunState) -> dict[str, Any]:
    start = time.perf_counter()
    run_id = state["run_id"]
    next_step = state["step_count"] + 1
    prompt_cfg = await _load_prompt_config(state["workflow_id"], state["prompt_version_tag"], "notifier")
    pending_writes = state.get("pending_writes", [])
    input_snap = {
        "approval_status": state.get("approval_status"),
        "approval_id": state.get("approval_id"),
        "pending_writes": pending_writes,
    }

    await publish_run_event(
        run_id, {"event": "node_started", "agent_role": "notifier", "run_status": RunStatus.RUNNING.value}
    )

    with trace_node_span(
        run_id=run_id,
        workflow_id=state["workflow_id"],
        prompt_version_tag=state["prompt_version_tag"],
        dry_run=state["dry_run"],
        node_name="notifier",
        input_data=input_snap,
    ):
        try:
            LLMRouter.enforce_pre_call_guards(
                step_count=state["step_count"],
                max_steps=state["max_steps"],
                cost_usd=state["cost_usd"],
                max_cost_usd=state["max_cost_usd"],
            )

            # Verify DB approval state & TOCTOU payload hash if live writes exist
            approved_hash = state.get("approval_payload_hash")
            approval_granted = state["dry_run"] or (state.get("approval_status") == "approved")
            proposed_bundle = {"writes": pending_writes}

            if not state["dry_run"] and pending_writes and state.get("approval_id"):
                factory = get_session_factory()
                async with factory() as db:
                    res = await db.execute(
                        select(Approval).where(Approval.id == UUID(state["approval_id"]))
                    )
                    app_row = res.scalar_one_or_none()
                    if app_row is None or app_row.decision != "approved":
                        raise ToolPolicyError("HITL approval is missing or not approved")
                    approved_hash = app_row.payload_hash
                    approval_granted = True

            deliveries: list[dict[str, Any]] = []
            tool_calls_log: list[dict[str, Any]] = []

            allowed_tools: dict[str, list[str]] | None = None
            factory = get_session_factory()
            try:
                async with factory() as db:
                    allowed_tools, _ = await _load_workflow_policy(db, state["workflow_id"])
            except Exception:
                allowed_tools = DEFAULT_ALLOWED_TOOLS

            if not state["dry_run"] and pending_writes:
                for idx, item in enumerate(pending_writes):
                    resp = await ToolGateway.execute(
                        run_id=run_id,
                        step_id=f"step-{next_step}-notify-{idx}",
                        agent_role=AgentRole.NOTIFIER,
                        tool_name=item["tool_name"],
                        tool_args=item["tool_args"],
                        dry_run=False,
                        workflow_allowed_tools=allowed_tools,
                        approval_granted=approval_granted,
                        approved_payload_hash=approved_hash,
                        proposed_write_bundle=proposed_bundle,
                    )
                    deliveries.append({"tool_name": item["tool_name"], "response": resp})
                    tool_calls_log.append(
                        {
                            "tool_name": item["tool_name"],
                            "is_write_action": True,
                            "status": "completed",
                            "args": item["tool_args"],
                            "response": resp,
                        }
                    )
            elif state["dry_run"]:
                for r in state.get("execution_results", []):
                    if r.get("is_write_action"):
                        deliveries.append({"tool_name": r["tool_name"], "response": r["response"]})

            inc = state["input_payload"]
            item_ref = (
                inc.get("incident_id")
                or inc.get("ticket_id")
                or inc.get("lead_email")
                or inc.get("client_id")
                or inc.get("order_id")
                or state["workflow_id"].upper()
            )
            llm_res = await LLMRouter.invoke_structured(
                agent_role=AgentRole.NOTIFIER,
                system_prompt=prompt_cfg["system_prompt"],
                user_payload={"incident": inc, "deliveries": deliveries},
                step_count=state["step_count"],
                max_steps=state["max_steps"],
                cost_usd=state["cost_usd"],
                max_cost_usd=state["max_cost_usd"],
                primary_override=prompt_cfg["primary_model"],
                fallback_override=prompt_cfg["fallback_model"],
                mock_generator=lambda _m: {
                    "headline": f"[{item_ref}] {state['workflow_id']} Completed ({'DRY-RUN' if state['dry_run'] else 'LIVE'})",
                    "root_cause": (
                        "Upstream DB connection pool saturation after recent deployment."
                        if state["workflow_id"] == "incident_triage"
                        else f"Executed {state['workflow_id']} pipeline via Typed Tool Gateway."
                    ),
                    "recommended_actions": [
                        "Scale connection pool ceiling or roll back v2.14.8",
                        "Monitor p95 latency and 503 error rate for 15 minutes",
                    ]
                    if state["workflow_id"] == "incident_triage"
                    else [f"Review {len(deliveries)} audited delivery receipt(s) in Run Trace"],
                    "deliveries": deliveries,
                },
            )

            summary = NotifierSummary.model_validate(llm_res.content).model_dump()
            latency_ms = int((time.perf_counter() - start) * 1000)
            total_cost = round(state["cost_usd"] + llm_res.cost_usd, 6)

            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="notifier",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=llm_res.model_used,
                status=StepStatus.COMPLETED,
                input_snapshot=input_snap,
                output_snapshot=summary,
                tool_calls=tool_calls_log,
                tokens_in=llm_res.tokens_in,
                tokens_out=llm_res.tokens_out,
                step_cost_usd=llm_res.cost_usd,
                latency_ms=latency_ms,
                error_detail=None,
                new_run_status=RunStatus.COMPLETED,
                total_step_count=next_step,
                total_cost_usd=total_cost,
                final_output=summary,
            )

            return {
                "final_summary": summary,
                "step_count": next_step,
                "cost_usd": total_cost,
            }
        except (BudgetExceededError, StepLimitExceededError, ValidationError, ToolPolicyError) as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            await _persist_step_and_run(
                run_id=run_id,
                step_order=next_step,
                agent_role="notifier",
                prompt_version_tag=state["prompt_version_tag"],
                model_used=prompt_cfg["primary_model"],
                status=StepStatus.FAILED,
                input_snapshot=input_snap,
                output_snapshot=None,
                tool_calls=[],
                tokens_in=0,
                tokens_out=0,
                step_cost_usd=0.0,
                latency_ms=latency_ms,
                error_detail=str(exc),
                new_run_status=RunStatus.FAILED,
                total_step_count=next_step,
                total_cost_usd=state["cost_usd"],
                run_error=str(exc),
            )
            return {"step_count": next_step, "error": str(exc)}


async def fail_guardrail_node(state: CrewRunState) -> dict[str, Any]:
    run_id = state["run_id"]
    verdict = state.get("verification") or {}
    reason = (
        state.get("error")
        or verdict.get("feedback")
        or "Guardrail triggered: max_steps, max_cost_usd, or verification policy violation"
    )
    next_step = state["step_count"] + 1

    await _persist_step_and_run(
        run_id=run_id,
        step_order=next_step,
        agent_role="verifier",
        prompt_version_tag=state["prompt_version_tag"],
        model_used="guardrail",
        status=StepStatus.FAILED,
        input_snapshot={"step_count": state["step_count"], "cost_usd": state["cost_usd"]},
        output_snapshot={"halted_by_guardrail": True, "reason": reason},
        tool_calls=[],
        tokens_in=0,
        tokens_out=0,
        step_cost_usd=0.0,
        latency_ms=1,
        error_detail=reason,
        new_run_status=RunStatus.FAILED,
        total_step_count=next_step,
        total_cost_usd=state["cost_usd"],
        run_error=reason,
    )
    return {"error": reason, "step_count": next_step}
