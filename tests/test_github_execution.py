from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import secrets
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from opspilot.api import create_app
from opspilot.config import Settings
from opspilot.knowledge.embeddings import DeterministicEmbeddings
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.schemas import ApprovalDecision, ExecutionResult, IncidentRequest, ProposedAction, action_hash
from opspilot.services.actions import marker
from opspilot.services.execution import DryRunExecutor, ExecutionService
from opspilot.services.github import GitHubAdapter
from opspilot.services.llm import DeterministicAgents
from opspilot.services.persistence import Store
from opspilot.workflow.graph import ConflictError, WorkflowService


@pytest.fixture(scope="session")
def github_index_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("github-knowledge")
    index = KnowledgeIndex(root, DeterministicEmbeddings())
    index.ingest(Path("knowledge_base/corpus"))
    index.close()
    return root


@pytest.fixture
def settings(tmp_path, github_index_root):
    return Settings(app_auth_token=SecretStr(secrets.token_urlsafe(32)), opspilot_mode="deterministic",
        execution_mode="github", github_token=SecretStr(secrets.token_urlsafe(32)),
        github_owner="northstar-demo", github_repo="opspilot-incidents", github_read_retries=0,
        opspilot_data_dir=tmp_path, opspilot_index_dir=github_index_root)


@pytest.fixture
def incident():
    return IncidentRequest(title="Aurora API unavailable", description="Synthetic HTTP 503 errors after deployment; impact unverified.", service="Aurora API")


class GitHubMock:
    def __init__(self, status=201, timeout=False, headers=None, read_failures=0):
        self.requests = []
        self.issues = []
        self.status, self.timeout, self.headers = status, timeout, headers or {}
        self.read_failures = read_failures
        self.before_post = None

    def __call__(self, request):
        assert request.url.scheme == "https" and request.url.host == "api.github.com"
        assert request.url.path == "/repos/northstar-demo/opspilot-incidents/issues"
        assert request.headers["authorization"].startswith("Bearer ")
        payload = json.loads(request.content) if request.method == "POST" else None
        self.requests.append((request.method, str(request.url), payload))
        if request.method == "POST":
            if self.before_post is not None:
                self.before_post(payload)
            if self.status == 201:
                issue = {"id": 1234, "number": 42, "html_url": "https://github.com/northstar-demo/opspilot-incidents/issues/42",
                         **payload}
                self.issues.append(issue)
            if self.timeout:
                raise httpx.ReadTimeout("synthetic ambiguous network timeout")
            return httpx.Response(self.status, json=self.issues[-1] if self.status == 201 else {"message": "Provider error not copied"}, headers=self.headers)
        if self.read_failures:
            self.read_failures -= 1
            return httpx.Response(503, json={"message": "Unavailable"})
        return httpx.Response(200, json=self.issues)

    @property
    def posts(self):
        return [request for request in self.requests if request[0] == "POST"]


@pytest.fixture
def mock():
    return GitHubMock()


@pytest.fixture
def service(settings, mock):
    instance = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings,
                               github_transport=httpx.MockTransport(mock))
    yield instance
    instance.close()


def approve(service, view, decision="approved"):
    return service.decide(view.workflow_id, ApprovalDecision(decision=decision, action_hash=view.pending_action_hash))


def test_no_request_before_approval_and_exact_outbound(service, mock, incident):
    view = service.start(incident)
    assert view.status == "awaiting_approval" and not mock.requests
    action = ProposedAction.model_validate(view.state["plan"]["action"])
    assert action.execution_mode == "github" and action.github_repo == "opspilot-incidents"
    assert action.body.count(marker(action)) == 1
    assert "Proposed response steps — not performed" in action.body
    def intent_is_durable(payload):
        row = service.store.execution(view.workflow_id)
        assert row["status"] == "in_flight"
        assert json.loads(row["action"])["body"] == payload["body"]
        service.store.verify_authorization({**view.state,
            "approval": ApprovalDecision(decision="approved", action_hash=view.pending_action_hash).model_dump()})
    mock.before_post = intent_is_durable
    done = approve(service, view)
    assert done.status == "completed" and done.execution_mode == "github"
    assert len(mock.posts) == 1
    assert mock.posts[0][2] == {"title": action.title, "body": action.body}
    assert done.execution.status == "succeeded"
    assert done.execution.issue_id == 1234 and done.execution.issue_number == 42
    persisted = service.store.execution(view.workflow_id)
    assert persisted["status"] == "succeeded"
    assert json.loads(persisted["result"])["issue_url"] == done.execution.issue_url
    assert len(done.execution_attempts) == 1 and done.execution_attempts[0]["http_status"] == 201
    assert any(e.status == "prepared" for e in done.events)


def test_rejection_no_github_write(service, mock, incident):
    result = approve(service, service.start(incident), "rejected")
    assert result.status == "rejected" and not mock.requests
    assert not service.store.executions(result.workflow_id)


@pytest.mark.parametrize("field,value", [("title", "Changed title"), ("body", "Changed body"),
    ("github_repo", "unauthorized-repo"), ("github_owner", "other-owner"), ("execution_mode", "dry_run")])
def test_changed_payload_invalidates_approval(service, mock, incident, field, value):
    view = service.start(incident)
    plan = copy.deepcopy(view.state["plan"])
    plan["action"][field] = value
    service.graph.update_state(service.config(view.workflow_id), {"plan": plan})
    with pytest.raises(ConflictError, match="stale"):
        approve(service, view)
    assert not mock.requests


def test_unauthorized_destination_even_with_recomputed_hash(service, mock, incident):
    view = service.start(incident)
    plan = copy.deepcopy(view.state["plan"])
    plan["action"]["github_repo"] = "unauthorized-repo"
    digest = action_hash(plan["action"])
    service.graph.update_state(service.config(view.workflow_id), {"plan": plan, "action_hash": digest})
    with pytest.raises(ConflictError, match="destination"):
        service.decide(view.workflow_id, ApprovalDecision(decision="approved", action_hash=digest))
    assert not mock.requests


def test_forged_approval_direct_execution_is_rejected(service, mock, incident):
    with pytest.raises(ValueError, match="knowledge-index"):
        ExecutionService(service.store, None, service.settings, transport=httpx.MockTransport(mock))
    view = service.start(incident)
    state = copy.deepcopy(view.state)
    state["approval"] = ApprovalDecision(decision="approved", action_hash=view.pending_action_hash).model_dump()
    state["status"] = "running"
    with pytest.raises(ValueError, match="durable human"):
        service.executor.execute(state)
    assert not mock.requests


def test_policy_and_acceptable_verdict_cannot_bypass_execution(service, mock, incident):
    view = service.start(incident)
    state = copy.deepcopy(view.state)
    decision = ApprovalDecision(decision="approved", action_hash=view.pending_action_hash)
    service.store.authorize_execution(state, decision)
    state["approval"] = decision.model_dump()
    state["status"] = "running"
    state["review"]["mandatory_violations"] = ["Unresolved policy violation"]
    state["review"]["verdict"] = "acceptable"
    with pytest.raises(ValueError):
        service.executor.execute(state)
    assert not mock.requests


def test_concurrent_repeat_and_graph_replay_one_post(service, mock, incident):
    view = service.start(incident)
    def run():
        try:
            return approve(service, view).status
        except ConflictError:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: run(), range(2)))
    assert sorted(outcomes) == ["completed", "conflict"]
    done = service.get(view.workflow_id)
    assert service.executor.execute(done.state).status == "succeeded"
    # Actual graph replay from the prior approval boundary also consumes the durable outcome.
    service.graph.update_state(service.config(view.workflow_id), {"status": "running"}, as_node="approval")
    assert service.invoke(view.workflow_id, None).status == "completed"
    assert len(mock.posts) == 1


@pytest.mark.parametrize("code,category", [(401,"authentication"),(403,"permission_denied"),(404,"repository_unavailable"),(422,"validation")])
def test_confirmed_http_failures(settings, incident, code, category):
    handler = GitHubMock(status=code)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        done = approve(service, service.start(incident))
        assert done.status == "failed" and done.execution.status == "failed"
        assert done.execution.failure_category == category
        assert done.execution.http_status == code
        assert len(handler.posts) == 1
        assert service.executor.execute(done.state).status == "failed"
        assert len(handler.posts) == 1
    finally:
        service.close()


@pytest.mark.parametrize("code,headers", [(429,{"Retry-After":"60"}), (403,{"x-ratelimit-remaining":"0","x-ratelimit-reset":"9999999999"})])
def test_rate_limit_no_blind_retry(settings, incident, code, headers):
    handler = GitHubMock(status=code, headers=headers)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        done = approve(service, service.start(incident))
        assert done.execution.failure_category == "rate_limited"
        assert len(handler.posts) == 1
        second = approve(service, service.start(incident))
        assert second.execution.failure_category == "rate_limited" and len(handler.posts) == 1
    finally:
        service.close()


def test_timeout_reconciles_created_issue_without_post(settings, incident):
    handler = GitHubMock(timeout=True)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        done = approve(service, service.start(incident))
        assert done.status == "reconciliation_required" and done.execution.status == "unknown"
        result = service.reconcile(done.workflow_id)
        assert result.status == "completed" and result.execution.issue_id == 1234
        assert len(handler.posts) == 1 and len(handler.requests) == 2
        assert result.execution_attempts[-1]["operation"] == "reconcile_read"
    finally:
        service.close()


def test_uncertain_outcome_never_reposts(settings, incident):
    handler = GitHubMock(status=503)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        done = approve(service, service.start(incident))
        assert done.execution.status == "unknown"
        for _ in range(2):
            done = service.reconcile(done.workflow_id)
            assert done.status == "reconciliation_required" and done.execution.operator_review_required
        assert len(handler.posts) == 1
    finally:
        service.close()


def test_local_confirmation_failure_reconciles(settings, incident, monkeypatch):
    handler = GitHubMock()
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    finish = service.store.finish_execution
    def fail_success(workflow_id, result):
        if result.status == "succeeded":
            raise sqlite3.OperationalError("Synthetic local commit failure")
        return finish(workflow_id, result)
    monkeypatch.setattr(service.store, "finish_execution", fail_success)
    try:
        view = approve(service, service.start(incident))
        assert view.status == "reconciliation_required"
        assert service.store.execution(view.workflow_id)["status"] == "in_flight"
        monkeypatch.setattr(service.store, "finish_execution", finish)
        assert service.reconcile(view.workflow_id).execution.status == "succeeded"
        assert len(handler.posts) == 1
    finally:
        service.close()


@pytest.mark.parametrize("completed", [False, True])
def test_restart_inflight_or_completed(settings, incident, completed):
    handler = GitHubMock(timeout=not completed)
    first = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    view = approve(first, first.start(incident))
    if not completed:
        # Simulate restart between sending and checkpointing confirmation.
        first.store.finish_execution(view.workflow_id, ExecutionResult(action_id=view.execution.action_id, mode="github", status="in_flight"))
    first.close()
    second = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        restored = second.get(view.workflow_id)
        assert restored.execution.status == ("succeeded" if completed else "in_flight")
        result = second.reconcile(view.workflow_id)
        assert result.execution.status == "succeeded" and len(handler.posts) == 1
    finally:
        second.close()


def test_read_retry_is_bounded_and_safe(settings, incident):
    settings.github_read_retries = 1
    handler = GitHubMock(timeout=True, read_failures=1)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    service.executor.github.sleep = lambda _: None
    try:
        view = approve(service, service.start(incident))
        assert service.reconcile(view.workflow_id).execution.status == "succeeded"
        assert len(handler.posts) == 1
        assert len([r for r in handler.requests if r[0] == "GET"]) == 2
    finally:
        service.close()


def test_missing_configuration_is_explicit():
    with pytest.raises(ValidationError, match="GitHub mode requires"):
        Settings(app_auth_token=SecretStr(secrets.token_urlsafe(32)), execution_mode="github", github_token=None, github_owner=None, github_repo=None)


def test_mode_change_requires_fresh_approval(service, mock, incident):
    view = service.start(incident)
    service.settings.execution_mode = "dry_run"
    with pytest.raises(ConflictError, match="mode changed"):
        approve(service, view)
    assert not mock.requests


def test_dry_run_cannot_execute_github_payload(service, mock, incident):
    view = service.start(incident)
    done = approve(service, view)
    with pytest.raises(ValueError, match="mode"):
        DryRunExecutor(service.store, service.knowledge).execute(done.state)
    assert len(mock.posts) == 1


def test_http_api_mocked_github_end_to_end(settings, incident):
    """HTTP/ASGI smoke with the real adapter and injected provider transport."""
    handler = GitHubMock(timeout=True)
    app = create_app(settings, github_transport=httpx.MockTransport(handler))
    headers = {"Authorization": "Bearer " + settings.app_auth_token.get_secret_value()}
    with TestClient(app) as client:
        assert client.get("/health").json()["execution_mode"] == "github"
        response = client.post("/workflows", json=incident.model_dump(), headers=headers)
        assert response.status_code == 201 and not handler.requests
        view = response.json()
        workflow_id = view["workflow_id"]
        assert client.post(f"/workflows/{workflow_id}/reconcile").status_code == 401
        approved = client.post(f"/workflows/{workflow_id}/decision", headers=headers,
            json={"decision":"approved","action_hash":view["pending_action_hash"]})
        assert approved.status_code == 200 and approved.json()["status"] == "reconciliation_required"
        recovered = client.post(f"/workflows/{workflow_id}/reconcile", headers=headers)
        assert recovered.status_code == 200 and recovered.json()["execution"]["issue_number"] == 42
        assert client.get(f"/workflows/{workflow_id}", headers=headers).json()["execution"]["status"] == "succeeded"
        assert len(handler.posts) == 1


def test_additive_ledger_migration_preserves_legacy_row(tmp_path):
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE executions(action_id TEXT PRIMARY KEY,workflow_id TEXT UNIQUE,action_hash TEXT,action TEXT,result TEXT,created_at TEXT)")
    result = ExecutionResult(action_id="old-action").model_dump_json()
    connection.execute("INSERT INTO executions VALUES(?,?,?,?,?,?)", ("old-action","old-workflow","old-hash","{}",result,"2026-12-01"))
    connection.commit()
    connection.close()
    store = Store(path)
    try:
        assert store.execution("old-workflow")["result"] == result
        assert store.execution("old-workflow")["status"] == "legacy"
    finally:
        store.close()


def test_invalid_success_response_is_uncertain(settings, incident):
    def handler(request):
        return httpx.Response(201, json={"id":1,"number":1,"title":"unexpected", "body":"unexpected",
                                        "html_url":"https://untrusted.invalid/issues/1"})
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        done = approve(service, service.start(incident))
        assert done.status == "reconciliation_required" and done.execution.failure_category == "response_mismatch"
        assert done.execution.issue_url is None
    finally:
        service.close()


def test_duplicate_markers_remain_uncertain(settings, incident):
    handler = GitHubMock(timeout=True)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        view = approve(service, service.start(incident))
        duplicate = dict(handler.issues[0], id=5678, number=43,
                         html_url="https://github.com/northstar-demo/opspilot-incidents/issues/43")
        handler.issues.append(duplicate)
        result = service.reconcile(view.workflow_id)
        assert result.execution.status == "unknown" and result.execution.failure_category == "duplicate_markers"
        assert len(handler.posts) == 1
    finally:
        service.close()


def test_bounded_reconciliation_cannot_prove_absence(settings, incident):
    settings.github_reconcile_max_pages = 1
    handler = GitHubMock(timeout=True)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        view = approve(service, service.start(incident))
        handler.issues = [{"id":i+1,"body":"unrelated"} for i in range(100)]
        result = service.reconcile(view.workflow_id)
        assert result.execution.failure_category == "reconciliation_page_limit"
        assert result.execution.status == "unknown" and len(handler.posts) == 1
    finally:
        service.close()


def test_read_rate_limit_preserves_cooldown_and_no_retry(settings, incident):
    settings.github_read_retries = 2
    handler = GitHubMock(timeout=True)
    def transport(request):
        if request.method == "GET":
            handler.requests.append(("GET", str(request.url), None))
            return httpx.Response(429, headers={"Retry-After":"60"})
        return handler(request)
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(transport))
    try:
        view = approve(service, service.start(incident))
        result = service.reconcile(view.workflow_id)
        assert result.execution.failure_category == "rate_limited"
        service.reconcile(view.workflow_id)
        assert len([r for r in handler.requests if r[0] == "GET"]) == 1
        assert len(handler.posts) == 1
    finally:
        service.close()


def test_provider_secrets_are_not_copied_to_results_or_logs(settings, incident, caplog):
    def handler(request):
        return httpx.Response(401, json={"message": settings.github_token.get_secret_value()})
    service = WorkflowService(settings.opspilot_data_dir, DeterministicAgents(), settings=settings, github_transport=httpx.MockTransport(handler))
    try:
        result = approve(service, service.start(incident))
        observable = result.model_dump_json() + caplog.text
        if settings.github_token.get_secret_value() in observable:
            pytest.fail("Credential found in observable output")
        assert result.execution.failure_category == "authentication"
    finally:
        service.close()
