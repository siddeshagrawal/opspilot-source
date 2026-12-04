"""Milestone 4A verification. No approval or external create command is provided."""
import argparse
import json
import logging
from pathlib import Path
from time import perf_counter
import httpx
from opspilot.config import Settings
from scripts import live_gemini_verify as paced

ROOT=Path(__file__).resolve().parents[1]
paced.METER=ROOT/"data-gemini-live/milestone4-usage.json"
paced.CHAT_CAP=30  # Explicit 4A ceiling under the confirmed 500/day free quota.

def save(name,value):
    (ROOT/"docs"/name).write_text(json.dumps(value,indent=2)+"\n",encoding="utf-8")

def settings():
    s=Settings()
    if not(s.zero_api_spend and s.gemini_free_tier_confirmed and s.chat_provider==s.embedding_provider=="gemini" and s.gemini_model=="gemini-3.5-flash-lite" and s.ai_max_retries==0):
        raise RuntimeError("Confirmed zero-spend Gemini configuration required")
    return s

def preflight():
    s=settings()
    report={"token":"configured" if s.github_token else "missing","destination":f"{s.github_owner}/{s.github_repo}","external_writes":0,"checks":[]}
    if not s.github_token or not s.github_owner or not s.github_repo:
        report["ready"]=False;save("github-preflight-4a.json",report);return report
    logging.getLogger("httpx").setLevel(logging.WARNING)
    headers={"Authorization":"Bearer "+s.github_token.get_secret_value(),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2026-03-10","User-Agent":"OpsPilot-preflight"}
    try:
        with httpx.Client(base_url="https://api.github.com",headers=headers,timeout=s.github_timeout,trust_env=False,follow_redirects=False) as client:
            data={}
            for name,path,params in [("authentication","/user",{}),("repository",f"/repos/{s.github_owner}/{s.github_repo}",{}),("issues_read",f"/repos/{s.github_owner}/{s.github_repo}/issues",{"per_page":1,"state":"all"})]:
                started=perf_counter();r=client.get(path,params=params)
                report["checks"].append({"name":name,"http_status":r.status_code,"duration_ms":round((perf_counter()-started)*1000,2)})
                if r.status_code!=200:
                    report.update(ready=False,failure_category={401:"authentication",403:"permission_or_rate_limit",404:"destination_unavailable"}.get(r.status_code,"read_failure"));break
                data[name]=r.json()
            else:
                repo=data["repository"]
                report.update(authenticated_login=data["authentication"]["login"],repository_id=repo["id"],full_name=repo["full_name"],repository_url=repo["html_url"],private=repo["private"],issues_enabled=repo["has_issues"],archived=repo["archived"],disabled=repo["disabled"],repository_permissions=repo.get("permissions",{}),fine_grained_token=s.github_token.get_secret_value().startswith("github_pat_"),issue_create_permission="NOT VERIFIED by read-only preflight; Issues write is required")
                report["ready"]=bool(report["private"] and report["issues_enabled"] and not report["archived"] and not report["disabled"] and report["full_name"].casefold()==report["destination"].casefold())
    except httpx.RequestError as exc:report.update(ready=False,failure_category=type(exc).__name__)
    save("github-preflight-4a.json",report);return report

def create_app():
    from opspilot.api import create_app as factory
    import opspilot.workflow.graph as graph
    s=settings()
    if s.execution_mode!="github":raise RuntimeError("4A verification backend requires explicit GitHub mode")
    report=json.loads((ROOT/"docs/github-preflight-4a.json").read_text())
    if not report.get("ready") or report["destination"]!=f"{s.github_owner}/{s.github_repo}":raise RuntimeError("Successful matching read-only preflight required")
    graph.provider_for=paced.embedding
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return factory(s,agents=paced.PacedAgents(s))

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("command",choices=["preflight"]);parser.parse_args()
    print(json.dumps(preflight(),indent=2))
