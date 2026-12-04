import sqlite3
import threading
from time import perf_counter
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from opspilot.schemas import ActivityEvent, ApprovalDecision, ExecutionResult, IncidentRequest, ProposedAction, WorkflowView, action_hash
from opspilot.services.execution import ExecutionService
from opspilot.services.persistence import Store
from opspilot.workflow.nodes import Nodes
from opspilot.workflow.state import WorkflowState
from opspilot.config import Settings
from opspilot.knowledge.embeddings import provider_for
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.knowledge.grounding import execution_gate

# Serialize all graph reads/writes across service instances in ONE process.
# Uvicorn MUST use one worker. SQLite ledger constraints provide additional replay protection.
PROCESS_LOCK = threading.RLock()


class ConflictError(ValueError):
    pass


def build_graph(checkpointer, agents, store, knowledge, settings, executor):
    nodes = Nodes(agents, store, executor, knowledge, settings)
    graph = StateGraph(WorkflowState)
    for name, fn in [("intake", nodes.intake), ("planning", nodes.planning), ("reviewing", nodes.reviewing),
                     ("knowledge_query", nodes.knowledge_query), ("retrieval", nodes.retrieve), ("evidence_assessment", nodes.assess),
                     ("prepare_approval", nodes.prepare_approval), ("execute", nodes.execute), ("reporting", nodes.reporting)]:
        graph.add_node(name, nodes.tracked(name, fn))
    graph.add_node("approval", nodes.approval)
    graph.add_node("clarification", nodes.clarification_interrupt)
    graph.add_edge(START, "intake")
    graph.add_conditional_edges("intake",lambda s:"reporting" if s["status"]=="blocked" else "clarification" if s.get("clarification") else "knowledge_query",["reporting","clarification","knowledge_query"])
    graph.add_conditional_edges("clarification",lambda s:"reporting" if s["status"]=="blocked" else "intake",["reporting","intake"])
    graph.add_edge("knowledge_query", "retrieval")
    graph.add_edge("retrieval", "evidence_assessment")
    graph.add_conditional_edges("evidence_assessment", lambda s: "reporting" if s["status"] == "blocked" else (
        "planning" if s["assessment"]["sufficient"] else "knowledge_query"), ["reporting", "planning", "knowledge_query"])
    graph.add_edge("planning", "reviewing")
    graph.add_conditional_edges("reviewing", lambda s: "reporting" if s["status"] == "blocked" else (
        "planning" if s["review"]["verdict"] == "revise" else "prepare_approval"),
        ["reporting", "planning", "prepare_approval"])
    graph.add_edge("prepare_approval", "approval")
    graph.add_conditional_edges("approval",lambda s:"execute" if s["approval"].get("decision")=="approved" else "reporting" if s["approval"].get("decision")=="rejected" else s["revision_route"],
        ["execute","reporting","intake","knowledge_query","planning"])
    graph.add_edge("execute", "reporting")
    graph.add_edge("reporting", END)
    return graph.compile(checkpointer=checkpointer)


class WorkflowService:
    def __init__(self, directory, agents, knowledge=None, settings=None, github_transport=None):
        directory.mkdir(parents=True, exist_ok=True)
        self.agents = agents
        self.settings = settings or Settings(app_auth_token="internal-service-not-api", opspilot_mode=agents.mode,
                                             opspilot_data_dir=directory)
        self.knowledge = knowledge or KnowledgeIndex(self.settings.opspilot_index_dir or directory / "knowledge", provider_for(self.settings))
        self.store = Store(directory / "application.db")
        self.executor = ExecutionService(self.store, self.knowledge, self.settings, transport=github_transport)
        self.connection = sqlite3.connect(str(directory / "checkpoints.db"), check_same_thread=False, timeout=30)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = build_graph(self.checkpointer, agents, self.store, self.knowledge, self.settings, self.executor)

    def config(self, workflow_id):
        return {"configurable": {"thread_id": workflow_id}, "recursion_limit": 40}

    def invoke(self, workflow_id, value):
        with PROCESS_LOCK:
            return self._invoke(workflow_id,value)

    def _invoke(self, workflow_id, value):
        started = perf_counter()
        self.store.event(ActivityEvent(workflow_id=workflow_id, node="workflow", status="started"))
        try:
            self.graph.invoke(value, self.config(workflow_id))
            self.store.mark_failed(workflow_id, False)
        except Exception as exc:
            self.store.mark_failed(workflow_id)
            self.store.patch_projection(workflow_id, {"failure_category": type(exc).__name__})
            self.store.event(ActivityEvent(workflow_id=workflow_id, node="workflow", status="failed", detail=type(exc).__name__))
        view = self._get_checkpoint(workflow_id)
        if view.status in {"awaiting_approval","awaiting_clarification"}:
            self.store.event(ActivityEvent(workflow_id=workflow_id, node="clarification" if view.status=="awaiting_clarification" else "approval", status="interrupted"))
        self.store.event(ActivityEvent(workflow_id=workflow_id, node="workflow", status=view.status.value,
                                       duration_ms=(perf_counter() - started) * 1000))
        job=self.store.job(workflow_id)
        if job and not getattr(self, '_runner_local', threading.local()).__dict__.get('active',False):
            self.store.set_job(job['id'],'paused' if view.status in {'awaiting_approval','awaiting_clarification'} else 'completed' if view.status in {'completed','rejected'} else 'interrupted' if view.status=='reconciliation_required' else view.status.value,
                (self.store.projection(workflow_id) or {}).get('failure_category') if view.status=='failed' else None)
        return self._get_checkpoint(workflow_id)

    def start(self, request: IncidentRequest):
        with PROCESS_LOCK:
            workflow_id = str(uuid4())
            self.store.create(workflow_id, self.agents.mode)
            return self.invoke(workflow_id, self.initial_state(workflow_id, request))

    def initial_state(self, workflow_id, request):
        return {"workflow_id": workflow_id, "request": request.model_dump(), "agent_model": getattr(self.agents,"model_id",None), "agent_provider":getattr(self.agents,"provider",self.agents.mode),
                "schema_version": 3, "execution_mode": self.settings.execution_mode,
                "status": "running", "revisions": 0, "revision_history": [], "evidence": [],
                "retrieval_round": 0, "retrieval_history": []}

    def get(self, workflow_id):
        job=self.store.job(workflow_id)
        if job and job['status'] in {'queued','running','interrupted'} and not getattr(self, '_runner_local', threading.local()).__dict__.get('active',False):
            return self.projected(workflow_id)
        if not PROCESS_LOCK.acquire(blocking=False):
            return self.projected(workflow_id)
        try:
            return self._get_checkpoint(workflow_id)
        finally:
            PROCESS_LOCK.release()

    def _get_checkpoint(self, workflow_id):
        with PROCESS_LOCK:
            row = self.store.row(workflow_id)
            if row is None:
                raise KeyError(workflow_id)
            snapshot = self.graph.get_state(self.config(workflow_id))
            state = dict(snapshot.values)
            paused = any(task.interrupts for task in snapshot.tasks)
            status = "failed" if row["failed"] else (state.get("status","awaiting_approval") if paused else state.get("status", "running"))
            ledger = self.store.execution(workflow_id)
            result = ExecutionResult.model_validate_json(ledger["result"]) if ledger else None
            if ledger and ledger["status"] in {"unknown", "in_flight"}:
                status = "reconciliation_required"
            execution_mode = state.get("plan", {}).get("action", {}).get("execution_mode", state.get("execution_mode", "dry_run"))
            self.store.patch_projection(workflow_id, state)
            return WorkflowView(workflow_id=workflow_id, mode=row["mode"], execution_mode=execution_mode,
                                status=status, state=state, execution=result, execution_attempts=self.store.attempts(workflow_id),
                                events=self.store.events(workflow_id), pending_action_hash=state.get("action_hash") if paused and status=="awaiting_approval" else None,
                                active_interrupt=self.interrupt_view(state,status),
                                job=self.public_job(workflow_id), recovery=self.recovery_info(workflow_id))

    def list(self):
        return [self.get(row["id"]) for row in self.store.rows()]

    def decide(self, workflow_id, decision: ApprovalDecision):
        with PROCESS_LOCK:
            self.check_pending_job(workflow_id)
            view = self.get(workflow_id)
            if view.state.get("schema_version") != 3:
                raise ConflictError("Legacy checkpoint is read-only; start a new Milestone 2B workflow")
            if view.mode != self.agents.mode:
                raise ConflictError("Workflow mode differs from active agents")
            if view.status != "awaiting_approval":
                raise ConflictError("Workflow is not awaiting approval")
            self.validate_generation(view.state,decision)
            if self.store.execution(workflow_id):raise ConflictError("Execution intent already exists; revision/approval cannot reopen it")
            if decision.decision=='request_changes' and (not view.state.get('interactive') or not decision.feedback or view.state.get('human_revisions',0)>=self.settings.human_revision_limit):
                raise ConflictError("Structured feedback required or human revision limit reached")
            digest = action_hash(view.state["plan"]["action"])
            if decision.action_hash != digest or digest != view.state["action_hash"]:
                raise ConflictError("Invalid or stale action hash")
            if view.state["review"]["verdict"] != "acceptable":
                raise ConflictError("Acceptable review required")
            try:
                execution_gate(view.state)
                self.knowledge.verify_snapshot(view.state)
                current = self.knowledge.status()
                if not current["ready"] or current["fingerprint"] != view.state["index_fingerprint"] or current["embedding_provider"] != view.state["index_identity"]:
                    raise ValueError("Knowledge index changed; fresh workflow and approval required")
                action = ProposedAction.model_validate(view.state["plan"]["action"])
                if action.execution_mode != self.settings.execution_mode:
                    raise ValueError("Execution mode changed; fresh workflow required")
                if self.executor.github:
                    self.executor.github.validate_action(action)
                if decision.decision == "approved":
                    self.store.authorize_execution(view.state, decision)
            except ValueError as exc:
                raise ConflictError(str(exc))
            job=self.store.job(workflow_id)
            if job:self.store.set_job(job["id"],"running")
            self.store.event(ActivityEvent(workflow_id=workflow_id, node="approval", status=decision.decision))
            return self.invoke(workflow_id, Command(resume=decision.model_dump()))

    def reconcile(self, workflow_id):
        with PROCESS_LOCK:
            self.check_pending_job(workflow_id)
            self.get(workflow_id)
            try:
                result = self.executor.reconcile(workflow_id)
            except ValueError as exc:
                raise ConflictError(str(exc))
            # Checkpoint reporting only: this endpoint never schedules execute or sends a POST.
            self.graph.update_state(self.config(workflow_id), {"result": result.model_dump()}, as_node="execute")
            return self.invoke(workflow_id, None)

    def close(self):
        with PROCESS_LOCK:
            self.executor.close()
            self.connection.close()
            self.store.close()
            self.knowledge.close()

    def public_job(self, workflow_id):
        job = self.store.job(workflow_id)
        return {k:job[k] for k in ("id","kind","status","created_at","updated_at","failure","retries","reason")} if job else None

    def check_pending_job(self, workflow_id):
        job=self.store.job(workflow_id)
        if job and job['status'] in {'queued','running'} and not getattr(self, '_runner_local', threading.local()).__dict__.get('active',False):
            raise ConflictError("Workflow already has a pending execution job")

    def recovery_info(self, workflow_id):
        from opspilot.services.runner import REASONING, RECOVERABLE
        job=self.store.job(workflow_id)
        state=self.store.projection(workflow_id) or {}
        ledger=self.store.execution(workflow_id)
        eligible=bool(job and job['status'] in {'failed','interrupted'} and not ledger and
            (job['failure'] in RECOVERABLE or job['failure']=='ProcessInterrupted') and
            state.get('failure_node') in REASONING and
            job['retries'] < self.settings.runner_recovery_limit)
        return {'eligible':eligible,'attempts':job['retries'] if job else 0,'limit':self.settings.runner_recovery_limit,
                'reason':job['failure'] if job else None}

    def projected(self, workflow_id, include_events=True):
        row=self.store.row(workflow_id)
        if row is None:raise KeyError(workflow_id)
        state=self.store.projection(workflow_id) or {}
        job=self.store.job(workflow_id)
        status=state.get('status','running')
        if job and job['status'] in {'queued','running','failed','interrupted'}:status=job['status']
        ledger=self.store.execution(workflow_id)
        result=ExecutionResult.model_validate_json(ledger['result']) if ledger else None
        if ledger and ledger['status'] in {'unknown','in_flight'}:status='reconciliation_required'
        return WorkflowView(workflow_id=workflow_id,mode=row['mode'],execution_mode=state.get('execution_mode','dry_run'),
            status=status,state=state,events=self.store.events(workflow_id) if include_events else [],execution=result,
            execution_attempts=self.store.attempts(workflow_id),pending_action_hash=state.get('action_hash') if status=='awaiting_approval' else None,
            job=self.public_job(workflow_id),recovery=self.recovery_info(workflow_id),active_interrupt=self.interrupt_view(state,status))

    def validate_generation(self,state,decision):
        generation=state.get('decision_generation',0)
        if decision.workflow_id not in {None,state['workflow_id']} or (decision.generation is not None and decision.generation!=generation):
            raise ConflictError('Stale workflow/decision generation')
        if generation>0 and (decision.generation!=generation or decision.workflow_id!=state['workflow_id']):
            raise ConflictError('Revised actions require explicit current workflow and generation')

    def interrupt_view(self,state,status):
        if status=='awaiting_clarification':return {'kind':'clarification',**(state.get('clarification') or {}),'available_decisions':['answer']}
        if status=='awaiting_approval':return {'kind':'approval','generation':state.get('decision_generation',0),'action_hash':state.get('action_hash'),
            'available_decisions':['approved','rejected']+(['request_changes'] if state.get('interactive') and state.get('human_revisions',0)<self.settings.human_revision_limit else [])}
        return None
