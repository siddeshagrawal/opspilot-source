from typing import TypedDict


class WorkflowState(TypedDict, total=False):
    schema_version: int
    agent_model: str | None
    agent_provider: str
    execution_mode: str
    knowledge_queries: dict
    retrieval_history: list[dict]
    retrieval_round: int
    assessment: dict
    index_identity: str
    index_fingerprint: str
    workflow_id: str
    request: dict
    classification: dict
    evidence: list[dict]
    plan: dict
    review: dict
    revision_history: list[dict]
    revisions: int
    approval: dict
    action_hash: str | None
    result: dict
    status: str
    report: str
    interactive: bool
    original_request: dict
    clarification: dict | None
    clarification_round: int
    clarification_history: list[dict]
    human_revision_history: list[dict]
    human_revisions: int
    approval_history: list[dict]
    decision_generation: int
    revision_route: str
    evidence_intelligence: bool
    evidence_lanes: list[dict]
    quarantined_evidence: list[str]
