import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IncidentRequest(Contract):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=12000)
    service: str = Field(min_length=1, max_length=200)


class ClarificationQuestion(Contract):
    question_id: Literal["service","context","impact","security","authorization"]
    question: str = Field(min_length=3,max_length=300)
    why: str = Field(min_length=3,max_length=500)
    options: list[str] = Field(default_factory=list,max_length=5)
    required: bool = True


class ClarificationRequest(Contract):
    clarification_id: str
    round: int
    questions: list[ClarificationQuestion] = Field(min_length=1,max_length=3)


class ClarificationResponse(Contract):
    workflow_id: str
    clarification_id: str
    answers: dict[str,str] = Field(max_length=3)
    unavailable: list[str] = Field(default_factory=list,max_length=3)


class RevisionFeedback(Contract):
    instruction: str = Field(min_length=3,max_length=2000)
    scope: Literal["plan","evidence","facts"] = "plan"
    service: str | None = Field(default=None,min_length=1,max_length=200)
    description: str | None = Field(default=None,min_length=10,max_length=8000)


class Classification(Contract):
    category: Literal["availability", "performance", "security", "other"]
    severity: Literal["low", "medium", "high", "critical"]
    summary: str = Field(min_length=1, max_length=2000)
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list,max_length=3)


class EvidenceReference(Contract):
    source: str
    excerpt: str
    verification: Literal["unverified", "retrieved"] = "unverified"
    evidence_id: str | None = None


class RetrievedEvidence(Contract):
    evidence_id: str
    document_id: str
    title: str
    section_id: str
    section: str
    version: str
    document_type: Literal["policy", "runbook", "historical"]
    effective_date: str
    source_path: str
    text: str
    rank: int
    score: float
    method: Literal["semantic", "keyword", "hybrid"]


class KnowledgeQueries(Contract):
    information_needs: list[str] = Field(min_length=1, max_length=5)
    policy_questions: list[str] = Field(min_length=1, max_length=4)
    queries: list[str] = Field(min_length=1, max_length=3)


class EvidenceAssessment(Contract):
    sufficient: bool
    relevant_ids: list[str] = Field(max_length=12)
    missing_information: list[str] = Field(max_length=8)
    conflicts: list[str] = Field(max_length=5)
    explanation: str = Field(max_length=2000)


class GroundedStep(Contract):
    recommendation: str = Field(min_length=1, max_length=1200)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)


class ProposedAction(Contract):
    kind: Literal["create_incident_ticket"] = "create_incident_ticket"
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=8000)
    target: Literal["demo_incident_queue"] = "demo_incident_queue"
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)
    incident_service: str = Field(default="", max_length=200)
    incident_severity: Literal["low", "medium", "high", "critical"] | None = None
    impact: str = Field(default="", max_length=1000)
    owner: str = Field(default="", max_length=200)
    operational_change: Literal["none"] = "none"
    payload_version: Literal[3] = 3
    execution_mode: Literal["dry_run", "github"] = "dry_run"
    operation: Literal["create_issue"] = "create_issue"
    github_owner: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
    github_repo: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}$")
    action_id: str = ""
    workflow_id: str = ""


def action_hash(action: ProposedAction | dict) -> str:
    payload = ProposedAction.model_validate(action).model_dump(mode="json")
    return hashlib.sha256(b"opspilot-action-v3\0" + json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def authorization_context_hash(state: dict) -> str:
    fields = ("workflow_id", "schema_version", "request", "classification", "plan", "review", "assessment",
              "evidence", "index_identity", "index_fingerprint")
    if "decision_generation" in state:fields += ("decision_generation",)
    return hashlib.sha256(json.dumps({key: state.get(key) for key in fields}, sort_keys=True,
                                    separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class ExecutionPlan(Contract):
    rationale: str = Field(min_length=1, max_length=4000)
    steps: list[str] = Field(min_length=1, max_length=10)
    evidence: list[EvidenceReference] = Field(max_length=10)
    action: ProposedAction
    grounded_steps: list[GroundedStep] = Field(default_factory=list, max_length=10)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    missing_information: list[str] = Field(default_factory=list, max_length=8)


class ClaimSupport(Contract):
    step_index: int = Field(ge=0,le=9)
    claim: str = Field(min_length=1,max_length=1200)
    evidence_ids: list[str] = Field(min_length=1,max_length=8)
    quotes: dict[str,str] = Field(max_length=8)
    support: Literal["supported","unsupported","uncertain"]
    explanation: str = Field(min_length=1,max_length=1000)


class RiskReview(Contract):
    verdict: Literal["acceptable", "revise", "blocked"]
    risks: list[str] = Field(max_length=10)
    feedback: str = Field(max_length=4000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=12)
    mandatory_violations: list[str] = Field(default_factory=list, max_length=8)
    claim_support: list[ClaimSupport] = Field(default_factory=list,max_length=10)


class ApprovalDecision(Contract):
    decision: Literal["approved", "rejected", "request_changes"]
    action_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    comment: str = Field(default="", max_length=2000)
    workflow_id: str | None = None
    generation: int | None = Field(default=None,ge=0)
    feedback: RevisionFeedback | None = None


class ExecutionResult(Contract):
    action_id: str
    mode: Literal["dry_run", "github"] = "dry_run"
    status: Literal["simulated", "prepared", "in_flight", "succeeded", "failed", "unknown"] = "simulated"
    message: str = "SIMULATED: approved action recorded locally; no external action performed."
    issue_id: int | None = None
    issue_number: int | None = None
    issue_url: str | None = None
    failure_category: str | None = None
    http_status: int | None = None
    operator_review_required: bool = False


class WorkflowStatus(str, Enum):
    queued = "queued"
    interrupted = "interrupted"
    running = "running"
    awaiting_clarification = "awaiting_clarification"
    awaiting_approval = "awaiting_approval"
    blocked = "blocked"
    rejected = "rejected"
    completed = "completed"
    failed = "failed"
    reconciliation_required = "reconciliation_required"


class ActivityEvent(Contract):
    event_id: int | None = None
    workflow_id: str
    node: str
    status: str
    timestamp: str = Field(default_factory=now)
    duration_ms: float | None = None
    token_usage: dict[str, int] | None = None
    detail: str | None = None
    metadata: dict = Field(default_factory=dict)


class RecoveryRequest(Contract):
    reason: str = Field(min_length=1, max_length=500)


class ExecutionJob(Contract):
    id: str
    kind: Literal["start","retry","decision","clarification"]
    status: Literal["queued","running","paused","completed","blocked","failed","interrupted"]
    created_at: str
    updated_at: str
    failure: str | None = None
    retries: int = Field(ge=0)
    reason: str | None = None


class WorkflowView(Contract):
    workflow_id: str
    mode: str
    execution_mode: Literal["dry_run", "github"] = "dry_run"
    status: WorkflowStatus
    state: dict
    events: list[ActivityEvent]
    pending_action_hash: str | None = None
    execution: ExecutionResult | None = None
    execution_attempts: list[dict] = Field(default_factory=list)

    active_interrupt: dict | None = None
    job: ExecutionJob | None = None
    recovery: dict = Field(default_factory=dict)


class ProgressView(Contract):
    workflow_id: str
    status: WorkflowStatus
    job: ExecutionJob | None
    recovery: dict
    events: list[ActivityEvent]
    cursor: int
    interrupt: dict | None = None


class TaskUpdate(Contract):
    status: Literal["pending","completed"]
    note: str = Field(min_length=1,max_length=2000)
