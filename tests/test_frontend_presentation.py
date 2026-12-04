import copy
import json
from pathlib import Path
from opspilot.frontend.presentation import pipeline_data,receipt_data

def view(status="awaiting_approval",events=None):
    return {"workflow_id":"presentation-test","mode":"live","status":status,"state":{"retrieval_round":1,"revisions":1},"events":events or [],"execution":None}

def event(node,status="completed",duration=10,usage=None):
    return {"node":node,"status":status,"duration_ms":duration,"token_usage":usage,"metadata":{}}

def test_pipeline_never_invents_time_tokens_or_model():
    stages=pipeline_data(view())
    assert stages[0]["status"]=="Not reached" and stages[0]["duration_ms"] is None and stages[0]["tokens"] is None and stages[0]["model"] is None
    assert stages[5]["status"]=="Your decision"

def test_pipeline_deduplicates_lifecycle_duration_and_reports_recorded_tokens():
    stages=pipeline_data(view(events=[event("knowledge_query",duration=50,usage={"total_tokens":12}),event("retrieval","retrieved",duration=200),event("retrieval",duration=202)]))
    assert stages[1]["duration_ms"]==252 and stages[1]["tokens"]==12
    assert stages[1]["model"] is None
    assert "Retrieval retries: 1 / 1" in stages[1]["notes"]

def test_pipeline_reports_recovery_and_does_not_hide_unresolved_failure():
    v=view(events=[event("planning","failed"),event("planning")]);stage=pipeline_data(v)[3]
    assert stage["status"]=="Completed" and "Recovered after recorded failure" in stage["notes"]
    v["events"].append(event("planning","failed"));assert pipeline_data(v)[3]["status"]=="Failed"

def test_blocked_reporting_is_not_external_execution():
    v=view("blocked",[event("reviewing"),event("reporting")]);v["state"]["review"]={"verdict":"blocked"}
    stages=pipeline_data(v);assert stages[4]["status"]=="Blocked"
    assert stages[6]["status"]=="Report ready / no action"

def test_receipt_requires_confirmed_github_result():
    v=view();v["execution"]={"mode":"dry_run","status":"simulated","issue_id":1}
    assert not receipt_data(v)["confirmed"]
    v["execution"]={"mode":"github","status":"unknown","issue_id":1}
    assert not receipt_data(v)["confirmed"]

def test_actual_verified_receipt_and_model_provenance():
    v=json.loads(Path("docs/live-workflow-github-completed.json").read_text(encoding="utf-8"))
    result=receipt_data(v);assert result["confirmed"] and result["authorized"] and result["result"]["issue_number"]==1
    assert result["repository"]=="siddeshagrawal/opspilot-demo-operations"
    stages=pipeline_data(v);assert all(stages[i]["model"]=="gemini-3.5-flash-lite" for i in range(5))
    assert stages[5]["status"]=="Approved" and stages[6]["status"]=="GitHub confirmed"

def test_evidence_titles_are_escaped(monkeypatch):
    from opspilot.frontend import components
    html=[];monkeypatch.setattr(components.st,"html",lambda value:html.append(value))
    components.evidence_badges(["known","unknown"],[{"evidence_id":"known","title":"<script>bad</script>","section":"A & B","document_type":"policy"}])
    assert "<script>" not in html[0] and "&lt;script&gt;" in html[0] and "Unresolved citation" in html[0]
