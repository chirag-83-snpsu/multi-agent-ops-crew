from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select

from app.models.db_models import Approval, AuditEvent, Run, RunStep
from app.orchestrator.runner import resume_after_approval, run_crew_execution
from app.orchestrator.state import RunStatus


@pytest.mark.asyncio
async def test_dry_run_completes_all_four_nodes_and_persists_steps(db_session, memory_saver: MemorySaver):
    run = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.PENDING.value,
        trigger_source="ui",
        dry_run=True,
        input_payload={
            "incident_id": "INC-402",
            "service": "payments-api",
            "severity": "sev2",
            "title": "High p99 latency on payments",
            "summary": "DB connection pool saturation observed after v2.14.8",
        },
        max_steps=12,
        max_cost_usd=1.0,
    )
    db_session.add(run)
    run_id = run.id
    await db_session.commit()

    final_state = await run_crew_execution(str(run_id), checkpointer_override=memory_saver)
    assert final_state["final_summary"] is not None
    assert final_state["approval_status"] == "not_required"

    db_session.expire_all()
    refreshed = (await db_session.execute(select(Run).where(Run.id == run_id))).scalar_one()
    assert refreshed.status == RunStatus.COMPLETED.value
    assert refreshed.step_count == 4

    steps = (
        await db_session.execute(
            select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.step_order)
        )
    ).scalars().all()
    assert [s.agent_role for s in steps] == ["planner", "executor", "verifier", "notifier"]
    assert all(s.prompt_version_tag == "v1.1.0" for s in steps)
    assert all(s.model_used for s in steps)


@pytest.mark.asyncio
async def test_live_run_pauses_at_hitl_and_resumes_from_checkpoint(db_session, memory_saver: MemorySaver):
    run = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.PENDING.value,
        trigger_source="ui",
        dry_run=False,
        input_payload={
            "incident_id": "INC-819",
            "service": "auth-service",
            "severity": "sev1",
            "title": "JWT verification latency spike",
            "summary": "Redis cache miss spike causing upstream timeouts",
        },
        max_steps=12,
        max_cost_usd=1.0,
    )
    db_session.add(run)
    run_id = run.id
    await db_session.commit()

    # Step 1: Run pauses at WAITING_APPROVAL before notifier
    paused_state = await run_crew_execution(str(run_id), checkpointer_override=memory_saver)
    assert paused_state["approval_status"] == "pending"
    assert paused_state["approval_id"] is not None
    assert paused_state["approval_payload_hash"] is not None

    db_session.expire_all()
    refreshed = (await db_session.execute(select(Run).where(Run.id == run_id))).scalar_one()
    assert refreshed.status == RunStatus.WAITING_APPROVAL.value

    approval = (
        await db_session.execute(select(Approval).where(Approval.run_id == run_id))
    ).scalar_one()
    approval_id = approval.id
    assert approval.decision == "pending"
    assert approval.payload_hash == paused_state["approval_payload_hash"]

    # Simulate human approval in DB, then resume from checkpoint (e.g., new worker process sharing checkpointer)
    approval.decision = "approved"
    await db_session.commit()

    resumed_state = await resume_after_approval(
        str(run_id), str(approval_id), checkpointer_override=memory_saver
    )
    assert resumed_state["final_summary"] is not None

    db_session.expire_all()
    completed = (await db_session.execute(select(Run).where(Run.id == run_id))).scalar_one()
    assert completed.status == RunStatus.COMPLETED.value
    assert completed.step_count == 4

    audit_rows = (
        await db_session.execute(select(AuditEvent).where(AuditEvent.run_id == run_id))
    ).scalars().all()
    assert any(a.event_type == "approval.requested" for a in audit_rows)
