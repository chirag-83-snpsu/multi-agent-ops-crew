import pytest
from pydantic import ValidationError

from app.models.schemas import IncidentTriggerPayload, RunCreateRequest
from app.orchestrator.state import (
    ExecutionPlan,
    PlanTask,
    RunStatus,
    VALID_RUN_TRANSITIONS,
    VerificationVerdict,
    compute_payload_hash,
)


def test_run_status_enum_contains_all_seven_states():
    expected = {
        "PENDING",
        "RUNNING",
        "WAITING_APPROVAL",
        "RETRYING",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
    }
    assert {s.value for s in RunStatus} == expected
    assert set(VALID_RUN_TRANSITIONS.keys()) == set(RunStatus)


def test_strict_schemas_reject_extra_fields():
    with pytest.raises(ValidationError):
        PlanTask(
            task_id="t1",
            description="Fetch logs",
            tool_name="fetch_incident_logs",
            tool_args={},
            unexpected_field="malicious",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        ExecutionPlan(
            incident_summary="DB timeout",
            tasks=[
                PlanTask(
                    task_id="t1",
                    description="Check metrics",
                    tool_name="get_service_metrics",
                    tool_args={"service": "api"},
                )
            ],
            rationale="Check latency",
            extra_key=123,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        VerificationVerdict(
            verdict="PASS",
            feedback="Looks good",
            extra_flag=True,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        RunCreateRequest(
            workflow_id="incident_triage",
            input_payload={"incident_id": "INC-1"},
            injected="nope",  # type: ignore[call-arg]
        )


def test_incident_trigger_payload_validation():
    valid = IncidentTriggerPayload(
        incident_id="INC-402",
        service="checkout-api",
        severity="sev1",
        title="503 storm on checkout",
        summary="Upstream DB connection pool saturated",
    )
    assert valid.incident_id == "INC-402"

    with pytest.raises(ValidationError):
        IncidentTriggerPayload(
            incident_id="INC 402; DROP TABLE runs;",
            service="checkout-api",
            severity="sev1",
            title="503 storm",
            summary="Bad ID",
        )


def test_canonical_payload_hash_is_deterministic():
    a = {"b": 2, "a": [1, 3]}
    b = {"a": [1, 3], "b": 2}
    assert compute_payload_hash(a) == compute_payload_hash(b)
    assert compute_payload_hash(a) != compute_payload_hash({"a": [1, 4], "b": 2})
