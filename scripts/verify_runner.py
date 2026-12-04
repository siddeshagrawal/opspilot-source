"""Real HTTP/process-restart evidence with slow deterministic agents and dry-run execution."""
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
DATA=ROOT/'data-runner-verification'
OUT=ROOT/'artifacts/runner-6a'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--serve',action='store_true');args=parser.parse_args()
    DATA.mkdir(exist_ok=True);OUT.mkdir(parents=True,exist_ok=True)
    token=secrets.token_urlsafe(32)
    env=dict(os.environ,APP_AUTH_TOKEN=token,OPSPILOT_MODE='deterministic',EXECUTION_MODE='dry_run',ZERO_API_SPEND='true',
        OPSPILOT_DATA_DIR=str(DATA),OPSPILOT_INDEX_DIR=str(DATA/'knowledge'),OPSPILOT_VERIFY_DELAY='4',
        OPSPILOT_API_URL='http://127.0.0.1:8160',LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
    subprocess.run([sys.executable,'-m','opspilot.knowledge.cli','ingest','--mode','deterministic'],env=env,cwd=ROOT,check=True,stdout=subprocess.DEVNULL)
    command=[sys.executable,'-m','uvicorn','runner_smoke_app:create_app','--factory','--app-dir','tests','--host','127.0.0.1','--port','8160','--workers','1']
    for port in (8160,8560):
        with socket.socket() as probe:
            try:probe.bind(('127.0.0.1',port))
            except OSError:raise SystemExit(f'Verification port {port} already in use; no process was stopped')
    logs=(OUT/'servers.log').open('a',encoding='utf-8')
    processes=[]
    def start():
        process=subprocess.Popen(command,env=env,cwd=ROOT,stdout=logs,stderr=logs);processes.append(process)
        for _ in range(100):
            if process.poll() is not None:raise RuntimeError('Verification server exited; inspect local log')
            try:
                if httpx.get(env['OPSPILOT_API_URL']+'/health',timeout=1,trust_env=False).is_success:return process
            except httpx.RequestError:pass
            time.sleep(.3)
        raise RuntimeError('Verification server startup timed out')
    def stop(process):
        if process.poll() is not None:return
        if os.name=='nt':subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        else:process.kill()
        process.wait(timeout=10)
        time.sleep(.5)
    try:
        backend=start()
        with httpx.Client(base_url=env['OPSPILOT_API_URL'],headers={'Authorization':'Bearer '+token},timeout=5,trust_env=False) as client:
            from opspilot.frontend.views.incident import PRESETS
            before=time.perf_counter()
            response=client.post('/workflow-jobs',json=PRESETS['Post-deployment degradation'],headers={'Idempotency-Key':secrets.token_hex(16)})
            response.raise_for_status();identifier=response.json()['workflow_id']
            report={'mode':'slow_deterministic_dry_run','workflow_id':identifier,'submission_http':response.status_code,'submission_ms':round((time.perf_counter()-before)*1000,2),'progress_samples':[]}
            until=time.monotonic()+90
            while time.monotonic()<until:
                before=time.perf_counter();value=client.get(f'/workflows/{identifier}/progress').json()
                report['progress_samples'].append({'status':value['status'],'cursor':value['cursor'],'latency_ms':round((time.perf_counter()-before)*1000,2)})
                if any(e['node']=='planning' and e['status']=='started' for e in value['events']):break
                time.sleep(.3)
            else:raise RuntimeError('Planner did not start')
            stop(backend)  # abrupt process-tree termination while a node is running
            backend=start()
            view=client.get('/workflows/'+identifier).json()
            assert view['status']=='interrupted' and view['recovery']['eligible'],view
            report['after_crash']={'status':view['status'],'recovery':view['recovery']}
            retry=client.post(f'/workflows/{identifier}/retry',json={'reason':'Explicit verification recovery after process termination'})
            assert retry.status_code==202
            until=time.monotonic()+90
            while time.monotonic()<until:
                view=client.get('/workflows/'+identifier).json()
                if view['status']=='awaiting_approval':break
                time.sleep(.25)
            else:raise RuntimeError('Recovery did not reach native approval')
            digest=view['pending_action_hash'];assert digest and view['execution'] is None
            intake_count=sum(e['node']=='intake' and e['status']=='completed' for e in view['events'])
            assert intake_count==1
            stop(backend);backend=start()
            restored=client.get('/workflows/'+identifier).json();assert restored['pending_action_hash']==digest
            decision={'decision':'approved','action_hash':digest,'comment':'Synthetic dry-run verification only'}
            completed=client.post(f'/workflows/{identifier}/decision',json=decision).json()
            assert completed['status']=='completed' and completed['execution']['status']=='simulated'
            duplicate=client.post(f'/workflows/{identifier}/decision',json=decision);assert duplicate.status_code==409
            report.update(native_approval_restored=True,intake_completed_count=intake_count,terminal_status=completed['status'],execution=completed['execution'],duplicate_decision_http=duplicate.status_code,external_writes=0,live_model_calls=0)
            (ROOT/'docs/runner-http-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(json.dumps({k:v for k,v in report.items() if k not in {'progress_samples','execution'}},indent=2),flush=True)
        if args.serve:
            frontend=subprocess.Popen([sys.executable,'-m','streamlit','run','opspilot/frontend/app.py','--server.port','8560'],env=env,cwd=ROOT,stdout=logs,stderr=logs);processes.append(frontend)
            print('Verification frontend: http://127.0.0.1:8560 — deterministic slow agents, no external writes',flush=True)
            (OUT/'processes.json').write_text(json.dumps([p.pid for p in processes if p.poll() is None]))
            frontend.wait()
    finally:
        for process in reversed(processes):stop(process)
        logs.close()


if __name__=='__main__':main()
