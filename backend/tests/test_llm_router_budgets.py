from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select

from app.core.config import get_settings
from app.models.db_models import Run
from app.orchestrator.llm_router import (
    BudgetExceededError,
    LLMRouter,
    StepLimitExceededError,
    _build_candidate_chain,
    get_role_route,
    resolve_effective_models,
)
from app.orchestrator.runner import run_crew_execution
from app.orchestrator.state import AgentRole, RunStatus


class Simulated429Error(Exception):
    status_code = 429


@pytest.mark.asyncio
async def test_primary_429_fails_over_to_fallback_model():
    calls: list[str] = []

    async def fake_acompletion(*, model: str, **_kwargs):
        calls.append(model)
        if len(calls) == 1:
            raise Simulated429Error("429 Rate limit exceeded")
        return {
            "content": {"verdict": "PASS", "feedback": "Fallback succeeded", "policy_violations": []},
            "tokens_in": 120,
            "tokens_out": 60,
        }

    res = await LLMRouter.invoke_structured(
        agent_role=AgentRole.VERIFIER,
        system_prompt="Verify",
        user_payload={"k": "v"},
        step_count=1,
        max_steps=12,
        cost_usd=0.0,
        max_cost_usd=1.0,
        primary_override="gpt-4o",
        fallback_override="claude-3-5-sonnet-20241022",
        acompletion_fn=fake_acompletion,
    )

    assert calls == ["gpt-4o", "claude-3-5-sonnet-20241022"]
    assert res.used_fallback is True
    assert res.model_used == "claude-3-5-sonnet-20241022"


def test_budget_and_step_ceilings_raise_cleanly():
    with pytest.raises(StepLimitExceededError):
        LLMRouter.enforce_pre_call_guards(
            step_count=12, max_steps=12, cost_usd=0.1, max_cost_usd=1.0
        )

    with pytest.raises(BudgetExceededError):
        LLMRouter.enforce_pre_call_guards(
            step_count=2, max_steps=12, cost_usd=1.0, max_cost_usd=1.0
        )


@pytest.mark.asyncio
async def test_run_exceeding_max_steps_halts_in_failed_state(db_session, memory_saver: MemorySaver):
    run = Run(
        id=uuid4(),
        workflow_id="incident_triage",
        prompt_version_tag="v1.1.0",
        status=RunStatus.PENDING.value,
        trigger_source="ui",
        dry_run=True,
        input_payload={
            "incident_id": "INC-905",
            "service": "billing-api",
            "severity": "sev2",
            "title": "Step cap test",
            "summary": "Should halt cleanly when max_steps=2 is reached",
        },
        max_steps=2,
        max_cost_usd=1.0,
    )
    db_session.add(run)
    run_id = run.id
    await db_session.commit()

    await run_crew_execution(str(run_id), checkpointer_override=memory_saver)
    db_session.expire_all()
    refreshed = (await db_session.execute(select(Run).where(Run.id == run_id))).scalar_one()
    assert refreshed.status == RunStatus.FAILED.value
    assert refreshed.error_message is not None


def test_free_llm_provider_auto_resolution(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "gsk_free_test_123")
    monkeypatch.setattr(settings, "gemini_api_key", "AIza_free_test_456")
    monkeypatch.setattr(settings, "nvidia_nim_api_key", "nvapi_free_test_789")
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    monkeypatch.setattr(settings, "ollama_api_base", "")

    route = get_role_route(AgentRole.PLANNER)
    p, f = resolve_effective_models(settings, route, "gpt-4o", "claude-3-5-sonnet-20241022")
    assert p == "groq/openai/gpt-oss-120b"
    assert f == "gemini/gemini-2.5-flash"

    # Also verify NVIDIA NIM when only NIM key is provided
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    p_nim, f_nim = resolve_effective_models(settings, route, "gpt-4o", "claude-3-5-sonnet-20241022")
    assert p_nim == "nvidia_nim/qwen/qwen4-35b-a3b"
    assert f_nim == "nvidia_nim/qwen/qwen4-35b-a3b"


def test_free_llm_cascade_includes_nvidia_nim_on_failover():
    chain = _build_candidate_chain(
        "groq/openai/gpt-oss-120b",
        "gemini/gemini-2.5-flash",
        [
            ("groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-20b"),
            ("gemini/gemini-2.5-flash", "gemini/gemini-2.5-flash"),
            ("nvidia_nim/qwen/qwen4-35b-a3b", "nvidia_nim/qwen/qwen4-35b-a3b"),
        ],
        include_free_cascade=True,
    )
    assert chain == [
        "groq/openai/gpt-oss-120b",
        "gemini/gemini-2.5-flash",
        "groq/openai/gpt-oss-20b",
        "nvidia_nim/qwen/qwen4-35b-a3b",
    ]
