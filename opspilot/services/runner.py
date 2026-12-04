"""One durable serial runner per application process. Never retries reasoning automatically."""
import json
import sqlite3
import threading
from uuid import uuid4

from opspilot.schemas import ActivityEvent, IncidentRequest, ApprovalDecision, ClarificationResponse
from langgraph.types import Command
from opspilot.workflow.graph import PROCESS_LOCK, ConflictError

REASONING = {"intake", "knowledge_query", "retrieval", "evidence_assessment", "planning", "reviewing"}
RECOVERABLE = {"ProviderUnavailableError", "ProviderTimeoutError", "ProviderRateLimitError", "ShutdownRequested"}


class DurableRunner:
    def __init__(self, service):
        self.service = service
        self.stop_event = threading.Event()
        service.store.shutdown_event=self.stop_event
        self.wake = threading.Event()
        self.accept_lock = threading.Lock()
        self.thread = None
        self.lease = None
        service._runner_local = threading.local()

    def start(self):
        # OS-held lease prevents a second backend process from recovering another live runner.
        from pathlib import Path
        self.lease=open(Path(self.service.store.path).parent/'runner.lock','a+b')
        self.lease.seek(0);self.lease.write(b'1');self.lease.flush();self.lease.seek(0)
        try:
            import os
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.lease.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.lease.close();self.lease=None
            raise RuntimeError('Data directory already has an active runner; use one backend process') from None
        # Startup owns the service before requests are admitted.
        for job in self.service.store.interrupted_jobs():
            identifier=job['workflow_id']
            snapshot=self.service.graph.get_state(self.service.config(identifier))
            if not snapshot.values and job['kind']=='start':
                self.service.store.set_job(job['id'],'queued')
                continue
            if len(snapshot.next)==1 and snapshot.next[0] in REASONING:
                self.service.store.patch_projection(identifier,{"failure_node":snapshot.next[0]})
            ledger=self.service.store.execution(identifier)
            if any(t.interrupts for t in snapshot.tasks):
                self.service.store.mark_failed(identifier,False)
                pending=json.loads(job['payload'])
                matching=(job['kind']=='clarification' and pending.get('clarification_id')==(snapshot.values.get('clarification') or {}).get('clarification_id')) or (job['kind']=='decision' and pending.get('generation',0)==snapshot.values.get('decision_generation',0) and pending.get('action_hash')==snapshot.values.get('action_hash'))
                if matching and not ledger:
                    self.service.store.set_job(job['id'],'queued')
                    continue
            if ledger and ledger['status'] in {'succeeded','simulated','failed'}:
                # Recover reporting from a committed outcome without replaying execute.
                self.service.graph.update_state(self.service.config(identifier),{'result':json.loads(ledger['result'])},as_node='execute')
                self.service.invoke(identifier,None)
            view = self.service._get_checkpoint(identifier)
            status = 'paused' if view.status in {'awaiting_approval','awaiting_clarification'} else (
                'completed' if view.status in {'completed','rejected'} else 'blocked' if view.status=='blocked' else 'failed' if ledger and view.status=='failed' else 'interrupted')
            self.service.store.set_job(job['id'], status, 'ProcessInterrupted' if status=='interrupted' else None)
            self.service.store.event(ActivityEvent(workflow_id=job['workflow_id'],node='runner',status=status,
                detail='Restart inspection; no automatic external write or reasoning retry'))
        self.thread = threading.Thread(target=self.run, name='opspilot-serial-runner', daemon=False)
        self.thread.start()

    def submit(self, request: IncidentRequest, key: str):
        identifier = str(uuid4())
        initial = self.service.initial_state(identifier,request)
        initial.update(status='queued',interactive=True,evidence_intelligence=True,original_request=request.model_dump(),decision_generation=0,clarification_history=[],human_revision_history=[],approval_history=[],human_revisions=0,clarification_round=0)
        try:
            job=self.service.store.enqueue(identifier,'start',request.model_dump(),submission_key=key,
                initial=initial,mode=self.service.agents.mode)
        except (ValueError,sqlite3.IntegrityError):
            raise ConflictError('Submission key already belongs to a different request') from None
        self.wake.set()
        return self.service.projected(job['workflow_id'])

    def retry(self, workflow_id, reason):
        # Nonblocking acceptance; claim-time validation checks checkpoint truth under PROCESS_LOCK.
        with self.accept_lock:
            view=self.service.projected(workflow_id)
            if not view.recovery['eligible']:
                raise ConflictError('No safely recoverable reasoning failure or recovery limit reached; inspect outcome or start a fresh workflow')
            try:self.service.store.enqueue(workflow_id,'retry',{},reason=reason)
            except sqlite3.IntegrityError:raise ConflictError('Recovery already queued') from None
        self.wake.set()
        return self.service.projected(workflow_id)

    def run(self):
        while not self.stop_event.is_set():
            job=self.service.store.claim()
            if not job:
                self.wake.wait(.2);self.wake.clear();continue
            self.service._runner_local.active=True
            try:
                with PROCESS_LOCK:
                    identifier=job['workflow_id']
                    self.service.store.event(ActivityEvent(workflow_id=identifier,node='runner',status='running',
                        metadata={'job_id':job['id'],'kind':job['kind'],'recovery_attempt':job['retries']}))
                    if job['kind']=='start':
                        state=self.service.store.projection(identifier) or self.service.initial_state(identifier,IncidentRequest.model_validate(json.loads(job['payload'])))
                        state['status']='running'
                        view=self.service.invoke(identifier,state)
                    elif job['kind']=='decision':
                        view=self.service.decide(identifier,ApprovalDecision.model_validate(json.loads(job['payload'])))
                    elif job['kind']=='clarification':
                        payload=ClarificationResponse.model_validate(json.loads(job['payload']))
                        self.validate_clarification(identifier,payload)
                        view=self.service.invoke(identifier,Command(resume=payload.model_dump()))
                    else:
                        snapshot=self.service.graph.get_state(self.service.config(identifier))
                        if (not snapshot.next or not set(snapshot.next).issubset(REASONING) or
                                any(t.interrupts for t in snapshot.tasks) or self.service.store.execution(identifier) or
                                snapshot.values.get('schema_version')!=3 or
                                self.service.store.row(identifier)['mode']!=self.service.agents.mode):
                            raise ConflictError('Checkpoint cannot safely resume reasoning; start a fresh workflow')
                        # Do not mix live provider/model identities within one recovered workflow.
                        previous=self.service.store.projection(identifier) or {}
                        identity=getattr(self.service.agents,'model_id',None)
                        if previous.get('agent_model') not in {None,identity} or previous.get('agent_provider') not in {None,getattr(self.service.agents,'provider',self.service.agents.mode)} or snapshot.values.get('execution_mode')!=self.service.settings.execution_mode:
                            raise ConflictError('Model changed; start a fresh workflow')
                        if snapshot.values.get("index_identity"):self.service.knowledge.verify_snapshot(snapshot.values)
                        view=self.service.invoke(identifier,None)
                    state='paused' if view.status in {'awaiting_approval','awaiting_clarification'} else ('completed' if view.status=='rejected' else 'interrupted' if view.status=='reconciliation_required' else view.status.value)
                    failure=(self.service.store.projection(identifier) or {}).get('failure_category') if state=='failed' else None
                    self.service.store.set_job(job['id'],state,failure)
            except Exception as exc:
                self.service.store.mark_failed(job['workflow_id'])
                self.service.store.patch_projection(job['workflow_id'],{'failure_category':type(exc).__name__})
                self.service.store.set_job(job['id'],'failed',type(exc).__name__)
                self.service.store.event(ActivityEvent(workflow_id=job['workflow_id'],node='runner',status='failed',detail=type(exc).__name__))
            finally:
                self.service._runner_local.active=False

    def close(self):
        self.stop_event.set();self.wake.set()
        # In-flight calls have configured timeouts. Finish checkpoint work before closing SQLite.
        if self.thread:self.thread.join()
        if self.lease:self.lease.close();self.lease=None

    def validate_clarification(self,identifier,response):
        view=self.service._get_checkpoint(identifier)
        request=view.state.get('clarification') or {}
        if view.status!='awaiting_clarification' or response.workflow_id!=identifier or response.clarification_id!=request.get('clarification_id'):
            raise ConflictError('Stale clarification')
        allowed={q['question_id'] for q in request.get('questions',[])}
        if (set(response.answers)|set(response.unavailable))-allowed or set(response.answers)&set(response.unavailable):raise ConflictError('Invalid answer IDs')
        if any(not v.strip() or len(v)>1200 for v in response.answers.values()) or len(response.answers.get('service',''))>200:raise ConflictError('Invalid answer length')
        if any(q['required'] and q['question_id'] not in response.answers and q['question_id'] not in response.unavailable for q in request['questions']):raise ConflictError('Answer required or explicitly mark unavailable')
        if self.service.store.execution(identifier):raise ConflictError('Execution cannot reopen clarification')

    def interact(self,identifier,kind,payload):
        # No graph mutation or network calls during acceptance. The serial runner revalidates truth.
        with self.accept_lock:
            view=self.service.projected(identifier)
            job=self.service.store.job(identifier)
            if job and job['status'] in {'queued','running'}:raise ConflictError('Interaction already pending')
            if kind=='clarification':
                request=view.state.get('clarification') or {}
                if view.status!='awaiting_clarification' or payload.workflow_id!=identifier or payload.clarification_id!=request.get('clarification_id'):raise ConflictError('Stale clarification')
                allowed={q['question_id'] for q in request.get('questions',[])}
                if (set(payload.answers)|set(payload.unavailable))-allowed or set(payload.answers)&set(payload.unavailable):raise ConflictError('Invalid answer IDs')
                if any(not v.strip() or len(v)>1200 for v in payload.answers.values()) or len(payload.answers.get('service',''))>200:raise ConflictError('Invalid answer length')
                if any(q['required'] and q['question_id'] not in payload.answers and q['question_id'] not in payload.unavailable for q in request['questions']):raise ConflictError('Required answers missing')
            else:
                if view.status!='awaiting_approval':raise ConflictError('Not awaiting approval')
                self.service.validate_generation(view.state,payload)
                if payload.action_hash!=view.pending_action_hash:raise ConflictError('Stale action hash')
                if payload.decision=='request_changes' and (not payload.feedback or not view.state.get('interactive') or view.state.get('human_revisions',0)>=self.service.settings.human_revision_limit):raise ConflictError('Human revision unavailable')
            if self.service.store.execution(identifier):raise ConflictError('Execution intent exists; cannot reopen action')
            try:self.service.store.enqueue(identifier,kind,payload.model_dump())
            except sqlite3.IntegrityError:raise ConflictError('Interaction already pending') from None
        self.wake.set()
        return self.service.projected(identifier)
