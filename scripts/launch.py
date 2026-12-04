"""Local two-process launcher. GitHub mode is explicit; backend approval remains mandatory."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]

def launch_options(arguments=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["demo","live"],default="demo")
    parser.add_argument("--execution-mode",choices=["dry_run","github"],default="dry_run")
    parser.add_argument("--verification-4a",action="store_true")
    parser.add_argument("--api-port",type=int,default=8000)
    parser.add_argument("--ui-port",type=int,default=8501)
    args=parser.parse_args(arguments)
    if args.execution_mode=="github" and args.mode!="live":parser.error("GitHub execution requires explicit live mode")
    if args.verification_4a and (args.mode!="live" or args.execution_mode!="github"):
        parser.error("4A verification requires live agents and explicit GitHub execution mode")
    return args

def main():
    args=launch_options()
    os.chdir(ROOT)
    env=dict(os.environ,EXECUTION_MODE=args.execution_mode,ZERO_API_SPEND="true",LANGSMITH_TRACING="false",LANGCHAIN_TRACING_V2="false")
    env["OPSPILOT_API_URL"]=f"http://127.0.0.1:{args.api_port}"
    if args.mode=="demo":env.update(OPSPILOT_MODE="deterministic",OPSPILOT_DATA_DIR="data-frontend-demo",OPSPILOT_INDEX_DIR=str(ROOT/"data-frontend-demo/knowledge"))
    else:env.update(OPSPILOT_MODE="live")
    os.environ.update(env)
    from opspilot.config import Settings
    settings=Settings()
    if args.mode=="live" and (settings.chat_provider!="gemini" or settings.embedding_provider!="gemini" or not settings.gemini_free_tier_confirmed):
        raise SystemExit("Live launch requires the existing confirmed free-tier Gemini configuration.")
    if args.mode=="demo":
        from opspilot.knowledge.index import KnowledgeIndex
        from opspilot.knowledge.embeddings import provider_for
        index=KnowledgeIndex(settings.opspilot_index_dir,provider_for(settings))
        try:index.ingest(settings.opspilot_knowledge_dir)
        finally:index.close()
    # Refuse ports already in use; never attach to an unrelated backend.
    import socket
    for port in (args.api_port,args.ui_port):
        with socket.socket() as probe:
            try:probe.bind(("127.0.0.1",port))
            except OSError:raise SystemExit(f"Port {port} is already in use. Stop the earlier launcher or choose different ports.")
    logdir=ROOT/"logs";logdir.mkdir(exist_ok=True)
    children=[]
    with (logdir/"backend.log").open("a",encoding="utf-8") as log:
        try:
            factory="scripts.milestone4:create_app" if args.verification_4a else "opspilot.api:create_app"
            children.append(subprocess.Popen([sys.executable,"-m","uvicorn",factory,"--factory","--host","127.0.0.1","--port",str(args.api_port),"--workers","1"],env=env,stdout=log,stderr=log))
            for _ in range(120):
                if children[0].poll() is not None:raise SystemExit("Backend failed to start. Inspect logs/backend.log privately.")
                try:
                    if httpx.get(env["OPSPILOT_API_URL"]+"/health",timeout=1,trust_env=False).is_success:break
                except httpx.RequestError:pass
                time.sleep(.5)
            else:raise SystemExit("Backend startup timed out.")
            print(f"OpsPilot {args.mode}: http://127.0.0.1:{args.ui_port} (external execution: {args.execution_mode})",flush=True)
            children.append(subprocess.Popen([sys.executable,"-m","streamlit","run","opspilot/frontend/app.py","--server.port",str(args.ui_port)],env=env))
            children[-1].wait()
        except KeyboardInterrupt:pass
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    child.terminate()
                    try:child.wait(timeout=10)
                    except subprocess.TimeoutExpired:child.kill();child.wait()

if __name__=="__main__":main()
