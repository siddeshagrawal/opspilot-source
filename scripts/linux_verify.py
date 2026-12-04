"""Executed inside the test image: real Linux locking, FTS, checkpoints and scoped API checks."""
import json
from pathlib import Path
import platform
import secrets
import sqlite3
import time

from fastapi.testclient import TestClient
from opspilot.api import create_app
from opspilot.config import Settings
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.knowledge.embeddings import DeterministicEmbeddings
from opspilot.schemas import IncidentRequest
from opspilot.services.llm import DeterministicAgents
from opspilot.services.runner import DurableRunner
from opspilot.workflow.graph import WorkflowService


def main():
    assert platform.system()=='Linux'
    directory=Path('/var/lib/opspilot/linux-check');directory.mkdir(parents=True,exist_ok=True)
    config=Settings(_env_file=None,deployment_mode='local',app_auth_token=secrets.token_urlsafe(32),reviewer_auth_token=secrets.token_urlsafe(32),
        opspilot_mode='deterministic',execution_mode='dry_run',opspilot_data_dir=directory,opspilot_index_dir=directory/'knowledge')
    with sqlite3.connect(':memory:') as connection:connection.execute('CREATE VIRTUAL TABLE test_fts USING fts5(content)')
    index=KnowledgeIndex(config.opspilot_index_dir,DeterministicEmbeddings());index.ingest('knowledge_base/corpus');index.close()
    service=WorkflowService(directory,DeterministicAgents(),settings=config);runner=DurableRunner(service);runner.start()
    other=WorkflowService(directory,DeterministicAgents(),settings=config);second=DurableRunner(other)
    refused=False
    try:second.start()
    except RuntimeError:refused=True
    finally:second.close();other.close();runner.close();service.close()
    assert refused
    headers={'Authorization':'Bearer '+config.app_auth_token.get_secret_value()}
    reviewer={'Authorization':'Bearer '+config.reviewer_auth_token.get_secret_value()}
    with TestClient(create_app(config)) as client:
        incident={'title':'Linux deterministic verification','service':'Aurora API','description':'HTTP 503 and latency after deployment; coordination only, no remediation authorized.'}
        accepted=client.post('/workflow-jobs',headers={**headers,'Idempotency-Key':secrets.token_hex(12)},json=incident)
        assert accepted.status_code==202
        identifier=accepted.json()['workflow_id']
        until=time.monotonic()+90
        while time.monotonic()<until:
            view=client.get('/workflows/'+identifier,headers=headers).json()
            if view['status']=='awaiting_approval' and view['job']['status']=='paused':break
            time.sleep(.1)
        else:raise AssertionError(view)
        assert view['execution'] is None
        assert not client.app.state.service.store.executions(identifier)
    # Close the graph/checkpointer and reconstruct against the same disk before approval.
    with TestClient(create_app(config)) as client:
        view=client.get('/workflows/'+identifier,headers=headers).json()
        assert view['status']=='awaiting_approval'
        assert client.post(f'/workflows/{identifier}/decision',headers=reviewer,json={'decision':'approved','action_hash':view['pending_action_hash']}).status_code==403
        assert client.post(f'/workflows/{identifier}/decision',headers=headers,json={'decision':'approved','action_hash':view['pending_action_hash']}).json()['execution']['status']=='simulated'
        assert client.post(f'/workflows/{identifier}/decision',headers=headers,json={'decision':'approved','action_hash':view['pending_action_hash']}).status_code==409
        assert len(client.app.state.service.store.executions(identifier))==1
        assert client.get('/workflows/'+identifier,headers=reviewer).status_code==200
    report={'os':platform.system(),'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,'fts5':True,'second_runner_refused':refused,
        'workflow_id':identifier,'checkpoint_and_ledger_directory':str(directory),'execution':'simulated','reviewer_write_http':403,'reviewer_get_http':200,
        'checkpoint_reconstructed_before_approval':True,'execution_records':1,'duplicate_approval_http':409,
        'live_calls':0,'external_writes':0}
    Path('/var/lib/opspilot/linux-verification.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
