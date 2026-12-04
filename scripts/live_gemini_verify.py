"""Quota-paced live verification only. Never mocks providers or permits external writes."""
import argparse
import json
import logging
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
from langchain_core.callbacks import BaseCallbackHandler

from opspilot.config import Settings
from opspilot.knowledge.embeddings import GeminiEmbeddingProvider
from opspilot.knowledge.evaluation import evaluate
from opspilot.knowledge.index import KnowledgeIndex
from opspilot.services.llm import LiveAgents, MODULES

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data-gemini-live"
METER = DATA / "verification-usage.json"
CHAT_CAP = 20


def read_meter():
    return json.loads(METER.read_text()) if METER.exists() else {"chat":[], "embedding":[], "halted":False}


def save_meter(value):
    DATA.mkdir(exist_ok=True)
    tmp = METER.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,indent=2),encoding="utf-8")
    tmp.replace(METER)


def before(kind, estimated_tokens, **metadata):
    gap, tpm, cap = (13.0, 250000, CHAT_CAP) if kind == "chat" else (0.75, 30000, 1000)
    while True:
        meter = read_meter()
        if meter["halted"]:
            raise RuntimeError("Live verification halted after quota/authentication failure")
        rows = meter[kind]
        if len(rows) >= cap or estimated_tokens > tpm:
            raise RuntimeError("Verification request/token cap reached before dispatch")
        now = time.time()
        wait = max(0.0, rows[-1]["started"]+gap-now) if rows else 0.0
        recent = [row for row in rows if now-row["started"] < 61]
        if sum(row["reserved_input_tokens"] for row in recent)+estimated_tokens > tpm:
            wait = max(wait, min(row["started"] for row in recent)+61-now)
        if wait > 0:
            time.sleep(min(wait, 30))
            continue
        rows.append({"started":now,"reserved_input_tokens":estimated_tokens,"status":"started",**metadata})
        save_meter(meter)
        return len(rows)-1


def update(kind,index,**fields):
    meter = read_meter()
    meter[kind][index].update(fields)
    save_meter(meter)


def error_fields(exc):
    # Inspect only to classify; never persist raw provider errors or URL/header objects.
    message = str(exc).lower()
    markers = [word for word in ("schema","additionalproperties","const","thinking","quota","rate limit","billing","timeout","invalid_argument") if word in message]
    return {"error_type":type(exc).__name__,"error_markers":markers}


def sanitized_provider_error(exc):
    """Retain exact SDK error wording, excluding any configured secret or auth material."""
    message=str(exc)
    settings=Settings()
    for secret in (settings.gemini_api_key,settings.openai_api_key,settings.app_auth_token,settings.github_token):
        if secret and secret.get_secret_value():
            message=message.replace(secret.get_secret_value(),"[REDACTED]")
    message=re.sub(r"(?i)([?&]key=)[^&\s]+",r"\1[REDACTED]",message)
    return {**error_fields(exc),"message":message[:4096]}


class Usage(BaseCallbackHandler):
    def __init__(self): self.index = None
    def on_llm_end(self,response,**kwargs):
        message=response.generations[0][0].message
        update("chat",self.index,usage=message.usage_metadata,
            response_model=message.response_metadata.get("model_name") or message.response_metadata.get("model_version"))
    def on_llm_error(self,error,**kwargs):
        update("chat",self.index,provider_error=sanitized_provider_error(error),
            provider_http_status=getattr(error,"status_code",None) or getattr(error,"code",None))


class PacedAgents(LiveAgents):
    def __init__(self,settings):
        super().__init__(settings)
        self.usage=Usage()
        self.model.callbacks=[self.usage]
        if settings.gemini_model == "gemini-4-hydrogen":
            self.model.reasoning_effort="low"
    def call(self,role,context):
        reserved = len((json.dumps(context)+json.dumps(MODULES[role].SCHEMA.model_json_schema())+MODULES[role].PROMPT).encode())+2048
        index = before("chat",reserved,role=role,model=self.model.model)
        self.usage.index=index
        started=time.perf_counter()
        try:
            result,usage=super().call(role,context)
            update("chat",index,status="completed",usage=usage,structured_output=result.model_dump(mode="json"),duration_ms=round((time.perf_counter()-started)*1000,2))
            return result,usage
        except Exception as exc:
            update("chat",index,status="failed",duration_ms=round((time.perf_counter()-started)*1000,2),**error_fields(exc))
            if "ratelimit" in type(exc).__name__.lower() or "authentication" in type(exc).__name__.lower():
                meter=read_meter();meter["halted"]=True;save_meter(meter)
            raise


def embedding(settings):
    provider=GeminiEmbeddingProvider(settings)
    actual_models=provider.client.models
    def embed_content(**kwargs):
        texts=kwargs["contents"]
        index=before("embedding",sum(len(text.encode()) for text in texts)+256,model=provider.model,inputs=len(texts))
        started=time.perf_counter()
        try:
            response=actual_models.embed_content(**kwargs)
            usage=response.usage_metadata.model_dump(mode="json",exclude_none=True) if response.usage_metadata else None
            update("embedding",index,status="completed",usage=usage,duration_ms=round((time.perf_counter()-started)*1000,2))
            return response
        except Exception as exc:
            update("embedding",index,status="failed",**error_fields(exc))
            if getattr(exc,"code",None) in {429,401,403}:
                meter=read_meter();meter["halted"]=True;save_meter(meter)
            raise
    # Retain ownership: genai.Client.__del__ closes its HTTP transport even while Models is referenced.
    provider.client=SimpleNamespace(models=SimpleNamespace(embed_content=embed_content),_sdk_owner=provider.client)
    return provider


def verified_settings():
    settings=Settings()
    if not (settings.zero_api_spend and settings.gemini_free_tier_confirmed and settings.chat_provider==settings.embedding_provider=="gemini" and
        settings.execution_mode=="dry_run" and settings.gemini_model in {"gemini-4-hydrogen","gemini-2.5-flash-lite","gemini-3.5-flash-lite"} and
        settings.ai_max_retries==0 and settings.opspilot_data_dir.resolve()==DATA):
        raise RuntimeError("Verification safety configuration mismatch")
    os.environ["LANGSMITH_TRACING"]="false"
    os.environ["LANGCHAIN_TRACING_V2"]="false"
    return settings


def create_app():
    from opspilot.api import create_app as factory
    import opspilot.workflow.graph as graph
    settings=verified_settings()
    graph.provider_for=embedding  # Real provider with metering, not a test double.
    logging.getLogger("httpx").setLevel(logging.CRITICAL)
    logging.getLogger("google").setLevel(logging.CRITICAL)
    return factory(settings,agents=PacedAgents(settings))


def ingestion_and_evaluation():
    settings=verified_settings()
    provider=embedding(settings)
    index=KnowledgeIndex(DATA/"knowledge",provider)
    try:
        first=index.ingest(settings.opspilot_knowledge_dir)
        count=len(read_meter()["embedding"])
        second=index.ingest(settings.opspilot_knowledge_dir)
        assert len(read_meter()["embedding"])==count and second["embedded_chunks"]==0
        index.close()
        index=KnowledgeIndex(DATA/"knowledge",provider)
        assert index.status()["ready"]
        latency=[]
        retrieve=index.retrieve
        def timed(query,**kwargs):
            started=time.perf_counter();result=retrieve(query,**kwargs)
            latency.append({"mode":kwargs.get("mode","hybrid"),"duration_ms":round((time.perf_counter()-started)*1000,2)})
            return result
        index.retrieve=timed
        report=evaluate(index,"evals/retrieval.json")
        report.update(ingestion=first,idempotent_ingestion=second,persistent_reconstruction=True,retrieval_latency=latency)
        (ROOT/"docs/retrieval-evaluation-gemini-live.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps({"ingestion":first,"idempotent_embedding_calls":0,"evaluation":{
            mode:{key:value for key,value in result.items() if key!="details"} for mode,result in report["modes"].items()}},indent=2),flush=True)
    finally:
        index.close()


def workflow(resume_id=None):
    settings=verified_settings()
    meter=read_meter()
    if (not resume_id and len(meter["chat"])+11>20) or meter["halted"]:
        raise RuntimeError("Insufficient reserved chat quota for a complete workflow")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    base=f"http://127.0.0.1:{port}"
    command=[sys.executable,"-m","uvicorn","scripts.live_gemini_verify:create_app","--factory","--host","127.0.0.1","--port",str(port),"--workers","1"]
    def stop(process):
        if os.name=="nt":
            subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
        else: process.terminate()
        process.wait(timeout=15)
        for _ in range(50):
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1",port))!=0:return
            time.sleep(.1)
        raise RuntimeError("Backend port did not close")
    def start():
        process=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(120):
            if process.poll() is not None: raise RuntimeError("Backend startup failed")
            try:
                if httpx.get(base+"/health",timeout=1,trust_env=False).status_code==200:return process
            except httpx.TransportError: pass
            time.sleep(.25)
        stop(process);raise RuntimeError("Backend readiness timeout")
    headers={"Authorization":"Bearer "+settings.app_auth_token.get_secret_value()}
    report={"agent_mode":"live","execution_mode":"dry_run","chat_model":settings.gemini_model,"embedding_model":settings.gemini_embedding_model}
    if resume_id:
        # Retry only a checkpointed failed node, retaining successful prior agent output.
        from opspilot.workflow.graph import WorkflowService
        knowledge=KnowledgeIndex(DATA/"knowledge",embedding(settings))
        service=WorkflowService(DATA,PacedAgents(settings),knowledge=knowledge,settings=settings)
        try:
            prior=service.get(resume_id)
            if prior.status!="failed":raise RuntimeError("Only a failed checkpoint may be retried here")
            pending=service.graph.get_state(service.config(resume_id)).next
            reserve=2*(3-prior.state.get("revisions",0)) if pending==("planning",) else 11
            if len(read_meter()["chat"])+reserve>20:
                raise RuntimeError("Insufficient reserved quota for the remaining checkpoint path")
            service.invoke(resume_id,None)
        finally:service.close()
        report["recovered_from_transient_failure"]=True
    with httpx.Client(base_url=base,headers=headers,timeout=900,trust_env=False) as client:
        process=start()
        started=time.perf_counter()
        try:
            response=client.get("/workflows/"+resume_id) if resume_id else client.post("/workflows",json={"title":"Synthetic Aurora API latency after deployment",
                "description":"Fictional Aurora API shows elevated p95 latency and intermittent HTTP 503 responses after demo release aurora-57. Customer impact is unverified. Coordinate incident triage and propose investigation. A rollback has been suggested but has not been authorized or performed; record required approvals before any production change.","service":"Aurora API"})
            response.raise_for_status();view=response.json()
            report.update(workflow_id=view["workflow_id"],initial_status=view["status"],initial_hash=view["pending_action_hash"],
                initial_duration_ms=round((time.perf_counter()-started)*1000,2),state=view["state"],events=view["events"],no_preapproval_execution=view["execution"] is None)
        finally: stop(process)
        if view["status"]=="awaiting_approval":
            # Deterministic validation, not model rewriting or fake output.
            from opspilot.knowledge.grounding import execution_gate
            from opspilot.schemas import action_hash
            execution_gate(view["state"])
            assert action_hash(view["state"]["plan"]["action"])==view["pending_action_hash"]
            process=start()
            try:
                restored=client.get("/workflows/"+view["workflow_id"]).json()
                assert restored["pending_action_hash"]==view["pending_action_hash"]
                outcome=client.post("/workflows/"+view["workflow_id"]+"/decision",json={"decision":"approved","action_hash":restored["pending_action_hash"],"comment":"Inspected synthetic live-AI plan; authorize dry-run recording only."})
                outcome.raise_for_status();done=outcome.json()
                duplicate=client.post("/workflows/"+view["workflow_id"]+"/decision",json={"decision":"approved","action_hash":restored["pending_action_hash"]})
                report.update(restart_recovery=True,port_closed_before_restart=True,final_status=done["status"],execution=done["execution"],
                    duplicate_approval_http_status=duplicate.status_code,events=done["events"])
                assert done["status"]=="completed" and done["execution"]["status"]=="simulated" and duplicate.status_code==409
            finally: stop(process)
    (ROOT/"docs/live-gemini-workflow.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({key:value for key,value in report.items() if key not in {"state","events"}},indent=2),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument("step",choices=["ingest-evaluate","workflow"]);parser.add_argument("--resume");args=parser.parse_args()
    try:
        ingestion_and_evaluation() if args.step=="ingest-evaluate" else workflow(args.resume)
    except Exception as exc:
        print(json.dumps({"status":"blocked",**error_fields(exc)}),flush=True)
        raise SystemExit(1)


if __name__=="__main__":main()
