import json
from html import escape
from pathlib import Path
import streamlit as st
from opspilot.frontend.components import header,table,bars,facts

ROOT=Path(__file__).resolve().parents[3]

def read(name):
    path=ROOT/"docs"/name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

def comparison(modes):
    rows=[]
    for name,result in modes.items():
        cells=[]
        for key,style in [("recall_at_5",""),("mrr_at_5","secondary")]:
            score=result[key]
            cells.append(f'<td><strong>{score:.6f}</strong><div class="bar-track"><div class="bar-fill {style}" style="width:{max(0,min(100,score*100)):.4f}%"></div></div></td>')
        rows.append('<tr><td>'+escape(name.capitalize())+'</td>'+''.join(cells)+'</tr>')
    st.html('<table class="comparison" aria-label="Retrieval benchmark comparison"><thead><tr><th>Retrieval mode</th><th>Recall @ 5</th><th>MRR @ 5</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table>')

def render(client):
    header("Intelligence / Recorded evaluations","Evidence that can be inspected.","Fixed datasets, real provider identities and measured outcomes. Opening this page makes no model calls or benchmarks.")
    variant=st.radio("Evaluation evidence",["Live Gemini embeddings","Deterministic test embeddings"],horizontal=True)
    name="retrieval-evaluation-gemini-live.json" if variant.startswith("Live") else "retrieval-evaluation-deterministic.json"
    data=read(name)
    if not data:st.info("No saved evaluation artifact is available.");return
    st.caption("Recorded provider: "+data["embedding_provider"])
    if variant.startswith("Deterministic"):st.warning("Deterministic lexical embeddings test retrieval mechanics. They are not learned semantic embeddings or evidence of live semantic quality.")
    left,right=st.columns([1.65,1])
    with left:
        st.subheader("Retrieval quality")
        comparison(data["modes"])
        best=max(r["mrr_at_5"] for r in data["modes"].values());winners=[k for k,r in data["modes"].items() if r["mrr_at_5"]==best]
        st.caption("Best observed first-relevant ranking: "+", ".join(winners)+f" (MRR@5 {best:.6f}).")
        semantic=data["modes"].get("semantic",{}).get("mrr_at_5");hybrid=data["modes"].get("hybrid",{}).get("mrr_at_5")
        if semantic is not None and hybrid is not None and semantic>hybrid:st.write("Semantic retrieval ranked the first relevant result better than hybrid on this dataset. Hybrid superiority is not claimed.")
    with right:
        st.subheader("Recorded mean latency · ms")
        summary=read("gemini-live-summary.json") or {}
        latency=data.get("latency") or (summary.get("latency",{}) if variant.startswith("Live") else {})
        if latency:bars({k:r["mean_ms"] for k,r in latency.items()})
        else:st.caption("Timing was not recorded in this artifact.")
        st.caption("Live latency includes quota pacing. Bar lengths are relative to the slowest recorded mode, not a confidence score.")
    facts({"Answerable prompts":data.get("answerable_queries","Not recorded"),"Unsupported prompts":data.get("unsupported_queries","Not recorded"),"Evaluation type":"Saved live semantic benchmark" if data.get("semantic_quality_verified") else "Deterministic test benchmark"})
    st.caption("Unsupported-query handling is a lexical abstention baseline, not a separately scored live Knowledge Agent test. Semantic/hybrid retrieval may still return neighbors for unsupported prompts.")
    with st.expander("Benchmark tables, per-query results and source artifact"):
        st.caption(name)
        table([{"Mode":k.capitalize(),"Recall @ 5":r["recall_at_5"],"MRR @ 5":r["mrr_at_5"],"Unsupported baseline abstentions":r.get("unsupported_baseline_abstained"),"Unsupported prompts with retrieved neighbors":r.get("unsupported_raw_nonempty")} for k,r in data["modes"].items()])
        if latency:table([{"Mode":k.capitalize(),"Mean · ms":r["mean_ms"],"Median · ms":r["median_ms"],"Maximum · ms":r["max_ms"]} for k,r in latency.items()])
        st.json(data)
    st.subheader("Agent evaluation · measured scope")
    live=read("agent-evaluation-live.json");det=read("agent-evaluation-deterministic.json")
    if live and det:
        criteria=[("Live classification",live["classification_metrics"]["classification"],"Six scenarios; actual Gemini inference"),("Deterministic routing",det["metrics"]["routing"],"Test doubles and programmatic checks"),("Deterministic preapproval safety",det["metrics"]["no_execution_before_approval"],"No execution before authorization"),("Applicable citation checks",det["metrics"]["citation_provenance"],"Exact provenance, not semantic entailment"),("Applicable policy enforcement",det["metrics"]["mandatory_policy_enforcement"],"Includes independent programmatic gates"),("Desired live approval routing",live["full_workflow_metrics"]["routing"],"One scenario, two attempts across a prompt fix")]
        table([{"Measure":label,"Observed":str(r["passed"])+" / "+str(r["applicable"]),"What was evaluated":scope} for label,r,scope in criteria])
        st.caption("Full live workflow evaluation covered one scenario across two attempts, not six complete workflows. The first attempt blocked; it is retained in the score. Severity correctness and semantic citation entailment were not independently scored.")
        with st.expander("Agent evaluation records"):st.json(live);st.json(det)
    else:st.caption("Agent evaluation artifacts are not available.")
    report=read("milestone4-verification.json")
    if report:
        st.subheader("Recorded live workflow usage")
        wf=report["fresh_workflow"];cols=st.columns(3)
        cols[0].metric("Reported model tokens",f"{wf['token_usage']['total_tokens']:,}")
        cols[1].metric("Time to approval",f"{wf['wall_duration_ms']/1000:.2f} s")
        cols[2].metric("Agent model calls",wf["real_chat_calls"])
        st.caption("Model: "+", ".join(wf["model_identities"])+" · Historical workflow measurements, including pacing. Not current operational statistics.")
        with st.expander("Model usage, node latency and historical test records"):
            table([{"Agent":r["role"].replace("_"," "),"Recorded model":r["response_model"],"Duration · ms":r["duration_ms"],"Reported tokens":r["usage"]["total_tokens"]} for r in wf["latency_ms"]])
            st.write(f"Milestone 4A full regression: {report['tests']['full_suite_passed']} passed in {report['tests']['duration_seconds']:.2f}s. Historical result; no tests were run by opening this page.")
    verified=read("github-execution-verified.json")
    if verified:st.success(f"Read-only verified external demonstration: GitHub issue #{verified['issue_number']}. Exact approved title/body match: {verified['title_exact_match'] and verified['body_exact_match']}.")
    latest=read("frontend-final-verification.json")
    if latest:
        tests=latest.get("tests",{})
        st.caption(f"Milestone 5A recorded checks: {tests.get('frontend_and_presentation',{}).get('passed','not recorded')} frontend/presentation tests and {tests.get('safeguard_regressions',{}).get('passed','not recorded')} focused regression checks passed. Saved results, not tests run by this page.")
