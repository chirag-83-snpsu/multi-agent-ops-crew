from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import litellm

from app.core.config import get_settings
from app.orchestrator.state import AgentRole


class BudgetExceededError(RuntimeError):
    """Raised when cost_usd reaches or exceeds max_cost_usd."""


class StepLimitExceededError(RuntimeError):
    """Raised when step_count reaches or exceeds max_steps."""


class PrimaryModelTransientError(RuntimeError):
    """Raised on 429/5xx from primary LLM to trigger fallback model."""


@dataclass(frozen=True)
class ModelRoute:
    primary_model: str
    fallback_model: str
    cost_per_1k_in_usd: float
    cost_per_1k_out_usd: float


@dataclass(frozen=True)
class LLMCallResult:
    content: dict[str, Any]
    model_used: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    used_fallback: bool


def get_role_route(agent_role: AgentRole) -> ModelRoute:
    settings = get_settings()
    mapping = {
        AgentRole.PLANNER: ModelRoute(
            primary_model=settings.llm_planner_primary,
            fallback_model=settings.llm_planner_fallback,
            cost_per_1k_in_usd=0.0025,
            cost_per_1k_out_usd=0.0100,
        ),
        AgentRole.EXECUTOR: ModelRoute(
            primary_model=settings.llm_executor_primary,
            fallback_model=settings.llm_executor_fallback,
            cost_per_1k_in_usd=0.00015,
            cost_per_1k_out_usd=0.0006,
        ),
        AgentRole.VERIFIER: ModelRoute(
            primary_model=settings.llm_verifier_primary,
            fallback_model=settings.llm_verifier_fallback,
            cost_per_1k_in_usd=0.0025,
            cost_per_1k_out_usd=0.0100,
        ),
        AgentRole.NOTIFIER: ModelRoute(
            primary_model=settings.llm_notifier_primary,
            fallback_model=settings.llm_notifier_fallback,
            cost_per_1k_in_usd=0.00015,
            cost_per_1k_out_usd=0.0006,
        ),
    }
    return mapping[agent_role]


def estimate_cost_usd(route: ModelRoute, tokens_in: int, tokens_out: int) -> float:
    cost = (tokens_in / 1000.0) * route.cost_per_1k_in_usd + (
        tokens_out / 1000.0
    ) * route.cost_per_1k_out_usd
    return round(cost, 6)


def _is_failover_status(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status in {429, 500, 502, 503, 504}:
        return True
    msg = str(exc).lower()
    return any(code in msg for code in ("429", "rate limit", "502", "503", "504", "overloaded"))


class LLMRouter:
    """
    Role-based LLM Router with pre-call step/budget enforcement and primary->fallback failover.
    """

    @staticmethod
    def enforce_pre_call_guards(
        *, step_count: int, max_steps: int, cost_usd: float, max_cost_usd: float
    ) -> None:
        if step_count >= max_steps:
            raise StepLimitExceededError(
                f"Step ceiling reached: step_count={step_count} >= max_steps={max_steps}"
            )
        if cost_usd >= max_cost_usd:
            raise BudgetExceededError(
                f"Budget ceiling reached: cost_usd={cost_usd:.6f} >= max_cost_usd={max_cost_usd:.6f}"
            )

    @classmethod
    async def invoke_structured(
        cls,
        *,
        agent_role: AgentRole,
        system_prompt: str,
        user_payload: dict[str, Any],
        step_count: int,
        max_steps: int,
        cost_usd: float,
        max_cost_usd: float,
        primary_override: str | None = None,
        fallback_override: str | None = None,
        mock_generator: Callable[[str], dict[str, Any]] | None = None,
        acompletion_fn: Callable[..., Awaitable[Any]] | None = None,
    ) -> LLMCallResult:
        cls.enforce_pre_call_guards(
            step_count=step_count,
            max_steps=max_steps,
            cost_usd=cost_usd,
            max_cost_usd=max_cost_usd,
        )

        settings = get_settings()
        route = get_role_route(agent_role)
        primary_model = primary_override or route.primary_model
        fallback_model = fallback_override or route.fallback_model

        # Deterministic offline mock mode when enabled or no provider credentials are present
        has_live_key = bool(settings.openai_api_key or settings.anthropic_api_key)
        if (settings.llm_mock_mode or not has_live_key) and acompletion_fn is None:
            if mock_generator is None:
                raise RuntimeError("mock_generator is required in llm_mock_mode")
            tokens_in = max(180, len(str(user_payload)) // 3)
            tokens_out = 210
            call_cost = estimate_cost_usd(route, tokens_in, tokens_out)
            if cost_usd + call_cost > max_cost_usd:
                raise BudgetExceededError(
                    f"Projected call cost ({cost_usd + call_cost:.6f}) exceeds max_cost_usd={max_cost_usd:.6f}"
                )
            return LLMCallResult(
                content=mock_generator(primary_model),
                model_used=f"{primary_model} (mock)" if settings.llm_mock_mode else primary_model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=call_cost,
                used_fallback=False,
            )

        caller = acompletion_fn or litellm.acompletion
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": str(user_payload)},
        ]

        async def _call(model: str) -> Any:
            return await caller(
                model=model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.0,
            )

        used_fallback = False
        chosen_model = primary_model
        try:
            raw_resp = await _call(primary_model)
        except Exception as exc:
            if not _is_failover_status(exc):
                raise
            used_fallback = True
            chosen_model = fallback_model
            raw_resp = await _call(fallback_model)

        # Parse structured response (supports dict or LiteLLM ModelResponse)
        if isinstance(raw_resp, dict) and "content" in raw_resp and isinstance(raw_resp["content"], dict):
            content = raw_resp["content"]
            tokens_in = int(raw_resp.get("tokens_in", 200))
            tokens_out = int(raw_resp.get("tokens_out", 200))
        else:
            import json

            text = raw_resp.choices[0].message.content
            content = json.loads(text) if isinstance(text, str) else text
            usage = getattr(raw_resp, "usage", None)
            tokens_in = int(getattr(usage, "prompt_tokens", 250) or 250)
            tokens_out = int(getattr(usage, "completion_tokens", 200) or 200)

        call_cost = estimate_cost_usd(route, tokens_in, tokens_out)
        if cost_usd + call_cost > max_cost_usd:
            raise BudgetExceededError(
                f"Actual call cost ({cost_usd + call_cost:.6f}) exceeds max_cost_usd={max_cost_usd:.6f}"
            )

        return LLMCallResult(
            content=content,
            model_used=chosen_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=call_cost,
            used_fallback=used_fallback,
        )
