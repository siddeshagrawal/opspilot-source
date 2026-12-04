import threading
import time
from typing import Protocol

from opspilot.config import Settings
from opspilot.schemas import ActivityEvent, ApprovalDecision, ExecutionPlan, ExecutionResult, ProposedAction, RiskReview, action_hash
from opspilot.services.github import GitHubAdapter, GitHubFailure

EXECUTION_LOCK = threading.RLock()


class Executor(Protocol):
    def execute(self, state: dict): ...


class ExecutionService:
    def __init__(self, store, knowledge, settings, transport=None):
        if settings.execution_mode == "github" and knowledge is None:
            raise ValueError("GitHub execution requires a live knowledge-index integrity boundary")
        self.store, self.knowledge, self.settings = store, knowledge, settings
        self.github = GitHubAdapter(settings, transport=transport) if settings.execution_mode == "github" else None

    def event(self, action, status, **metadata):
        self.store.event(ActivityEvent(workflow_id=action.workflow_id, node="external_execution", status=status,
            duration_ms=metadata.get("duration_ms"),
            metadata={"action_id": action.action_id, "mode": action.execution_mode, **metadata}))

    def validate(self, state):
        from opspilot.knowledge.grounding import execution_gate
        execution_gate(state)
        if self.knowledge is not None:
            self.knowledge.verify_snapshot(state)
        else:
            existing = self.store.execution(state["workflow_id"])
            if existing is None or existing["status"] not in {"simulated", "succeeded", "failed"}:
                raise ValueError("Knowledge index required for a new execution")
        action = ExecutionPlan.model_validate(state["plan"]).action
        approval = ApprovalDecision.model_validate(state["approval"])
        if RiskReview.model_validate(state["review"]).verdict != "acceptable" or approval.decision != "approved":
            raise ValueError("Acceptable review and explicit approval required")
        if state.get("status") not in {"running", "completed", "reconciliation_required", "failed"}:
            raise ValueError("Workflow is not executable")
        digest = action_hash(action)
        if approval.action_hash != digest or state["action_hash"] != digest:
            raise ValueError("Approval does not match exact action")
        if not action.action_id or action.workflow_id != state["workflow_id"] or action.execution_mode != self.settings.execution_mode:
            raise ValueError("Execution mode or correlation mismatch")
        if self.github:
            self.github.validate_action(action)
        elif action.github_owner is not None or action.github_repo is not None:
            raise ValueError("Dry-run action cannot target a GitHub repository")
        self.store.verify_authorization(state)
        return action, digest

    def execute(self, state):
        with EXECUTION_LOCK:
            action, digest = self.validate(state)
            row = self.store.prepare_execution(action, digest)
            if row["status"] in {"succeeded", "simulated", "failed"}:
                return ExecutionResult.model_validate_json(row["result"])
            if action.execution_mode == "dry_run":
                result = ExecutionResult(action_id=action.action_id)
                self.store.finish_execution(action.workflow_id, result)
                self.event(action, "simulated")
                return result
            if row["status"] in {"in_flight", "unknown"}:
                return self._reconcile(action)
            self.event(action, "prepared")
            destination = f"{action.github_owner}/{action.github_repo}"
            if self.store.cooldown(destination) > time.time():
                return self._failure(action, GitHubFailure("rate_limited"))
            self.store.finish_execution(action.workflow_id, ExecutionResult(action_id=action.action_id, mode="github", status="in_flight",
                message="GitHub request may be in flight; reconcile before any further action.", operator_review_required=True))
            attempt_id = self.store.start_attempt(action, "create_issue")
            self.event(action, "request_attempt")
            started = time.perf_counter()
            try:
                issue = self.github.create(action)
            except GitHubFailure as failure:
                duration = (time.perf_counter()-started)*1000
                self.store.finish_attempt(attempt_id, duration, failure.status, failure)
                self.event(action, "response_received", duration_ms=duration, http_status=failure.status, failure_category=failure.category)
                return self._failure(action, failure)
            try:
                duration = (time.perf_counter()-started)*1000
                self.store.finish_attempt(attempt_id, duration, 201)
                self.event(action, "response_received", duration_ms=duration, http_status=201)
                return self._success(action, issue)
            except Exception:
                return ExecutionResult(action_id=action.action_id, mode="github", status="unknown",
                    message="GitHub response received but local confirmation could not be committed; reconciliation required.",
                    failure_category="local_confirmation_failure", operator_review_required=True)

    def _success(self, action, issue, http_status=201):
        result = ExecutionResult(action_id=action.action_id, mode="github", status="succeeded", http_status=http_status,
            message="GitHub incident coordination issue confirmed. No infrastructure remediation was performed.",
            issue_id=issue.id, issue_number=issue.number, issue_url=issue.html_url)
        self.store.finish_execution(action.workflow_id, result)
        self.event(action, "succeeded", issue_id=issue.id, issue_url=issue.html_url)
        return result

    def _failure(self, action, failure, reconciliation=False):
        if failure.retry_after is not None:
            self.store.set_cooldown(f"{action.github_owner}/{action.github_repo}", time.time()+failure.retry_after)
        unknown = reconciliation or failure.ambiguous
        result = ExecutionResult(action_id=action.action_id, mode="github", status="unknown" if unknown else "failed",
            message="External outcome uncertain; operator review/reconciliation required. No automatic repeat POST." if unknown else
                    "GitHub issue creation failed; no automatic repeat POST.",
            failure_category=failure.category, http_status=failure.status, operator_review_required=unknown)
        self.store.finish_execution(action.workflow_id, result)
        self.event(action, result.status, failure_category=failure.category, http_status=failure.status)
        return result

    def _reconcile(self, action):
        self.github.validate_action(action)
        if self.store.cooldown(f"{action.github_owner}/{action.github_repo}") > time.time():
            return self._failure(action, GitHubFailure("rate_limited"), reconciliation=True)
        self.event(action, "reconciliation_started")

        def observe(status, duration, failure, attempt_id=None):
            if duration is None:
                attempt_id = self.store.start_attempt(action, "reconcile_read")
                self.event(action, "reconciliation_request_attempt")
                return attempt_id
            self.store.finish_attempt(attempt_id, duration, status, failure)
            self.event(action, "reconciliation_response", http_status=status, duration_ms=duration,
                       failure_category=failure.category if failure else None)
        try:
            issue = self.github.reconcile(action, observe)
            return self._success(action, issue, http_status=200)
        except GitHubFailure as failure:
            return self._failure(action, failure, reconciliation=True)

    def reconcile(self, workflow_id):
        """Only provider reads: records an observation, never creates an issue."""
        with EXECUTION_LOCK:
            row = self.store.execution(workflow_id)
            if row is None or row["mode"] != "github" or self.github is None:
                raise ValueError("No GitHub execution to reconcile")
            action = ProposedAction.model_validate_json(row["action"])
            self.github.validate_action(action)
            if row["status"] in {"succeeded", "failed"}:
                return ExecutionResult.model_validate_json(row["result"])
            if row["status"] == "prepared":
                raise ValueError("Intent was not dispatched; reconciliation never authorizes a POST")
            return self._reconcile(action)

    def close(self):
        if self.github:
            self.github.close()


class DryRunExecutor(ExecutionService):
    """Explicit compatibility wrapper. Cannot execute github-mode payloads."""
    def __init__(self, store, knowledge=None):
        super().__init__(store, knowledge, Settings(app_auth_token="internal-not-served", execution_mode="dry_run"))
