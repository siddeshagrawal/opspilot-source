"""Pure presentation projections. Never infer model identity from today's configuration."""
import json
from difflib import SequenceMatcher
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]


def revision_changes(revision):
    """Bounded display-only differences; the complete original record remains authoritative."""
    before=(revision.get('original_plan') or {}).get('action',{})
    after=(revision.get('revised_plan') or {}).get('action',{})
    rows=[]
    def brief(value):
        text=', '.join(map(str,value)) if isinstance(value,list) else str(value if value is not None else 'Not set')
        return text if len(text)<=300 else text[:297]+'…'
    for field in sorted(set(before)|set(after)):
        old,new=before.get(field),after.get(field)
        if old==new:continue
        if field=='body' and isinstance(old,str) and isinstance(new,str):
            old_lines,new_lines=old.splitlines(keepends=True),new.splitlines(keepends=True)
            changes=[(''.join(old_lines[i:j]),''.join(new_lines[k:l])) for tag,i,j,k,l in SequenceMatcher(None,old_lines,new_lines).get_opcodes() if tag!='equal']
            old=' | '.join(a.strip() or '(added)' for a,b in changes)
            new=' | '.join(b.strip() or '(removed)' for a,b in changes)
        rows.append({'Field':field.replace('_',' ').capitalize(),'Before':brief(old),'After':brief(new)})
    return rows
GROUPS=[("Intake",("intake",)),("Knowledge & retrieval",("knowledge_query","retrieval")),("Evidence assessment",("evidence_assessment",)),("Planning",("planning",)),("Independent review",("reviewing",)),("Human approval",("approval",)),("Execution & report",("execute","reporting"))]

LABELS={"awaiting_approval":"Awaiting your approval","dry_run":"Dry-run","github":"Real GitHub execution","live":"Live AI","deterministic":"Deterministic demo","reconciliation_required":"Outcome uncertain","simulated":"Simulated","succeeded":"Confirmed success","completed":"Completed","blocked":"Blocked by safeguards","failed":"Failed","rejected":"Rejected","running":"In progress","acceptable":"Acceptable","revise":"Revision requested"}
LABELS.update({"awaiting_clarification":"Information required","request_changes":"Changes requested","low":"Low","medium":"Medium","high":"High","critical":"Critical","performance":"Performance","availability":"Availability","security":"Security","other":"Other","policy":"Binding policy","runbook":"Advisory runbook","historical":"Historical case"})
def human(value):return LABELS.get(str(value),str(value).replace("_"," "))

def model_records(view):
    # This artifact names one specific workflow and records actual SDK response identities.
    path=ROOT/"docs/milestone4-verification.json"
    if not path.exists():return {}
    report=json.loads(path.read_text(encoding="utf-8"))
    if report.get("workflow_id")!=view["workflow_id"]:return {}
    mapping={"planner":"planning","reviewer":"reviewing","knowledge_assess":"evidence_assessment","knowledge_query":"knowledge_query","intake":"intake"}
    return {mapping[r["role"]]:r["response_model"] for r in report.get("fresh_workflow",{}).get("latency_ms",[]) if r.get("response_model")}

def pipeline_data(view):
    events=view.get("events",[]);state=view.get("state",{});models=model_records(view);output=[]
    for title,names in GROUPS:
        found=[e for e in events if e["node"] in names]
        completed=[e for e in found if e["status"]=="completed"]
        latest={name:next((e for e in reversed(found) if e["node"]==name),None) for name in names}
        status="Not reached";tone="pending"
        if any(e and e["status"]=="failed" for e in latest.values()):status,tone="Failed","failed"
        elif any(e and e["status"]=="started" for e in latest.values()):status,tone="In progress","active"
        elif completed:status,tone="Completed","completed"
        if "approval" in names:
            decision=state.get("approval",{}).get("decision")
            if decision:status,tone=("Approved","completed") if decision=="approved" else ("Rejected","blocked")
            elif view["status"]=="awaiting_approval":status,tone="Your decision","active"
        if view["status"]=="blocked":
            stop="reviewing" if state.get("review") else "evidence_assessment"
            if stop in names:status,tone="Blocked","blocked"
        if "execute" in names:
            result=view.get("execution")
            if result:
                status={"succeeded":"GitHub confirmed","simulated":"Simulated","failed":"Execution failed","unknown":"Uncertain","in_flight":"Uncertain"}.get(result["status"],human(result["status"]))
                tone="completed" if result["status"] in {"succeeded","simulated"} else "failed" if result["status"]=="failed" else "active"
            elif completed:status,tone="Report ready / no action","pending"
        durations=[e["duration_ms"] for e in completed if e.get("duration_ms") is not None]
        usages=[e["token_usage"] for e in completed if e.get("token_usage") and "total_tokens" in e["token_usage"]]
        identities={e.get("metadata",{}).get("model_name") or e.get("metadata",{}).get("model") or models.get(e["node"]) for e in completed}
        identities.discard(None)
        notes=[]
        if "knowledge_query" in names and "retrieval_round" in state:notes.append(f"Retrieval retries: {state['retrieval_round']} / 1")
        if "planning" in names and "revisions" in state:notes.append(f"Plan revisions: {state['revisions']} / 2")
        if any(e["status"]=="failed" for e in found) and tone=="completed":notes.append("Recovered after recorded failure")
        output.append({"title":title,"status":status,"tone":tone,"duration_ms":sum(durations) if durations else None,"tokens":sum(u["total_tokens"] for u in usages) if usages else None,"model":", ".join(sorted(identities)) if identities else ("Rule-based demo" if view.get("mode")=="deterministic" and completed and any(n in names for n in ("intake","knowledge_query","planning","reviewing","evidence_assessment")) else None),"notes":notes,"boundary":"approval" in names})
    return output

def receipt_data(view):
    result=view.get("execution") or {};state=view.get("state",{});action=state.get("plan",{}).get("action",{})
    confirmed=result.get("mode")=="github" and result.get("status")=="succeeded" and bool(result.get("issue_id"))
    return {"confirmed":confirmed,"title":action.get("title",state.get("request",{}).get("title","Incident")),"repository":"/".join(str(action.get(k) or "") for k in ("github_owner","github_repo")),"authorized":state.get("approval",{}).get("decision")=="approved","result":result}
