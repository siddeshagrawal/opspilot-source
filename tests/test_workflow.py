from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from opspilot.api import create_app
from opspilot.config import Settings
from opspilot.schemas import (ApprovalDecision, ExecutionPlan, IncidentRequest, RiskReview)
from opspilot.services.execution import DryRunExecutor
from opspilot.services.llm import DeterministicAgents
from opspilot.workflow.graph import ConflictError, WorkflowService as BaseWorkflowService
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.knowledge.embeddings import DeterministicEmbeddings
from pathlib import Path


def WorkflowService(directory, agents):
    # Real persistent test-mode RAG on the new path; all original safety assertions retained.
    index = KnowledgeIndex(directory / "knowledge", DeterministicEmbeddings())
    if not index.status()["ready"]:
        index.ingest(Path("knowledge_base/corpus"))
    return BaseWorkflowService(directory, agents, knowledge=index)


@pytest.fixture
def incident():
    return IncidentRequest(title="API unavailable", description="The public demo API returns 503 errors.", service="demo-api")


@pytest.fixture
def svc(tmp_path):
    service = WorkflowService(tmp_path, DeterministicAgents())
    yield service
    service.close()


def decision(view, choice="approved"):
    return ApprovalDecision(decision=choice, action_hash=view.pending_action_hash)


def test_genuine_interrupt_and_no_execution(svc, incident):
    view = svc.start(incident)
    assert view.status == "awaiting_approval"
    snapshot = svc.graph.get_state(svc.config(view.workflow_id))
    assert snapshot.next == ("approval",)
    assert snapshot.tasks[0].interrupts
    assert not svc.store.executions(view.workflow_id)
    assert view.mode == "deterministic"
    assert all(e.token_usage is None for e in view.events)


def test_restart_resume_and_single_execution(tmp_path, incident):
    first = WorkflowService(tmp_path, DeterministicAgents())
    view = first.start(incident)
    first.close()
    del first
    second = WorkflowService(tmp_path, DeterministicAgents())
    try:
        assert second.get(view.workflow_id).status == "awaiting_approval"
        done = second.decide(view.workflow_id, decision(view))
        assert done.status == "completed"
        assert done.state["result"]["mode"] == "dry_run"
        assert "SIMULATED" in done.state["report"]
        assert len(second.store.executions(view.workflow_id)) == 1
        replay = DryRunExecutor(second.store).execute(done.state)
        assert replay.action_id == done.state["result"]["action_id"]
        assert len(second.store.executions(view.workflow_id)) == 1
    finally:
        second.close()


def test_rejection(svc, incident):
    view = svc.start(incident)
    result = svc.decide(view.workflow_id, decision(view, "rejected"))
    assert result.status == "rejected"
    assert not svc.store.executions(view.workflow_id)


def test_invalid_stale_and_repeated_approval(svc, incident):
    view = svc.start(incident)
    with pytest.raises(ConflictError, match="stale"):
        svc.decide(view.workflow_id, ApprovalDecision(decision="approved", action_hash="0" * 64))
    assert svc.get(view.workflow_id).status == "awaiting_approval"
    assert not svc.store.executions(view.workflow_id)
    svc.decide(view.workflow_id, decision(view))
    with pytest.raises(ConflictError, match="not awaiting"):
        svc.decide(view.workflow_id, decision(view))
    assert len(svc.store.executions(view.workflow_id)) == 1


def test_concurrent_approval(svc, incident):
    view = svc.start(incident)
    def approve():
        try:
            return svc.decide(view.workflow_id, decision(view)).status
        except ConflictError:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: approve(), range(2)))
    assert sorted(results) == ["completed", "conflict"]
    assert len(svc.store.executions(view.workflow_id)) == 1


class RevisingAgents(DeterministicAgents):
    def __init__(self, accept_after=None):
        self.reviews = 0
        self.accept_after = accept_after
        self.feedback_seen = []

    def call(self, role, context):
        if role == "planner":
            self.feedback_seen.append(context.get("review"))
        if role == "reviewer":
            self.reviews += 1
            return RiskReview(verdict="acceptable" if self.accept_after and self.reviews > self.accept_after else "revise",
                              evidence_ids=context["plan"]["action"]["evidence_ids"],
                              risks=["Needs clarification"], feedback="Clarify that impact is unverified."), None
        return super().call(role, context)


def test_conditional_revision(tmp_path, incident):
    agents = RevisingAgents(accept_after=1)
    service = WorkflowService(tmp_path, agents)
    try:
        view = service.start(incident)
        assert view.status == "awaiting_approval"
        assert view.state["revisions"] == 1
        assert len(view.state["revision_history"]) == 2
        assert agents.feedback_seen[1]["feedback"] == "Clarify that impact is unverified."
    finally:
        service.close()


def test_revision_limit_blocks(tmp_path, incident):
    agents = RevisingAgents()
    service = WorkflowService(tmp_path, agents)
    try:
        view = service.start(incident)
        assert view.status == "blocked"
        assert view.state["revisions"] == 2
        assert agents.reviews == 3
        assert len(view.state["revision_history"]) == 3
        assert not service.store.executions(view.workflow_id)
        with pytest.raises(ConflictError):
            service.decide(view.workflow_id, ApprovalDecision(decision="approved", action_hash=view.state["action_hash"]))
    finally:
        service.close()


@pytest.mark.parametrize("field,value", [("approval", {"decision": "rejected", "action_hash": "0"*64}),
                                         ("review", {"verdict": "blocked", "risks": [], "feedback": "unsafe"}),
                                         ("action_hash", "0"*64)])
def test_execution_independently_guards(svc, incident, field, value):
    view = svc.start(incident)
    state = dict(view.state)
    state["approval"] = decision(view).model_dump()
    state[field] = value
    with pytest.raises(ValueError):
        DryRunExecutor(svc.store).execute(state)
    assert not svc.store.executions(view.workflow_id)


class FailingAgents(DeterministicAgents):
    def call(self, role, context):
        raise RuntimeError("provider failure containing sensitive details")


def test_failure_is_persisted_without_fallback(tmp_path, incident):
    service = WorkflowService(tmp_path, FailingAgents())
    view = service.start(incident)
    assert view.status == "failed"
    assert not service.store.executions(view.workflow_id)
    assert any(e.status == "failed" for e in view.events)
    assert "sensitive details" not in view.model_dump_json()
    service.close()


class InventedEvidenceAgents(DeterministicAgents):
    def call(self, role, context):
        result, usage = super().call(role, context)
        if role == "planner":
            payload = result.model_dump()
            payload["evidence"] = [{"source": "fake-policy", "excerpt": "fake", "verification": "retrieved"}]
            return ExecutionPlan.model_validate(payload), usage
        return result, usage


def test_invented_retrieval_fails(tmp_path, incident):
    service = WorkflowService(tmp_path, InventedEvidenceAgents())
    try:
        assert service.start(incident).status == "failed"
    finally:
        service.close()


def test_exact_action_change_invalidates_approval(svc, incident):
    view = svc.start(incident)
    plan = dict(view.state["plan"])
    plan["action"] = dict(plan["action"], body="Changed action payload after review")
    svc.graph.update_state(svc.config(view.workflow_id), {"plan": plan})
    with pytest.raises(ConflictError, match="stale"):
        svc.decide(view.workflow_id, decision(view))
    assert not svc.store.executions(view.workflow_id)


class BlockingAgents(DeterministicAgents):
    def call(self, role, context):
        if role == "reviewer":
            return RiskReview(verdict="blocked", risks=["Unsafe request"], feedback="Stop"), None
        return super().call(role, context)


def test_immediate_block(tmp_path, incident):
    service = WorkflowService(tmp_path, BlockingAgents())
    try:
        view = service.start(incident)
        assert view.status == "blocked"
        assert len(view.state["revision_history"]) == 1
        assert not service.store.executions(view.workflow_id)
    finally:
        service.close()


def test_api_endpoints_and_auth(tmp_path, incident):
    initial = WorkflowService(tmp_path, DeterministicAgents())
    initial.close()
    app = create_app(Settings(app_auth_token="local-test-token", opspilot_mode="deterministic", opspilot_data_dir=tmp_path))
    headers = {"Authorization": "Bearer local-test-token"}
    with TestClient(app) as client:
        assert client.get("/health").json()["execution_mode"] == "dry_run"
        assert client.get("/workflows").status_code == 401
        assert client.get("/knowledge/status").status_code == 401
        assert client.get("/knowledge/status", headers=headers).json()["ready"] is True
        assert client.get("/workflows", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/workflows", json=incident.model_dump()).status_code == 401
        assert client.get("/workflows/missing", headers=headers).status_code == 404
        assert client.post("/workflows", headers=headers, json={}).status_code == 422
        response = client.post("/workflows", headers=headers, json=incident.model_dump())
        assert response.status_code == 201
        view = response.json()
        workflow_id = view["workflow_id"]
        assert client.get("/workflows", headers=headers).json()[0]["workflow_id"] == workflow_id
        assert client.get(f"/workflows/{workflow_id}", headers=headers).json()["status"] == "awaiting_approval"
        assert client.post(f"/workflows/{workflow_id}/decision", json={}, headers=headers).status_code == 422
        bad = {"decision": "approved", "action_hash": "0"*64}
        assert client.post(f"/workflows/{workflow_id}/decision", json=bad, headers=headers).status_code == 409
        good = {"decision": "approved", "action_hash": view["pending_action_hash"]}
        result = client.post(f"/workflows/{workflow_id}/decision", json=good, headers=headers)
        assert result.status_code == 200
        assert result.json()["status"] == "completed"
        assert client.post(f"/workflows/{workflow_id}/decision", json=good, headers=headers).status_code == 409
        assert client.post("/workflows/missing/decision", json=good, headers=headers).status_code == 404
