import hashlib
import json
from enum import Enum
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


VALID_RUN_TRANSITIONS: dict[RunStatus, set[RunStatus]] = {
    RunStatus.PENDING: {RunStatus.RUNNING, RunStatus.CANCELLED},
    RunStatus.RUNNING: {
        RunStatus.WAITING_APPROVAL,
        RunStatus.RETRYING,
        RunStatus.COMPLETED,
        RunStatus.FAILED,
        RunStatus.CANCELLED,
    },
    RunStatus.WAITING_APPROVAL: {RunStatus.RUNNING, RunStatus.CANCELLED},
    RunStatus.RETRYING: {RunStatus.RUNNING, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.COMPLETED: set(),
    RunStatus.FAILED: {RunStatus.PENDING, RunStatus.RUNNING},  # resumable from checkpoint
    RunStatus.CANCELLED: set(),
}


class StepStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class AgentRole(str, Enum):
    PLANNER = "planner"
    EXECUTOR = "executor"
    VERIFIER = "verifier"
    NOTIFIER = "notifier"


class ApprovalDecision(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlanTask(StrictBaseModel):
    task_id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=1000)
    tool_name: str = Field(min_length=1, max_length=128)
    tool_args: dict[str, Any] = Field(default_factory=dict)
    is_write_action: bool = False


class ExecutionPlan(StrictBaseModel):
    incident_summary: str = Field(min_length=1, max_length=2000)
    tasks: list[PlanTask] = Field(min_length=1, max_length=6)
    rationale: str = Field(min_length=1, max_length=2000)


class VerificationVerdict(StrictBaseModel):
    verdict: Literal["PASS", "RETRY", "ESCALATE"]
    feedback: str = Field(min_length=1, max_length=2000)
    policy_violations: list[str] = Field(default_factory=list)


class NotifierSummary(StrictBaseModel):
    headline: str = Field(min_length=1, max_length=500)
    root_cause: str = Field(min_length=1, max_length=2000)
    recommended_actions: list[str] = Field(default_factory=list)
    deliveries: list[dict[str, Any]] = Field(default_factory=list)


class CrewRunState(TypedDict):
    run_id: str
    workflow_id: str
    prompt_version_tag: str
    dry_run: bool
    input_payload: dict[str, Any]
    plan: dict[str, Any] | None
    execution_results: list[dict[str, Any]]
    pending_writes: list[dict[str, Any]]
    verification: dict[str, Any] | None
    approval_id: str | None
    approval_status: Literal["pending", "approved", "rejected", "not_required"]
    approval_payload_hash: str | None
    final_summary: dict[str, Any] | None
    step_count: int
    max_steps: int
    retry_count: int
    max_retries: int
    cost_usd: float
    max_cost_usd: float
    error: str | None


def canonical_json(data: Any) -> str:
    """Deterministic canonical JSON serialization for cryptographic hashing."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def compute_payload_hash(payload: Any) -> str:
    """Compute SHA-256 hex digest of canonical JSON payload for TOCTOU protection."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
