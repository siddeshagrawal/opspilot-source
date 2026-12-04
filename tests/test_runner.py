import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import SecretStr
from fastapi.testclient import TestClient

from opspilot.api import create_app
from opspilot.config import Settings
from opspilot.frontend.views.incident import PRESETS
from opspilot.knowledge.embeddings import DeterministicEmbeddings
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.schemas import IncidentRequest
from opspilot.services.llm import DeterministicAgents
from opspilot.services.providers import ProviderUnavailableError, ProviderRateLimitError
from opspilot.services.quota import RequestControls
from opspilot.services.runner import DurableRunner
from opspilot.workflow.graph import WorkflowService, ConflictError

REQUEST=PRESETS['Post-deployment degradation']
HEADERS={'Authorization':'Bearer runner-test'}


def settings(tmp_path):
    return Settings(_env_file=None,app_auth_token='runner-test',opspilot_mode='deterministic',
        opspilot_data_dir=tmp_path,execution_mode='dry_run')


def prepare(config):
    index=KnowledgeIndex(config.opspilot_data_dir/'knowledge',DeterministicEmbeddings())
    index.ingest(config.opspilot_knowledge_dir);index.close()


def wait(client,identifier,expected,seconds=20):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        value=client.get('/workflows/'+identifier,headers=HEADERS).json()
        if value['status'] in expected:return value
        time.sleep(.05)
    raise AssertionError(value)


class ControlledAgents(DeterministicAgents):
    def __init__(self,failures=0,blocked=False):
        self.entered=threading.Event();self.release=threading.Event();self.failures=failures;self.blocked=blocked;self.roles=[]

    def call(self,role,context):
        self.roles.append(role)
        if role=='planner':
            self.entered.set()
            if self.blocked:assert self.release.wait(20)
            if self.failures:
                self.failures-=1
                raise ProviderUnavailableError('Synthetic temporary outage')
        return super().call(role,context)


def test_nonblocking_durable_acceptance_cursors_and_idempotency(tmp_path):
    config=settings(tmp_path);prepare(config);agents=ControlledAgents(blocked=True)
    with TestClient(create_app(config,agents)) as client:
        started=time.monotonic()
        response=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'submission-unique'})
        assert response.status_code==202 and time.monotonic()-started<2
        identifier=response.json()['workflow_id']
        with sqlite3.connect(tmp_path/'application.db') as db:
            assert db.execute('SELECT count(*) FROM jobs WHERE workflow_id=?',(identifier,)).fetchone()[0]==1
        assert agents.entered.wait(15)
        try:
            started=time.monotonic()
            progress=client.get(f'/workflows/{identifier}/progress',headers=HEADERS).json()
            assert time.monotonic()-started<1
            assert progress['status']=='running'
            ids=[e['event_id'] for e in progress['events']]
            assert ids==sorted(set(ids))
            assert any(e['node']=='planning' and e['status']=='started' for e in progress['events'])
            assert not any(e['node']=='planning' and e['status']=='completed' for e in progress['events'])
            assert client.get(f'/workflows/{identifier}/progress?after={progress["cursor"]}',headers=HEADERS).json()['events']==[]
            assert client.get('/workflows',headers=HEADERS).status_code==200
            assert client.get('/workflows/'+identifier,headers=HEADERS).json()['execution'] is None
            duplicate=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'submission-unique'})
            assert duplicate.json()['workflow_id']==identifier
            changed=client.post('/workflow-jobs',json={**REQUEST,'title':'Changed'},headers={**HEADERS,'Idempotency-Key':'submission-unique'})
            assert changed.status_code==409
        finally:agents.release.set()
        view=wait(client,identifier,{'awaiting_approval'})
        assert view['pending_action_hash'] and view['job']['status']=='paused'
        assert client.get(f'/workflows/{identifier}/progress').status_code==401


def test_recovery_resumes_failed_node_and_preserves_approval(tmp_path):
    config=settings(tmp_path);prepare(config);agents=ControlledAgents(failures=1)
    with TestClient(create_app(config,agents)) as client:
        response=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'recovery-one'})
        identifier=response.json()['workflow_id'];view=wait(client,identifier,{'failed'})
        assert view['recovery']['eligible']
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'Provider recovered'},headers=HEADERS).status_code==202
        view=wait(client,identifier,{'awaiting_approval'})
        assert agents.roles.count('intake')==1 and agents.roles.count('planner')==2
        digest=view['pending_action_hash']
    with TestClient(create_app(config,ControlledAgents())) as client:
        view=client.get('/workflows/'+identifier,headers=HEADERS).json()
        assert view['pending_action_hash']==digest and view['status']=='awaiting_approval'
        decision={'decision':'approved','action_hash':digest}
        assert client.post(f'/workflows/{identifier}/decision',json=decision,headers=HEADERS).json()['status']=='completed'
        assert client.post(f'/workflows/{identifier}/decision',json=decision,headers=HEADERS).status_code==409
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'Again'},headers=HEADERS).status_code==409
        assert len(client.app.state.service.store.executions(identifier))==1


def test_recovery_limit_and_concurrent_acceptance(tmp_path):
    config=settings(tmp_path);prepare(config);agents=ControlledAgents(failures=10)
    with TestClient(create_app(config,agents)) as client:
        identifier=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'bounded-retry'}).json()['workflow_id']
        wait(client,identifier,{'failed'})
        # Hold the runner at the failed planner to prove duplicate recovery is rejected.
        agents.blocked=True
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:client.post(f'/workflows/{identifier}/retry',json={'reason':'Later retry'},headers=HEADERS).status_code,range(2)))
        assert sorted(results)==[202,409]
        agents.release.set();wait(client,identifier,{'failed'})
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'Final retry'},headers=HEADERS).status_code==202
        final=wait(client,identifier,{'failed'})
        assert final['recovery']['attempts']==2 and not final['recovery']['eligible']
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'Over limit'},headers=HEADERS).status_code==409


def test_restart_recovers_queued_and_marks_running_interrupted(tmp_path):
    config=settings(tmp_path);prepare(config)
    service=WorkflowService(tmp_path,ControlledAgents(),settings=config)
    runner=DurableRunner(service)
    accepted=runner.submit(IncidentRequest(**REQUEST),'queued-restart')
    service.close()
    with TestClient(create_app(config,ControlledAgents())) as client:
        view=wait(client,accepted.workflow_id,{'awaiting_approval'})
        assert view['execution'] is None


def test_unrecoverable_failure_cannot_retry(tmp_path):
    class Invalid(ControlledAgents):
        def call(self,role,context):
            if role=='planner':raise ValueError('Synthetic invalid contract')
            return super().call(role,context)
    config=settings(tmp_path);prepare(config)
    with TestClient(create_app(config,Invalid())) as client:
        identifier=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'invalid-contract'}).json()['workflow_id']
        assert not wait(client,identifier,{'failed'})['recovery']['eligible']
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'Unsafe'},headers=HEADERS).status_code==409


def test_universal_controls_count_failed_attempts_and_enforce_day_cap(tmp_path):
    config=settings(tmp_path)
    config.opspilot_provider_data_dir=tmp_path
    config.chat_provider='gemini';config.gemini_api_key=SecretStr('synthetic-local');config.gemini_free_tier_confirmed=True
    config.zero_api_spend=True;config.gemini_chat_rpd=1
    controls=RequestControls(config,'chat','synthetic-model')
    with pytest.raises(TimeoutError):controls.call(lambda:(_ for _ in ()).throw(TimeoutError()),10,lambda r:None)
    with pytest.raises(ProviderRateLimitError):controls.call(lambda:None,10,lambda r:None)
    with controls.connection() as db:
        rows=db.execute('SELECT outcome,usage FROM provider_requests').fetchall()
    assert rows==[('TimeoutError',None)]


def test_controls_pace_and_record_reported_usage(tmp_path,monkeypatch):
    config=settings(tmp_path);config.opspilot_provider_data_dir=tmp_path
    config.chat_provider='gemini';config.gemini_api_key=SecretStr('synthetic');config.gemini_free_tier_confirmed=True
    clock=[1000.0]
    monkeypatch.setattr('opspilot.services.quota.time.time',lambda:clock[0])
    monkeypatch.setattr('opspilot.services.quota.time.sleep',lambda seconds:clock.__setitem__(0,clock[0]+seconds))
    controls=RequestControls(config,'chat','synthetic')
    for _ in range(2):controls.call(lambda:{'total_tokens':12},20,lambda r:r)
    assert clock[0]>=1004
    with controls.connection() as db:
        assert db.execute("SELECT count(*) FROM provider_requests WHERE outcome='succeeded' AND usage IS NOT NULL").fetchone()[0]==2


def test_atomic_claim_and_unstarted_claim_restart(tmp_path):
    from opspilot.services.persistence import Store
    config=settings(tmp_path);prepare(config)
    service=WorkflowService(tmp_path,ControlledAgents(),settings=config)
    runner=DurableRunner(service)
    accepted=runner.submit(IncidentRequest(**REQUEST),'claim-crash')
    other=Store(tmp_path/'application.db')
    try:
        with ThreadPoolExecutor(2) as pool:
            claims=list(pool.map(lambda store:store.claim(),[service.store,other]))
        assert sum(c is not None for c in claims)==1
    finally:other.close();service.close()
    with TestClient(create_app(config,ControlledAgents())) as client:
        assert wait(client,accepted.workflow_id,{'awaiting_approval'})['execution'] is None


def test_second_runner_is_rejected(tmp_path):
    config=settings(tmp_path);prepare(config)
    first=WorkflowService(tmp_path,ControlledAgents(),settings=config)
    second=WorkflowService(tmp_path,ControlledAgents(),settings=config)
    a,b=DurableRunner(first),DurableRunner(second)
    a.start()
    try:
        with pytest.raises(RuntimeError,match='active runner'):b.start()
    finally:a.close();b.close();first.close();second.close()


def test_restart_completed_ledger_recovers_reporting_without_execution(tmp_path):
    config=settings(tmp_path);prepare(config)
    with TestClient(create_app(config,ControlledAgents())) as client:
        identifier=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'ledger-restart'}).json()['workflow_id']
        view=wait(client,identifier,{'awaiting_approval'})
        result=client.post(f'/workflows/{identifier}/decision',headers=HEADERS,json={'decision':'approved','action_hash':view['pending_action_hash']}).json()
        assert result['execution']['status']=='simulated'
        store=client.app.state.service.store
        store.set_job(store.job(identifier)['id'],'running')
    class NoCalls(ControlledAgents):
        def call(self,*args):raise AssertionError('Completed workflow must not call an agent')
    with TestClient(create_app(config,NoCalls())) as client:
        view=client.get('/workflows/'+identifier,headers=HEADERS).json()
        assert view['status']=='completed' and len(client.app.state.service.store.executions(identifier))==1
        assert client.post(f'/workflows/{identifier}/retry',headers=HEADERS,json={'reason':'Replay'}).status_code==409


def test_local_token_reservation_blocks_before_provider_and_zero_spend_rechecked(tmp_path):
    from opspilot.services.providers import ProviderConfigurationError
    config=settings(tmp_path);config.opspilot_provider_data_dir=tmp_path
    config.chat_provider='gemini';config.gemini_api_key=SecretStr('synthetic');config.gemini_free_tier_confirmed=True
    controls=RequestControls(config,'chat','synthetic')
    with pytest.raises(ProviderRateLimitError):controls.call(lambda:pytest.fail('No request allowed'),250001,lambda r:None)
    config.zero_api_spend=True;controls.provider='openai'
    with pytest.raises(ProviderConfigurationError):controls.call(lambda:pytest.fail('No paid call allowed'),1,lambda r:None)


@pytest.mark.parametrize('discover',[True,False])
def test_uncertain_github_restart_allows_reads_only(tmp_path,discover):
    import httpx
    config=settings(tmp_path).model_copy(update={'execution_mode':'github','github_token':SecretStr('synthetic-only'),
        'github_owner':'northstar-demo','github_repo':'opspilot-incidents','github_read_retries':0})
    prepare(config);posts=[]
    def transport(request):
        if request.method=='POST':
            payload=json.loads(request.content)
            posts.append({'id':123,'number':1,'html_url':'https://github.com/northstar-demo/opspilot-incidents/issues/1',**payload})
            raise httpx.ReadTimeout('Synthetic uncertain response')
        return httpx.Response(200,json=posts if discover else [])
    mock=httpx.MockTransport(transport)
    with TestClient(create_app(config,ControlledAgents(),mock)) as client:
        identifier=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'github-uncertain'}).json()['workflow_id']
        view=wait(client,identifier,{'awaiting_approval'})
        decision={'decision':'approved','action_hash':view['pending_action_hash']}
        outcome=client.post(f'/workflows/{identifier}/decision',json=decision,headers=HEADERS).json()
        assert outcome['status']=='reconciliation_required' and len(posts)==1
    with TestClient(create_app(config,ControlledAgents(),mock)) as client:
        assert not client.get('/workflows/'+identifier,headers=HEADERS).json()['recovery']['eligible']
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'No replay'},headers=HEADERS).status_code==409
        assert client.post(f'/workflows/{identifier}/decision',json=decision,headers=HEADERS).status_code==409
        reconciled=client.post(f'/workflows/{identifier}/reconcile',headers=HEADERS).json()
        assert reconciled['status']==('completed' if discover else 'reconciliation_required')
        assert len(posts)==1


def test_minute_token_reservations_are_enforced(tmp_path,monkeypatch):
    config=settings(tmp_path);config.opspilot_provider_data_dir=tmp_path
    config.chat_provider='gemini';config.gemini_api_key=SecretStr('synthetic');config.gemini_free_tier_confirmed=True
    config.gemini_chat_tpm=1000;config.gemini_chat_rpm=1000
    clock=[1000.0]
    monkeypatch.setattr('opspilot.services.quota.time.time',lambda:clock[0])
    monkeypatch.setattr('opspilot.services.quota.time.sleep',lambda seconds:clock.__setitem__(0,clock[0]+seconds))
    controls=RequestControls(config,'chat','synthetic')
    for _ in range(2):controls.call(lambda:None,600,lambda r:None)
    assert clock[0]>=1060


def test_changed_model_after_interruption_is_failed_without_inference(tmp_path):
    config=settings(tmp_path);prepare(config);agents=ControlledAgents(failures=1)
    agents.model_id='synthetic-model-a'
    with TestClient(create_app(config,agents)) as client:
        identifier=client.post('/workflow-jobs',json=REQUEST,headers={**HEADERS,'Idempotency-Key':'model-provenance'}).json()['workflow_id']
        wait(client,identifier,{'failed'})
        store=client.app.state.service.store
        store.mark_failed(identifier,False)
        store.set_job(store.job(identifier)['id'],'interrupted','ProcessInterrupted')
        agents.model_id='synthetic-model-b'
        assert client.post(f'/workflows/{identifier}/retry',json={'reason':'Attempt after configuration change'},headers=HEADERS).status_code==202
        view=wait(client,identifier,{'failed'})
        assert view['job']['failure']=='ConflictError' and agents.roles.count('planner')==1
        assert not view['recovery']['eligible']


def test_embedding_reported_tokens_are_accounted_without_live_requests(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from google.genai import types
    from opspilot.knowledge.embeddings import GeminiEmbeddingProvider
    config=settings(tmp_path).model_copy(update={'embedding_provider':'gemini','gemini_api_key':SecretStr('synthetic'),
        'gemini_free_tier_confirmed':True,'opspilot_provider_data_dir':tmp_path})
    response=types.EmbedContentResponse(embeddings=[types.ContentEmbedding(values=[1.0]*768)],
        usage_metadata=types.UsageMetadata(prompt_token_count=7,total_token_count=7))
    monkeypatch.setattr('google.genai.Client',lambda **kw:SimpleNamespace(models=SimpleNamespace(embed_content=lambda **kw:response)))
    provider=GeminiEmbeddingProvider(config)
    assert len(provider.embed_query('Synthetic query'))==768
    with provider.controls.connection() as db:
        usage=json.loads(db.execute('SELECT usage FROM provider_requests').fetchone()[0])
    assert usage=={'input_tokens':7,'total_tokens':7} and 'output_tokens' not in usage


def test_restart_between_initial_checkpoint_and_first_node_event(tmp_path):
    config=settings(tmp_path);prepare(config)
    service=WorkflowService(tmp_path,ControlledAgents(),settings=config)
    runner=DurableRunner(service)
    view=runner.submit(IncidentRequest(**REQUEST),'initial-checkpoint-crash')
    assert service.store.claim()
    service.graph.update_state(service.config(view.workflow_id),service.initial_state(view.workflow_id,IncidentRequest(**REQUEST)),as_node='__start__')
    assert service.graph.get_state(service.config(view.workflow_id)).next==('intake',)
    service.close()
    with TestClient(create_app(config,ControlledAgents())) as client:
        restored=client.get('/workflows/'+view.workflow_id,headers=HEADERS).json()
        assert restored['status']=='interrupted' and restored['recovery']['eligible']
        assert client.post(f'/workflows/{view.workflow_id}/retry',headers=HEADERS,json={'reason':'Resume initial node after process stop'}).status_code==202
        assert wait(client,view.workflow_id,{'awaiting_approval'})['execution'] is None
