"""Milestone 6B real HTTP/restart verification. Isolated deterministic dry-run only."""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

import httpx

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data-interactions-verification'
OUT=ROOT/'artifacts/interactions-6b'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--serve',action='store_true');args=parser.parse_args()
    for port in (8161,8561):
        with socket.socket() as probe:
            try:probe.bind(('127.0.0.1',port))
            except OSError:raise SystemExit(f'Port {port} already in use; stop the earlier verification server')
    DATA.mkdir(exist_ok=True);OUT.mkdir(parents=True,exist_ok=True)
    token=secrets.token_urlsafe(32)
    env=dict(os.environ,APP_AUTH_TOKEN=token,OPSPILOT_MODE='deterministic',EXECUTION_MODE='dry_run',ZERO_API_SPEND='true',
        OPSPILOT_DATA_DIR=str(DATA),OPSPILOT_INDEX_DIR=str(DATA/'knowledge'),OPSPILOT_VERIFY_DELAY='.2',
        OPSPILOT_API_URL='http://127.0.0.1:8161',LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
    subprocess.run([sys.executable,'-m','opspilot.knowledge.cli','ingest','--mode','deterministic'],env=env,cwd=ROOT,stdout=subprocess.DEVNULL,check=True)
    command=[sys.executable,'-m','uvicorn','runner_smoke_app:create_app','--factory','--app-dir','tests','--host','127.0.0.1','--port','8161','--workers','1']
    processes=[];log=(OUT/'servers.log').open('a',encoding='utf-8')
    def stop(process):
        if process.poll() is not None:return
        if os.name=='nt':subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
        else:process.kill()
        process.wait(timeout=10);time.sleep(.3)
    def start():
        process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=log);processes.append(process)
        for _ in range(100):
            if process.poll() is not None:raise RuntimeError('Verification backend exited; inspect local log')
            try:
                if httpx.get(env['OPSPILOT_API_URL']+'/ready',timeout=1,trust_env=False).is_success:return process
            except httpx.RequestError:pass
            time.sleep(.25)
        raise RuntimeError('Startup timed out')
    try:
        backend=start()
        with httpx.Client(base_url=env['OPSPILOT_API_URL'],headers={'Authorization':'Bearer '+token},timeout=10,trust_env=False) as client:
            incident={'title':'Unclear operational incident','service':'unknown','description':'Something is behaving strangely. The affected service and symptoms need clarification.'}
            accepted=client.post('/workflow-jobs',json=incident,headers={'Idempotency-Key':secrets.token_hex(16)});accepted.raise_for_status()
            identifier=accepted.json()['workflow_id']
            def wait(status):
                until=time.monotonic()+90
                while time.monotonic()<until:
                    view=client.get('/workflows/'+identifier).json()
                    if view['status']==status and view['job']['status'] not in {'queued','running'}:return view
                    if view['status']=='failed':raise AssertionError(view)
                    time.sleep(.1)
                raise AssertionError(view)
            clarification=wait('awaiting_clarification');clarification_id=clarification['active_interrupt']['clarification_id']
            stop(backend);backend=start()
            restored=client.get('/workflows/'+identifier).json()
            assert restored['active_interrupt']['clarification_id']==clarification_id
            answers={'workflow_id':identifier,'clarification_id':clarification_id,'answers':{'service':'Aurora API','context':'HTTP 503 and latency increased after deployment. Impact remains unverified; coordination ticket only.'}}
            resumed=client.post(f'/workflows/{identifier}/clarification',json=answers);assert resumed.status_code==202
            original=wait('awaiting_approval')
            old={'workflow_id':identifier,'generation':0,'decision':'approved','action_hash':original['pending_action_hash']}
            revision=dict(old,decision='request_changes',feedback={'scope':'plan','instruction':'Improve ticket summary clarity; keep impact unverified and no remediation authorized.'})
            revised_response=client.post(f'/workflows/{identifier}/decision-jobs',json=revision);assert revised_response.status_code==202
            revised=wait('awaiting_approval');assert revised['state']['decision_generation']==1
            assert client.post(f'/workflows/{identifier}/decision',json=old).status_code==409
            stop(backend);backend=start()
            restored=client.get('/workflows/'+identifier).json()
            assert restored['pending_action_hash']==revised['pending_action_hash'] and restored['active_interrupt']['generation']==1
            approved=client.post(f'/workflows/{identifier}/decision-jobs',json=dict(old,generation=1,action_hash=revised['pending_action_hash']))
            assert approved.status_code==202
            completed=wait('completed');assert completed['execution']['status']=='simulated'
            report={'mode':'actual_HTTP_with_delayed_deterministic_agents','workflow_id':identifier,'submission_http':accepted.status_code,
                'clarification_id':clarification_id,'clarification_restart_preserved':True,'answer_http':resumed.status_code,
                'revision_http':revised_response.status_code,'generation_before':0,'generation_after':1,'old_approval_http':409,
                'revised_restart_preserved':True,'fresh_approval_http':approved.status_code,'terminal_status':completed['status'],
                'execution':completed['execution'],'original_request_preserved':completed['state']['original_request']==incident,
                'human_revisions':completed['state']['human_revisions'],'review_passes':sum(e['node']=='reviewing' and e['status']=='completed' for e in completed['events']),
                'live_model_calls':0,'real_external_writes':0}
            (ROOT/'docs/interactions-http-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(json.dumps(report,indent=2),flush=True)
        if args.serve:
            stop(backend);env['OPSPILOT_VERIFY_DELAY']='3';backend=start()
            frontend=subprocess.Popen([sys.executable,'-m','streamlit','run','opspilot/frontend/app.py','--server.port','8561'],env=env,cwd=ROOT,stdout=log,stderr=log);processes.append(frontend)
            (OUT/'processes.json').write_text(json.dumps([p.pid for p in processes if p.poll() is None]))
            print('Browser verification ready: http://127.0.0.1:8561 — deterministic, dry-run only',flush=True)
            frontend.wait()
    finally:
        for process in reversed(processes):stop(process)
        log.close()


if __name__=='__main__':main()
