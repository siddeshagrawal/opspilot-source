"""Local-only Linux verification. No model credentials, remote writes, publication or deployment."""
import json
import argparse
from pathlib import Path
import secrets
import socket
import subprocess
import time
from urllib.request import urlopen


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--image',default='opspilot:6c-verified');parser.add_argument('--output',default='docs/linux-container-verification.json');args=parser.parse_args()
    root=Path(__file__).resolve().parents[1];out=root/'artifacts/container6c';out.mkdir(parents=True,exist_ok=True)
    identifier=secrets.token_hex(4);volume='opspilot-6c-'+identifier;container='opspilot-6c-'+identifier
    environment=out/'verification.env'
    values={'DEPLOYMENT_MODE':'hosted','ZERO_API_SPEND':'true','EXECUTION_MODE':'dry_run','OPSPILOT_MODE':'deterministic',
        'OPSPILOT_DATA_DIR':'/var/lib/opspilot','OPSPILOT_INDEX_DIR':'/var/lib/opspilot/knowledge',
        'LANGSMITH_TRACING':'false','LANGCHAIN_TRACING_V2':'false'}
    values.update({key:secrets.token_urlsafe(32) for key in ('APP_AUTH_TOKEN','REVIEWER_AUTH_TOKEN','OPERATOR_LOGIN_PASSWORD','REVIEWER_LOGIN_PASSWORD')})
    environment.write_text('\n'.join(k+'='+v for k,v in values.items())+'\n')
    def run(*arguments,timeout=600):
        result=subprocess.run(['docker',*arguments],cwd=root,capture_output=True,text=True,timeout=timeout)
        with (out/'docker-verification.log').open('a',encoding='utf-8') as log:log.write(result.stdout+'\n'+result.stderr+'\n')
        if result.returncode:raise RuntimeError('Docker verification command failed: '+arguments[0])
        return result.stdout.strip()
    image=args.image;report={'mode':'deterministic_Linux_container','image':image,'volume':volume,'live_calls':0,'external_writes':0}
    mount=['-v',volume+':/var/lib/opspilot'];env=['--env-file',str(environment)]
    def once(*args):return run('run','--rm','--network','none',*env,*mount,image,*args)
    active=False
    try:
        run('image','inspect',image,'--format','{{.Id}}');run('volume','create',volume)
        print('Running actual Linux FTS, runner lease and durable checkpoint checks',flush=True)
        report['linux_probe']=json.loads(once('python','-m','scripts.linux_verify'))
        report['replacement_container']=json.loads(once('python','-m','scripts.linux_persistence_check'))
        once('python','scripts/backup_stopped.py','/var/lib/opspilot/linux-check','/var/lib/opspilot/check-backup.zip','--confirm-all-writers-stopped')
        once('python','scripts/restore_stopped.py','/var/lib/opspilot/check-backup.zip','/var/lib/opspilot/linux-restored')
        report['restored_backup']=json.loads(once('python','-m','scripts.linux_persistence_check','--directory','/var/lib/opspilot/linux-restored'))
        once('python','-m','opspilot.knowledge.cli','ingest','--mode','deterministic')
        with socket.socket() as sock:sock.bind(('127.0.0.1',8563))
        def start():
            nonlocal active
            run('run','-d','--name',container,'--label','opspilot.verification=6c','--memory','1g','--cpus','0.5',*env,*mount,'-p','127.0.0.1:8563:8501',image);active=True
            until=time.monotonic()+600
            while time.monotonic()<until:
                state=json.loads(run('inspect',container,'--format','{{json .State}}'))
                if not state['Running']:raise RuntimeError('Application container exited')
                if state.get('Health',{}).get('Status')=='healthy':return
                time.sleep(3)
            raise RuntimeError('Container health wait timed out')
        def stop():
            nonlocal active
            if active:run('stop','--time','200',container,timeout=220);run('rm',container);active=False
        print('Starting hosted single-instance application with a 1 GiB memory limit',flush=True)
        start();report['http_paused']=json.loads(run('exec',container,'python','-m','scripts.container_api_verify','pause'))
        report['resources_observed']=json.loads(run('stats','--no-stream','--format','{{json .}}',container))
        with urlopen('http://127.0.0.1:8563/_stcore/health',timeout=10) as response:assert response.status==200
        stop();start()
        report['http_restart_resume']=json.loads(run('exec',container,'python','-m','scripts.container_api_verify','resume'))
        report['image_user']=run('image','inspect',image,'--format','{{.Config.User}}')
        report['frontend_port_only']=run('port',container)
        report['success']=True
    except Exception as error:
        report['success']=False;report['failure_category']=type(error).__name__;report['failure']=str(error)
        raise
    finally:
        if active:
            try:run('logs',container);run('stop','--time','200',container,timeout=220);run('rm',container)
            except Exception:pass
        (root/args.output).write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
