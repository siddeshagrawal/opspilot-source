from pathlib import Path
import time
import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
from opspilot.api import create_app
from opspilot.config import Settings
from opspilot.frontend.client import APIClient,APIError
from opspilot.frontend.views.incident import PRESETS
from opspilot.knowledge.embeddings import provider_for
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.services.llm import DeterministicAgents

APP=str(Path("opspilot/frontend/app.py").resolve())

@pytest.fixture
def ui(tmp_path,monkeypatch):
    settings=Settings(app_auth_token="frontend-test-only",opspilot_mode="deterministic",opspilot_data_dir=tmp_path,
        opspilot_index_dir=tmp_path/"knowledge",execution_mode="dry_run")
    index=KnowledgeIndex(settings.opspilot_index_dir,provider_for(settings));index.ingest(settings.opspilot_knowledge_dir);index.close()
    with TestClient(create_app(settings)) as session:
        client=APIClient(settings,session)
        monkeypatch.setattr("opspilot.frontend.client.create_client",lambda:client)
        yield client

def button(app,label):return next(b for b in app.button if b.label==label)
def nav(app,view):app.radio(key="view").set_value(view).run();assert not app.exception

def test_full_ui_journey_approval_and_history(ui):
    app=AppTest.from_file(APP,default_timeout=30).run();assert not app.exception
    assert any("queue is clear" in i.value for i in app.info)
    button(app,"+ New incident").click().run();assert app.radio[0].value=="New Incident"
    button(app,"Generate evidence-backed response").click().run();assert not app.exception
    assert app.radio[0].value=="Workflow Workspace"
    deadline=time.monotonic()+20
    while ui.workflows()[0]["status"] in {"queued","running"} and time.monotonic()<deadline:time.sleep(.05)
    app.run()
    view=ui.workflows()[0];assert view["status"]=="awaiting_approval" and view["execution"] is None
    assert len(view["state"]["evidence"])>0
    assert any("SIMULATION ONLY" in i.value for i in app.info)
    assert len(app.expander)>8
    button(app,"Approve dry-run").click().run();assert not app.exception
    deadline=time.monotonic()+20
    while ui.workflow(view["workflow_id"])["status"] in {"queued","running"} and time.monotonic()<deadline:time.sleep(.05)
    app.run()
    saved=ui.workflow(view["workflow_id"]);assert saved["status"]=="completed" and saved["execution"]["status"]=="simulated"
    assert button(app,"Approve dry-run").disabled
    restored=AppTest.from_file(APP,default_timeout=30).run();nav(restored,"Workflow Workspace")
    assert any("SIMULATED EXECUTION" in s.value for s in restored.subheader)
    nav(restored,"Knowledge Base");assert len(restored.metric)==3 and not restored.error
    nav(restored,"Evaluations");assert len(restored.progress)==3 and not restored.error
    assert not restored.error
    nav(restored,"Overview");assert any(m.value=="1" for m in restored.metric)

def test_ui_pending_recovery_and_rejection(ui):
    v=ui.start(PRESETS["Post-deployment degradation"])
    app=AppTest.from_file(APP,default_timeout=30).run();nav(app,"Workflow Workspace")
    assert button(app,"Approve dry-run").disabled is False
    button(app,"Reject action").click().run()
    assert ui.workflow(v["workflow_id"])["status"]=="rejected"
    assert ui.workflow(v["workflow_id"])["execution"] is None
    assert button(app,"Reject action").disabled


def test_lifecycle_support_and_reviewer_controls(ui):
    from pydantic import SecretStr
    ui.settings.reviewer_auth_token=SecretStr('synthetic-scoped-reviewer-only')
    view=ui.start(PRESETS['Post-deployment degradation'])
    app=AppTest.from_file(APP,default_timeout=60).run();nav(app,'Workflow Workspace')
    assert any('Evidence intelligence' in e.label for e in app.expander)
    assert any('Incident lifecycle' in e.label for e in app.expander)
    next(s for s in app.selectbox if s.label=='Local coordination status').set_value('completed')
    next(t for t in app.text_input if t.label=='Completion/progress note').set_value('Synthetic UI verification: coordination note recorded; infrastructure recovery remains unverified.')
    next(b for b in app.button if b.label=='Save local progress').click().run()
    assert not app.exception and not app.error
    assert len(ui.closure(view['workflow_id'])['human_confirmed_tasks'])==1
    ui.role='reviewer'
    reviewer=AppTest.from_file(APP,default_timeout=60).run();nav(reviewer,'Workflow Workspace')
    assert not any(b.label in {'Save local progress','Approve dry-run','Reject action','Request changes'} for b in reviewer.button)
    assert 'New Incident' not in reviewer.radio[0].options

def test_ui_security_blocked(ui):
    v=ui.start(PRESETS["Suspected security incident"])
    assert v["status"]=="blocked"
    app=AppTest.from_file(APP,default_timeout=30).run();nav(app,"Workflow Workspace")
    assert any("blocked" in str(w.value).lower() for w in app.warning)
    assert ui.workflow(v["workflow_id"])["execution"] is None

def test_empty_workspace_and_editable_presets(ui):
    app=AppTest.from_file(APP,default_timeout=30).run();nav(app,"Workflow Workspace")
    assert not app.error and not app.selectbox
    nav(app,"New Incident");app.selectbox[0].set_value("Database connection exhaustion").run()
    button(app,"Load editable scenario").click().run()
    assert "53300" in app.text_input[0].value
    app.text_input[0].set_value("Edited Ledger report").run()
    assert ui.workflows()==[]

@pytest.mark.parametrize("status",[401,404,409,422,429,500])
def test_client_sanitizes_errors(status):
    settings=Settings(app_auth_token="frontend-test-only",opspilot_mode="deterministic")
    transport=httpx.MockTransport(lambda req:httpx.Response(status,json={"detail":"PRIVATE_UPSTREAM_SECRET"}))
    with httpx.Client(base_url="http://localhost",transport=transport) as session:
        client=APIClient(settings,session)
        with pytest.raises(APIError) as error:client.workflows()
        assert error.value.status==status and "PRIVATE_UPSTREAM_SECRET" not in str(error.value)

def test_client_auth_and_stale_decision(ui):
    v=ui.start(PRESETS["Post-deployment degradation"])
    with pytest.raises(APIError) as error:ui.decision(v["workflow_id"],"approved","0"*64)
    assert error.value.status==409
    assert ui.workflow(v["workflow_id"])["execution"] is None

def test_unavailable_backend_view(monkeypatch):
    class Offline:
        settings=Settings(app_auth_token="test",opspilot_mode="deterministic")
        def health(self):raise APIError("Backend unavailable.")
        def workflows(self):raise APIError("Backend unavailable.")
    monkeypatch.setattr("opspilot.frontend.client.create_client",lambda:Offline())
    app=AppTest.from_file(APP,default_timeout=30).run()
    assert not app.exception and any("unavailable" in e.value for e in app.error)


def test_knowledge_and_evaluation_views_directly(ui):
    app=AppTest.from_string("from opspilot.frontend.client import create_client; from opspilot.frontend.views.knowledge import render; render(create_client())",default_timeout=30).run()
    assert not app.exception
    assert len(app.metric)==3
    app=AppTest.from_string("from opspilot.frontend.client import create_client; from opspilot.frontend.views.evaluations import render; render(create_client())",default_timeout=30).run()
    assert not app.exception


def test_failed_workflow_view_uses_persisted_failure(ui,monkeypatch):
    agents=ui.session.app.state.service.agents
    original=agents.call
    def failing(role,context):
        if role=="planner":raise ValueError("Synthetic planner failure")
        return original(role,context)
    monkeypatch.setattr(agents,"call",failing)
    view=ui.start(PRESETS["Post-deployment degradation"])
    assert view["status"]=="failed" and view["execution"] is None
    app=AppTest.from_file(APP,default_timeout=30).run();nav(app,"Workflow Workspace")
    assert any("Workflow failed" in e.value for e in app.error)
    assert not any(b.label=="Approve dry-run" and not b.disabled for b in app.button)

def test_revision_history_is_rendered(ui,monkeypatch):
    agents=ui.session.app.state.service.agents;original=agents.call;calls=0
    def revising(role,context):
        nonlocal calls
        value,usage=original(role,context)
        if role=="reviewer":
            calls+=1
            if calls==1:value=value.model_copy(update={"verdict":"revise","feedback":"Clarify unverified impact before approval."})
        return value,usage
    monkeypatch.setattr(agents,"call",revising)
    view=ui.start(PRESETS["Post-deployment degradation"])
    assert view["status"]=="awaiting_approval" and view["state"]["revisions"]==1
    app=AppTest.from_file(APP,default_timeout=30).run();nav(app,"Workflow Workspace")
    assert not app.error and any("Planning revisions: 1 / 2" in e.value for e in app.markdown)

def test_real_issue_confirmation_is_deliberate(ui,monkeypatch):
    # UI-only contract fixture; no real destination request or GitHub transport is invoked.
    view=ui.start(PRESETS["Post-deployment degradation"])
    view["state"]["plan"]["action"].update(execution_mode="github",github_owner="synthetic-demo",github_repo="incidents")
    monkeypatch.setattr(ui,"workflow",lambda _:view)
    app=AppTest.from_file(APP,default_timeout=30).run();nav(app,"Workflow Workspace")
    assert button(app,"Approve real issue").disabled
    app.checkbox[0].check().run()
    assert not button(app,"Approve real issue").disabled
    assert ui.session.app.state.service.get(view["workflow_id"]).execution is None
