from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from uuid import UUID

from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.models.db_models import Run
from app.orchestrator.graph import build_ops_crew_graph
from app.orchestrator.state import CrewRunState, RunStatus

# Process-wide MemorySaver fallback for SQLite/unit-test environments without PostgreSQL
_memory_checkpointer = MemorySaver()


@asynccontextmanager
async def get_checkpointer() -> AsyncIterator[Any]:
    settings = get_settings()
    ckpt_url = settings.checkpoint_database_url
    if not ckpt_url and settings.database_url.startswith("postgresql"):
        ckpt_url = settings.database_url.replace("+asyncpg", "")

    if ckpt_url.startswith("postgresql"):
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(ckpt_url) as saver:
            async with saver.conn.cursor() as cur:
                await cur.execute("SELECT to_regclass('public.checkpoints')")
                row = await cur.fetchone()
            existing_tbl = row["to_regclass"] if isinstance(row, dict) else (row[0] if row else None)
            if not existing_tbl:
                await saver.setup()
            yield saver
    else:
        yield _memory_checkpointer


def get_memory_checkpointer() -> MemorySaver:
    return _memory_checkpointer


async def run_crew_execution(
    run_id: str,
    *,
    checkpointer_override: Any | None = None,
) -> dict[str, Any]:
    """Execute a PENDING run through the LangGraph state machine until completion, pause, or failure."""
    factory = get_session_factory()
    async with factory() as db:
        res = await db.execute(select(Run).where(Run.id == UUID(run_id)))
        run_row = res.scalar_one_or_none()
        if run_row is None:
            raise ValueError(f"Run {run_id} not found")
        if run_row.status == RunStatus.CANCELLED.value:
            return {"run_id": run_id, "status": RunStatus.CANCELLED.value}

        run_row.status = RunStatus.RUNNING.value
        await db.commit()

        initial_state: CrewRunState = {
            "run_id": run_id,
            "workflow_id": run_row.workflow_id,
            "prompt_version_tag": run_row.prompt_version_tag,
            "dry_run": run_row.dry_run,
            "input_payload": dict(run_row.input_payload),
            "plan": None,
            "execution_results": [],
            "pending_writes": [],
            "verification": None,
            "approval_id": None,
            "approval_status": "not_required" if run_row.dry_run else "pending",
            "approval_payload_hash": None,
            "final_summary": None,
            "step_count": run_row.step_count,
            "max_steps": run_row.max_steps,
            "retry_count": 0,
            "max_retries": get_settings().default_max_retries,
            "cost_usd": float(run_row.cost_usd),
            "max_cost_usd": float(run_row.max_cost_usd),
            "error": None,
        }

    config = {"configurable": {"thread_id": run_id}}

    async def _invoke(saver: Any) -> dict[str, Any]:
        graph = build_ops_crew_graph(saver)
        await graph.ainvoke(initial_state, config=config)
        snapshot = await graph.aget_state(config)
        # If paused before notifier in Dry-Run mode (or no pending writes), complete notifier immediately
        if snapshot.next and "notifier" in snapshot.next:
            vals = snapshot.values
            if vals.get("dry_run") or not vals.get("pending_writes"):
                await graph.ainvoke(None, config=config)
                snapshot = await graph.aget_state(config)
        return dict(snapshot.values)

    if checkpointer_override is not None:
        return await _invoke(checkpointer_override)
    async with get_checkpointer() as saver:
        return await _invoke(saver)


async def resume_after_approval(
    run_id: str,
    approval_id: str,
    *,
    checkpointer_override: Any | None = None,
) -> dict[str, Any]:
    """Resume a WAITING_APPROVAL run from its PostgreSQL checkpoint into Notifier."""
    config = {"configurable": {"thread_id": run_id}}

    async def _resume(saver: Any) -> dict[str, Any]:
        graph = build_ops_crew_graph(saver)
        await graph.aupdate_state(
            config,
            {"approval_status": "approved", "approval_id": approval_id},
        )
        await graph.ainvoke(None, config=config)
        snapshot = await graph.aget_state(config)
        return dict(snapshot.values)

    if checkpointer_override is not None:
        return await _resume(checkpointer_override)
    async with get_checkpointer() as saver:
        return await _resume(saver)


async def resume_failed_run(
    run_id: str,
    parameter_overrides: dict[str, Any] | None = None,
    *,
    checkpointer_override: Any | None = None,
) -> dict[str, Any]:
    """Resume a FAILED run from its last valid checkpoint without re-running completed write steps."""
    config = {"configurable": {"thread_id": run_id}}

    async def _resume(saver: Any) -> dict[str, Any]:
        graph = build_ops_crew_graph(saver)
        snapshot = await graph.aget_state(config)
        vals = dict(snapshot.values or {})

        if not vals:
            factory = get_session_factory()
            async with factory() as db:
                run_row = (await db.execute(select(Run).where(Run.id == UUID(run_id)))).scalar_one_or_none()
                if run_row is None:
                    raise ValueError(f"Run {run_id} not found")
                merged_input = {**dict(run_row.input_payload), **(parameter_overrides or {})}
                rehydrated: CrewRunState = {
                    "run_id": run_id,
                    "workflow_id": run_row.workflow_id,
                    "prompt_version_tag": run_row.prompt_version_tag,
                    "dry_run": run_row.dry_run,
                    "input_payload": merged_input,
                    "plan": None,
                    "execution_results": [],
                    "pending_writes": [],
                    "verification": None,
                    "approval_id": None,
                    "approval_status": "not_required" if run_row.dry_run else "pending",
                    "approval_payload_hash": None,
                    "final_summary": None,
                    "step_count": run_row.step_count,
                    "max_steps": run_row.max_steps,
                    "retry_count": 0,
                    "max_retries": get_settings().default_max_retries,
                    "cost_usd": float(run_row.cost_usd),
                    "max_cost_usd": float(run_row.max_cost_usd),
                    "error": None,
                }
            await graph.ainvoke(rehydrated, config=config)
        else:
            merged_input = {**vals.get("input_payload", {}), **(parameter_overrides or {})}
            await graph.aupdate_state(
                config,
                {
                    "input_payload": merged_input,
                    "retry_count": 0,
                    "error": None,
                },
                as_node="planner" if not vals.get("plan") else "executor",
            )
            await graph.ainvoke(None, config=config)

        updated = await graph.aget_state(config)
        if updated.next and "notifier" in updated.next:
            if updated.values.get("dry_run") or not updated.values.get("pending_writes"):
                await graph.ainvoke(None, config=config)
                updated = await graph.aget_state(config)
        return dict(updated.values)

    if checkpointer_override is not None:
        return await _resume(checkpointer_override)
    async with get_checkpointer() as saver:
        return await _resume(saver)
