"""Actual local HTTP/frontend, deterministic agents and MOCKED GitHub transport only."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

import httpx


def main():
    root=Path(__file__).resolve().parents[1];data=root/'data-lifecycle-verification';out=root/'artifacts/lifecycle-6c';out.mkdir(parents=True,exist_ok=True)
    token=secrets.token_urlsafe(32)
    env=dict(os.environ,APP_AUTH_TOKEN=token,REVIEWER_AUTH_TOKEN=secrets.token_urlsafe(32),DEPLOYMENT_MODE='local',
        OPSPILOT_MODE='deterministic',EXECUTION_MODE='github',GITHUB_TOKEN='mock-transport-only',GITHUB_OWNER='synthetic-demo',GITHUB_REPO='incidents',
        OPSPILOT_DATA_DIR=str(data),OPSPILOT_INDEX_DIR=str(data/'knowledge'),OPSPILOT_API_URL='http://127.0.0.1:8162',
        OPSPILOT_VERIFICATION_GITHUB_MOCK='true',ZERO_API_SPEND='true',LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
    import socket
    for port in (8162,8562):
        with socket.socket() as sock:
            try:sock.bind(('127.0.0.1',port))
            except OSError:raise SystemExit(f'Port {port} is occupied; no process was stopped')
    subprocess.run([sys.executable,'-m','opspilot.knowledge.cli','ingest','--mode','deterministic'],env=env,cwd=root,check=True,stdout=subprocess.DEVNULL)
    children=[]
    with (out/'servers.log').open('a',encoding='utf-8') as log:
        try:
            backend=subprocess.Popen([sys.executable,'-m','uvicorn','lifecycle_smoke_app:create_app','--factory','--app-dir','tests','--host','127.0.0.1','--port','8162','--workers','1'],env=env,cwd=root,stdout=log,stderr=log);children.append(backend)
            for _ in range(600):
                if backend.poll() is not None:raise RuntimeError('Verification backend exited; inspect local log')
                try:
                    if httpx.get(env['OPSPILOT_API_URL']+'/ready',timeout=1,trust_env=False).is_success:break
                except httpx.RequestError:pass
                time.sleep(.5)
            else:raise RuntimeError('Verification backend readiness timeout')
            with httpx.Client(base_url=env['OPSPILOT_API_URL'],headers={'Authorization':'Bearer '+token},timeout=90,trust_env=False) as client:
                view=client.post('/workflows',json={'title':'Aurora API lifecycle verification','service':'Aurora API','description':'HTTP 503 and latency after deployment. Synthetic coordination incident; no remediation authorized.'}).json()
                assert view['status']=='awaiting_approval',view
                identifier=view['workflow_id']
                done=client.post(f'/workflows/{identifier}/decision',json={'decision':'approved','action_hash':view['pending_action_hash']}).json()
                assert done['execution']['status']=='succeeded'
                observed=client.post(f'/workflows/{identifier}/sync-issue').json();assert observed['last_success']['payload']['state']=='closed'
                review=client.get('/workflows',headers={'Authorization':'Bearer '+env['REVIEWER_AUTH_TOKEN']});assert review.status_code==200
                denied=client.post(f'/workflows/{identifier}/sync-issue',headers={'Authorization':'Bearer '+env['REVIEWER_AUTH_TOKEN']});assert denied.status_code==403
                (root/'docs/lifecycle-http-verification.json').write_text(json.dumps({'mode':'actual_localhost_HTTP_with_mocked_GitHub','workflow_id':identifier,'mock_issue':7,'sync_state':'closed','reviewer_get':200,'reviewer_post':403,'real_external_writes':0,'live_model_calls':0},indent=2))
            frontend=subprocess.Popen([sys.executable,'-m','streamlit','run','opspilot/frontend/app.py','--server.port','8562'],env=env,cwd=root,stdout=log,stderr=log);children.append(frontend)
            (out/'processes.json').write_text(json.dumps([c.pid for c in children]))
            print('MOCK integration UI: http://127.0.0.1:8562/?workflow='+identifier,flush=True)
            frontend.wait()
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    if os.name=='nt':subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    else:child.terminate()
                    child.wait(timeout=15)


if __name__=='__main__':main()
