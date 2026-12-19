from typing import Any

from langgraph.graph import END, StateGraph

from app.orchestrator.nodes import (
    executor_node,
    fail_guardrail_node,
    hitl_gate_node,
    notifier_node,
    planner_node,
    verifier_node,
)
from app.orchestrator.state import CrewRunState


def route_after_planner(state: CrewRunState) -> str:
    if state.get("error"):
        return "fail_guardrail"
    if state.get("step_count", 0) >= state.get("max_steps", 12) or state.get("cost_usd", 0.0) >= state.get("max_cost_usd", 1.0):
        return "fail_guardrail"
    return "executor"


def route_after_executor(state: CrewRunState) -> str:
    if state.get("error"):
        return "fail_guardrail"
    if state.get("step_count", 0) >= state.get("max_steps", 12) or state.get("cost_usd", 0.0) >= state.get("max_cost_usd", 1.0):
        return "fail_guardrail"
    return "verifier"


def route_after_verifier(state: CrewRunState) -> str:
    if state.get("step_count", 0) >= state.get("max_steps", 12) or state.get("cost_usd", 0.0) >= state.get("max_cost_usd", 1.0):
        return "fail_guardrail"
    verdict = (state.get("verification") or {}).get("verdict", "ESCALATE")
    if verdict == "PASS":
        return "hitl_gate"
    if verdict == "RETRY" and state.get("retry_count", 0) < state.get("max_retries", 3):
        return "executor"
    return "fail_guardrail"


def build_ops_crew_graph(checkpointer: Any):
    """Build deterministic 4-node state graph with HITL interrupt before Notifier."""
    builder = StateGraph(CrewRunState)

    builder.add_node("planner", planner_node)
    builder.add_node("executor", executor_node)
    builder.add_node("verifier", verifier_node)
    builder.add_node("hitl_gate", hitl_gate_node)
    builder.add_node("notifier", notifier_node)
    builder.add_node("fail_guardrail", fail_guardrail_node)

    builder.set_entry_point("planner")
    builder.add_conditional_edges(
        "planner",
        route_after_planner,
        {"executor": "executor", "fail_guardrail": "fail_guardrail"},
    )
    builder.add_conditional_edges(
        "executor",
        route_after_executor,
        {"verifier": "verifier", "fail_guardrail": "fail_guardrail"},
    )
    builder.add_conditional_edges(
        "verifier",
        route_after_verifier,
        {
            "executor": "executor",
            "hitl_gate": "hitl_gate",
            "fail_guardrail": "fail_guardrail",
        },
    )
    builder.add_edge("hitl_gate", "notifier")
    builder.add_edge("notifier", END)
    builder.add_edge("fail_guardrail", END)

    return builder.compile(
        checkpointer=checkpointer,
        interrupt_before=["notifier"],
    )
