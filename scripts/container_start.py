"""One container: private API plus authenticated Streamlit. Fail closed before opening ports."""
import os
import json
import signal
import subprocess
import sys
import threading
import time
import urllib.request


def main():
    from opspilot.config import Settings
    settings=Settings()
    if settings.deployment_mode!='hosted':raise SystemExit('Container requires hosted access mode')
    settings.opspilot_data_dir.mkdir(parents=True,exist_ok=True)
    probe=settings.opspilot_data_dir/'.write-probe'
    try:probe.write_text('writable');probe.unlink()
    except OSError:raise SystemExit('Persistent mount must be writable by UID 10001') from None
    port=int(os.getenv('PORT','8501'))
    if not 1<=port<=65535:raise SystemExit('Invalid frontend port')
    # Never silently ingest a live index or consume API quota on application startup.
    # Release Chroma/native resources after preflight instead of retaining a second client in supervisor.
    checked=subprocess.run([sys.executable,'-m','opspilot.knowledge.cli','status'],capture_output=True,text=True,timeout=180)
    try:
        ready=checked.returncode==0 and json.loads(checked.stdout)['ready']
    except (ValueError,KeyError):ready=False
    if not ready:raise SystemExit('Knowledge index not ready; perform explicit initial ingestion first')
    stop=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stop.set())
    children=[]
    try:
        children.append(subprocess.Popen([sys.executable,'-m','uvicorn','opspilot.api:create_app','--factory','--host','127.0.0.1','--port','8000','--workers','1']))
        for _ in range(120):
            if children[0].poll() is not None:raise SystemExit('Backend startup failed')
            try:
                with urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=1):break
            except OSError:time.sleep(.5)
        else:raise SystemExit('Backend readiness timed out')
        children.append(subprocess.Popen([sys.executable,'-m','streamlit','run','opspilot/frontend/app.py','--server.address','0.0.0.0','--server.port',str(port),'--server.headless','true']))
        while not stop.wait(.5):
            if any(child.poll() is not None for child in children):raise SystemExit('Application process exited')
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=180)
                except subprocess.TimeoutExpired:child.kill();child.wait()


if __name__=='__main__':main()
