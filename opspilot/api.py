import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status, Header, Query, Response, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from opspilot.config import Settings
from opspilot.schemas import ApprovalDecision, IncidentRequest, WorkflowView, RecoveryRequest, ProgressView, ClarificationResponse, TaskUpdate
from opspilot.services.runner import DurableRunner
from opspilot.services.lifecycle import Lifecycle
from opspilot.services.llm import DeterministicAgents, LiveAgents
from opspilot.workflow.graph import ConflictError, WorkflowService


def create_app(settings: Settings | None = None, agents=None, github_transport=None):
    settings = settings or Settings()
    if not settings.app_auth_token.get_secret_value().strip():
        raise ValueError("APP_AUTH_TOKEN must be non-empty")

    @asynccontextmanager
    async def lifespan(app):
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        active = agents if agents is not None else (LiveAgents(settings) if settings.opspilot_mode == "live" else DeterministicAgents())
        app.state.service = WorkflowService(settings.opspilot_data_dir, active, settings=settings, github_transport=github_transport)
        app.state.lifecycle=Lifecycle(app.state.service,github_transport)
        app.state.runner = DurableRunner(app.state.service)
        try:
            app.state.runner.start()
            yield
        finally:
            app.state.runner.close()
            app.state.service.close()

    app = FastAPI(title="OpsPilot", version="0.1.0", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)

    def authorize(request:Request,credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        token=credentials.credentials.encode() if credentials else b''
        operator=bool(credentials and hmac.compare_digest(token,settings.app_auth_token.get_secret_value().encode()))
        reviewer=bool(credentials and settings.reviewer_auth_token and hmac.compare_digest(token,settings.reviewer_auth_token.get_secret_value().encode()))
        if not operator and not reviewer:raise HTTPException(status_code=401,detail='Valid bearer token required',headers={'WWW-Authenticate':'Bearer'})
        if (reviewer or settings.public_guest_demo) and request.method!='GET':raise HTTPException(status_code=403,detail='Reviewer access is read-only')
        request.state.actor='operator' if operator else 'reviewer'

    def service():
        return app.state.service


    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "agent_mode": app.state.service.agents.mode, "execution_mode": settings.execution_mode,
                "runner": "ready" if app.state.runner.thread.is_alive() else "unavailable", "concurrency": "single_process_serial"}

    @app.get("/ready")
    def ready():
        if not app.state.runner.thread or not app.state.runner.thread.is_alive():
            raise HTTPException(status_code=503, detail="Runner unavailable")
        return {"status":"ready","concurrency":"single_process_serial","storage":"sqlite_wal"}

    @app.post("/workflows", response_model=WorkflowView, status_code=status.HTTP_201_CREATED, dependencies=[Depends(authorize)])
    def start(request: IncidentRequest, svc=Depends(service)):
        return svc.start(request)

    @app.post("/workflow-jobs", response_model=WorkflowView, status_code=202, dependencies=[Depends(authorize)])
    def submit(request: IncidentRequest, idempotency_key: str = Header(min_length=8,max_length=128), svc=Depends(service)):
        try:return app.state.runner.submit(request,idempotency_key)
        except ConflictError as exc:raise HTTPException(status_code=409, detail=str(exc))

    @app.get("/workflows/{workflow_id}/progress", response_model=ProgressView, dependencies=[Depends(authorize)])
    def progress(workflow_id: str, after: int = Query(default=0,ge=0), limit: int = Query(default=200,ge=1,le=500), svc=Depends(service)):
        try:
            view=svc.projected(workflow_id,include_events=False)
            events=svc.store.progress_events(workflow_id,after,limit)
            return {"workflow_id":workflow_id,"status":view.status,"job":view.job,"recovery":view.recovery,
                    "events":events,"cursor":events[-1]['event_id'] if events else after,
                    "interrupt":view.active_interrupt}
        except KeyError:raise HTTPException(status_code=404,detail="Workflow not found")

    @app.post("/workflows/{workflow_id}/clarification",response_model=WorkflowView,status_code=202,dependencies=[Depends(authorize)])
    def answer(workflow_id:str, response:ClarificationResponse):
        try:return app.state.runner.interact(workflow_id,'clarification',response)
        except KeyError:raise HTTPException(status_code=404,detail="Workflow not found")
        except ConflictError as exc:raise HTTPException(status_code=409,detail=str(exc))

    @app.post("/workflows/{workflow_id}/decision-jobs",response_model=WorkflowView,status_code=202,dependencies=[Depends(authorize)])
    def decision_job(workflow_id:str, decision:ApprovalDecision):
        try:return app.state.runner.interact(workflow_id,'decision',decision)
        except KeyError:raise HTTPException(status_code=404,detail="Workflow not found")
        except ConflictError as exc:raise HTTPException(status_code=409,detail=str(exc))

    @app.post("/workflows/{workflow_id}/retry", response_model=WorkflowView,status_code=202,dependencies=[Depends(authorize)])
    def retry(workflow_id: str, request: RecoveryRequest):
        try:return app.state.runner.retry(workflow_id,request.reason)
        except KeyError:raise HTTPException(status_code=404,detail="Workflow not found")
        except ConflictError as exc:raise HTTPException(status_code=409,detail=str(exc))

    @app.get("/workflows", response_model=list[WorkflowView], dependencies=[Depends(authorize)])
    def listing(svc=Depends(service)):
        return svc.list()

    @app.get("/knowledge/status", response_model=dict, dependencies=[Depends(authorize)])
    def knowledge_status(svc=Depends(service)):
        return svc.knowledge.status()

    @app.get("/workflows/{workflow_id}", response_model=WorkflowView, dependencies=[Depends(authorize)])
    def get(workflow_id: str, svc=Depends(service)):
        try:
            return svc.get(workflow_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Workflow not found")

    @app.post("/workflows/{workflow_id}/decision", response_model=WorkflowView, dependencies=[Depends(authorize)])
    def decide(workflow_id: str, decision: ApprovalDecision, response:Response, svc=Depends(service)):
        try:
            if decision.decision=="request_changes":
                response.status_code=202
                return app.state.runner.interact(workflow_id,"decision",decision)
            return svc.decide(workflow_id, decision)
        except KeyError:
            raise HTTPException(status_code=404, detail="Workflow not found")
        except ConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/workflows/{workflow_id}/reconcile", response_model=WorkflowView, dependencies=[Depends(authorize)])
    def reconcile(workflow_id: str, svc=Depends(service)):
        try:
            return svc.reconcile(workflow_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Workflow not found")
        except ConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get('/workflows/{workflow_id}/lifecycle',dependencies=[Depends(authorize)])
    def lifecycle_view(workflow_id:str):
        try:return app.state.lifecycle.view(workflow_id)
        except KeyError:raise HTTPException(status_code=404,detail='Workflow not found')

    @app.post('/workflows/{workflow_id}/sync-issue',dependencies=[Depends(authorize)])
    def sync_issue(workflow_id:str):
        try:return app.state.lifecycle.sync(workflow_id)
        except ValueError:raise HTTPException(status_code=409,detail='Confirmed authorized GitHub execution required')
        except KeyError:raise HTTPException(status_code=404,detail='Workflow not found')

    @app.post('/workflows/{workflow_id}/tasks/{task_id}',dependencies=[Depends(authorize)])
    def update_task(workflow_id:str,task_id:str,update:TaskUpdate,request:Request):
        try:return app.state.lifecycle.update_task(workflow_id,task_id,update,request.state.actor)
        except KeyError:raise HTTPException(status_code=404,detail='Workflow task not found')

    @app.get('/workflows/{workflow_id}/closure-draft',dependencies=[Depends(authorize)])
    def closure(workflow_id:str):
        try:return app.state.lifecycle.closure(workflow_id)
        except KeyError:raise HTTPException(status_code=404,detail='Workflow not found')


    return app
