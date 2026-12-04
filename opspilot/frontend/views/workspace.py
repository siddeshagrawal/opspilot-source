from html import escape
from urllib.parse import urlparse
import streamlit as st
from opspilot.frontend.components import header,badge,bullets,facts,pipeline,evidence_badges,table
from opspilot.frontend.presentation import human,receipt_data,revision_changes
from opspilot.frontend.client import APIError

STAGES=[("intake","Intake"),("knowledge_query","Knowledge queries"),("retrieval","Retrieval"),("evidence_assessment","Evidence assessment"),("planning","Planning"),("reviewing","Risk review"),("approval","Human approval"),("execute","Execution"),("reporting","Reporting")]

def decide(client,view,decision,comment):
    try:
        if view['state'].get('interactive'):
            client.interaction(view['workflow_id'],{'workflow_id':view['workflow_id'],'decision':decision,'action_hash':view['pending_action_hash'],'generation':view['state'].get('decision_generation',0),'comment':comment})
        else:client.decision(view["workflow_id"],decision,view["pending_action_hash"],comment)
        st.session_state["decision_notice"]="Decision recorded. Persisted state refreshed."
    except APIError as exc:st.session_state["decision_notice"]=str(exc)

def approval(client,view):
    state=view["state"];action=state.get("plan",{}).get("action",{})
    pending=view["status"]=="awaiting_approval" and bool(view.get("pending_action_hash"))
    st.subheader("Your authorization is required" if pending else "Reviewed action and decision")
    if state.get("interactive"):st.caption("Decision generation "+str(state.get("decision_generation",0))+" · Human revisions "+str(state.get("human_revisions",0)))
    if not action:st.caption("No proposed action exists.");return
    with st.container(border=True):
        real=action.get("execution_mode")=="github"
        if real and pending:st.warning("REAL EXTERNAL WRITE · Approval will create one GitHub coordination issue. It does not authorize infrastructure changes.")
        elif real:st.info("REAL EXECUTION · The recorded outcome is shown in the execution receipt.")
        else:st.info("SIMULATION ONLY · A dry-run records the action locally. It creates no GitHub issue.")
        facts({"What happens":"Create a GitHub issue" if real else "Record a simulated ticket","Repository" if real else "Destination":f"{action.get('github_owner')}/{action.get('github_repo')}" if real else action.get("target","Local ledger"),"Policy review":state.get("review",{}).get("verdict","not reviewed")})
        st.markdown("### "+action.get("title",""))
        with st.expander("Full proposed issue body"):st.code(action.get("body",""),language=None,wrap_lines=True)
        evidence_badges(action.get("evidence_ids",[]),state.get("evidence",[]))
        with st.expander("Exact payload and approval binding"):
            st.json(action);st.code(view.get("pending_action_hash") or state.get("approval",{}).get("action_hash","No pending hash"),wrap_lines=True)
        comment=st.text_input("Decision note",key="decision_note_"+view["workflow_id"]+"_"+str(state.get("decision_generation",0)),disabled=not pending)
        confirmed=st.checkbox("I inspected the exact payload and authorize creating this real GitHub issue.",key="confirm_"+view["workflow_id"]+"_"+str(state.get("decision_generation",0)),disabled=not pending) if real else True
        a,b=st.columns(2)
        a.button("Approve real issue" if real else "Approve dry-run",type="primary",disabled=not pending or not confirmed,on_click=decide,args=(client,view,"approved",comment),width="stretch")
        b.button("Reject action",disabled=not pending,on_click=decide,args=(client,view,"rejected",comment),width="stretch")

def clarification(client,view):
    request=view.get('active_interrupt') or {}
    st.subheader("Information required before proceeding")
    st.info("Only material incident facts are requested. Answers are user-provided facts, not change authorization.")
    with st.form('clarification_'+request.get('clarification_id',view['workflow_id'])):
        answers={};unavailable=[]
        for question in request.get('questions',[]):
            key=question['question_id'];st.write(question['question']);st.caption(question['why'])
            if question.get('options'):st.caption('Options: '+', '.join(question['options']))
            value=st.text_input('Answer: '+key,max_chars=1200,key=request['clarification_id']+key)
            unknown=st.checkbox('Information unavailable: '+key,key=request['clarification_id']+key+'_unknown')
            if unknown:unavailable.append(key)
            elif value.strip():answers[key]=value.strip()
        if st.form_submit_button('Submit answers and resume',type='primary'):
            client.answer(view['workflow_id'],{'workflow_id':view['workflow_id'],'clarification_id':request['clarification_id'],'answers':answers,'unavailable':unavailable})
            st.rerun(scope='app')


def request_changes(client,view):
    active=view.get('active_interrupt') or {}
    if 'request_changes' not in active.get('available_decisions',[]):return
    with st.expander('Request Changes'):
        st.caption('Invalidates this approval. The revised proposal must pass independent review and receive fresh authorization.')
        with st.form('revision_'+view['workflow_id']+'_'+str(active.get('generation',0))):
            instruction=st.text_area('Revision feedback',max_chars=2000)
            scope=st.selectbox('What changes?', ['plan','facts','evidence'],format_func=lambda v:{'plan':'Response plan only','facts':'Incident facts (refresh classification and evidence)','evidence':'Additional policy or evidence requirements'}[v])
            service=st.text_input('Updated affected service (facts only)',max_chars=200)
            description=st.text_area('Updated incident description (facts only)',max_chars=8000)
            if st.form_submit_button('Request changes and re-review'):
                if len(instruction.strip())<3:st.error('Provide specific revision feedback.');return
                feedback={'instruction':instruction.strip(),'scope':scope}
                if scope=='facts':
                    if service.strip():feedback['service']=service.strip()
                    if description.strip():feedback['description']=description.strip()
                client.interaction(view['workflow_id'],{'workflow_id':view['workflow_id'],'decision':'request_changes','action_hash':view['pending_action_hash'],'generation':active.get('generation',0),'feedback':feedback})
                st.rerun(scope='app')


def receipt(view):
    data=receipt_data(view);result=data["result"]
    if not result:return
    if data["confirmed"]:
        st.html('<section class="receipt"><div class="eyebrow">CONFIRMED EXTERNAL EXECUTION</div><h2>GitHub issue #'+escape(str(result.get("issue_number")))+' created</h2><p><strong>'+escape(data["title"])+'</strong></p><p>'+escape(data["repository"])+'</p><p>Recorded response: HTTP '+escape(str(result.get("http_status") or "not recorded"))+' · Human authorization: '+('approved' if data["authorized"] else 'not available in workflow state')+'</p><small>No infrastructure remediation was performed.</small></section>')
        url=result.get("issue_url");parsed=urlparse(url or "")
        if parsed.scheme=="https" and parsed.hostname=="github.com":st.link_button("Open confirmed GitHub issue",url)
    elif result["status"]=="simulated":
        st.subheader("SIMULATED EXECUTION")
        st.info("Dry-run recorded successfully. No GitHub issue was created and no infrastructure was changed.")
    elif result["status"] in {"unknown","in_flight"}:
        st.warning("External outcome is uncertain. Do not authorize a second write. Inspect the persisted attempts and reconcile the existing action.")
    elif result["status"]=="failed":st.error("External execution failed. "+result.get("message","Review the recorded failure category."))
    else:st.info("Execution status: "+human(result["status"]))
    with st.expander("Execution receipt · technical details"):
        st.json(result);st.json({"workflow_id":view["workflow_id"],"action_hash":view["state"].get("action_hash"),"approval":view["state"].get("approval"),"attempts":view.get("execution_attempts",[])})

def render(client):
    rows=client.workflows()
    if not rows:header("Operations / Workspace","No incident selected.","Create an incident to see its evidence, response plan and approval console.");return
    ids=[w["workflow_id"] for w in rows];labels={w["workflow_id"]:w["state"].get("request",{}).get("title",w["workflow_id"])+" · "+w["workflow_id"][:8] for w in rows}
    selected=st.session_state.get("workflow_id",ids[0]);selected=selected if selected in ids else ids[0]
    pick,refresh=st.columns([5,1],vertical_alignment="bottom")
    with pick:identifier=st.selectbox("Workflow history",ids,index=ids.index(selected),format_func=labels.get)
    with refresh:st.button("Refresh",help="Reload this workflow from persisted backend state.")
    st.session_state["workflow_id"]=identifier
    st.query_params["workflow"]=identifier
    current=next(w for w in rows if w['workflow_id']==identifier)
    active=bool(current.get('job') and current['job']['status'] in {'queued','running'})
    st.session_state['polling_'+identifier]=active
    st.fragment(run_every=1 if active else None)(_render_workflow)(client,identifier)


def _render_workflow(client,identifier):
    cursor=st.session_state.get('cursor_'+identifier,0)
    progress=client.progress(identifier,cursor)
    st.session_state['cursor_'+identifier]=progress['cursor']
    if st.session_state.get('polling_'+identifier) and (not progress.get('job') or progress['job']['status'] not in {'queued','running'}):
        st.session_state['polling_'+identifier]=False
        st.rerun(scope='app')
    view=client.workflow(identifier);state=view["state"];req=state.get("request",{});classification=state.get("classification",{});plan=state.get("plan",{});review=state.get("review",{})
    header("Incident command centre",req.get("title","Incident"),req.get("description",""))
    badge(view["status"])
    facts({"Service":req.get("service","Unknown"),"Severity":classification.get("severity","pending"),"Classification":classification.get("category","pending"),"Reasoning":view["mode"],"Execution":view["execution_mode"]})
    st.caption("Workflow "+identifier)
    if view.get('job'):
        st.caption("Durable job: "+human(view['job']['status'])+" · "+view['job']['id'])
    if view['status'] in {'queued','running'}:st.info("Actual persisted activity updates automatically while agents run. You may leave and reopen this workflow.")
    pipeline(view)
    operator=getattr(client,"role","operator")=="operator"
    if view.get('recovery',{}).get('eligible') and operator:
        st.warning("Reasoning interrupted or temporarily unavailable. Retry resumes the last valid checkpoint; it does not authorize execution.")
        reason=st.text_input("Recovery reason",value="Retry after temporary provider interruption",key='retry_reason_'+identifier)
        if st.button("Retry reasoning safely",disabled=not reason.strip(),key='retry_'+identifier):
            client.retry(identifier,reason);st.rerun(scope='app')
    elif view['status'] in {'failed','interrupted'}:
        st.caption("This failure cannot be retried safely here, or the retry limit was reached. Inspect the outcome; start a fresh workflow if appropriate.")
    if "decision_notice" in st.session_state:st.info(st.session_state.pop("decision_notice"))
    if view["status"]=="failed":st.error("Workflow failed. No approval is implied. Inspect the recorded failure events. Refresh history before retrying a timed-out request.")
    if view["status"]=="blocked":st.warning(state.get("report") or "Execution blocked by evidence or policy safeguards. Inspect risk review and assessment.")
    if view["status"]=="rejected":st.info("Human decision: rejected. No action authorized.")
    receipt(view)
    if view["status"]=="awaiting_clarification" and operator:clarification(client,view)
    if view["status"]=="awaiting_approval" and operator:
        approval(client,view);request_changes(client,view)
    with st.expander('Clarification and human revision history'):
        for item in state.get('clarification_history',[]):
            st.write('Clarification round '+str(item['request']['round'])+' · User-provided, unverified facts')
            for question in item['request']['questions']:
                st.write(question['question']+': '+item['response']['answers'].get(question['question_id'],'Unavailable'))
        table([{'Generation':item['generation'],'Decision':human(item['decision']['decision'])} for item in state.get('approval_history',[])])
        with st.expander('Original incident and complete interaction records'):
            st.json({'original_incident':state.get('original_request',req),'clarifications':state.get('clarification_history',[]),'approvals':state.get('approval_history',[])})
        for revision in state.get('human_revision_history',[]):
            st.write('Human revision '+str(revision['revision']));st.write(revision['feedback']['instruction'])
            changes=revision_changes(revision)
            if changes:table(changes)
            else:st.caption('No action-field changes recorded for this revision.')
            st.caption('Summary excerpts only. Inspect complete technical records for the exact historical payload and review.')
            with st.expander('Complete revision differences and review (technical)'):
                old=revision['original_plan']['action'];new=revision.get('revised_plan',{}).get('action',{})
                st.json({'changed_action_fields':{k:{'before':old.get(k),'after':new.get(k)} for k in sorted(set(old)|set(new)) if old.get(k)!=new.get(k)},'review':revision.get('review'),'evidence_ids':revision.get('evidence_ids',[])})
    if not operator:st.info('Authenticated reviewer · read-only. Operator actions are enforced by the backend.')
    with st.expander('Evidence intelligence · retrieval lanes and support assessment'):
        facts({'Retrieval lanes':len(state.get('evidence_lanes',[])),'Quarantined chunks':len(state.get('quarantined_evidence',[])),'Steps assessed':len(review.get('claim_support',[]))})
        table([{'Step':item.get('step_index',0)+1,'Assessment':human(item.get('support','uncertain')),'Reason':item.get('explanation','')} for item in review.get('claim_support',[])])
        with st.expander('Complete evidence intelligence records (technical)'):
            st.json({'lanes':state.get('evidence_lanes',[]),'quarantined_ids':state.get('quarantined_evidence',[]),'claim_assessments':review.get('claim_support',[])})
        st.caption('Citation IDs and exact quotes are programmatically checked. Semantic support is model-assessed; deterministic mode verifies plumbing only.')
    lifecycle_panel(client,view,operator)
    tabs=st.tabs(["Response plan","Evidence explorer","Risk & compliance","Agent timeline","Execution & payload"])
    with tabs[0]:
        st.subheader("Recommended response");st.write(plan.get("rationale","Planning has not completed."))
        for i,step in enumerate(plan.get("grounded_steps",[]),1):
            with st.container(border=True):
                st.write(f"{i:02d} · "+step["recommendation"]);evidence_badges(step["evidence_ids"],state.get("evidence",[]))
        with st.expander("Plan citation identifiers (technical)"):
            table([{"Citation ID":e.get("evidence_id"),"Source":e.get("source")} for e in plan.get("evidence",[])])
        facts({"Owner / escalation":plan.get("action",{}).get("owner","Not assigned"),"Impact":plan.get("action",{}).get("impact","Not verified")})
        a,b=st.columns(2)
        with a:st.subheader("Assumptions");bullets(plan.get("assumptions",[]))
        with b:st.subheader("Outstanding information");bullets(plan.get("missing_information",[]))
    with tabs[1]:
        assessment=state.get("assessment",{})
        st.write("Evidence sufficient: "+str(assessment.get("sufficient","not assessed")));st.write(assessment.get("explanation",""))
        bullets(assessment.get("missing_information",[]),"No evidence gaps recorded.");bullets(assessment.get("conflicts",[]),"No conflicts recorded.")
        for item in state.get("evidence",[]):
            kind={"policy":"BINDING POLICY","runbook":"ADVISORY RUNBOOK","historical":"HISTORICAL CASE"}.get(item["document_type"],item["document_type"])
            with st.expander(kind+" · "+item["title"]+" / "+item["section"]):
                st.caption("Version "+item["version"]+" · "+item["source_path"])
                st.code(item["text"],language=None,wrap_lines=True)
                with st.expander("Citation and retrieval metadata"):
                    st.code(item["evidence_id"],wrap_lines=True);st.json({k:v for k,v in item.items() if k not in {"text","title","source_path"}})
        if not state.get("evidence"):st.caption("No retrieved evidence recorded.")
    with tabs[2]:
        st.subheader("Independent review: "+review.get("verdict","pending"));st.write(review.get("feedback",""))
        st.write("Mandatory findings");bullets(review.get("mandatory_violations",[]))
        st.write("Risks");bullets(review.get("risks",[]));evidence_badges(review.get("evidence_ids",[]),state.get("evidence",[]))
        st.write("Planning revisions: "+str(state.get("revisions",0))+" / 2")
        for i,revision in enumerate(state.get("revision_history",[]),1):
            prior=revision.get("review",{})
            with st.expander(f"Review pass {i} · "+human(prior.get("verdict","not recorded"))):
                st.write(prior.get("feedback",""));bullets(prior.get("mandatory_violations",[]),"No mandatory violations in this review pass.")
                with st.expander("Complete revision record"):st.json(revision)
    with tabs[3]:
        st.caption("Persisted backend activity. Repeated node events may reflect recovery or revisions; no simulated streaming.")
        for key,label in STAGES:
            events=[e for e in view["events"] if e["node"]==key]
            with st.expander(label+" · "+(human(events[-1]["status"]) if events else "not reached"),expanded=bool(events and events[-1]["status"]=="failed")):
                for e in events:
                    st.write(human(e["status"])+" · "+e["timestamp"])
                    if e.get("duration_ms") is not None:st.caption(f"Duration: {e['duration_ms']:.0f} ms")
                    if e.get("token_usage"):facts({human(k):f"{v:,}" for k,v in e["token_usage"].items()})
                    if e.get("detail"):st.text(e["detail"])
                    if e.get("metadata"):st.json(e["metadata"])
        st.caption("Model identity is shown only when recorded for this workflow. Current configuration is not historical provenance.")
        with st.expander("Workflow lifecycle / retrieval rounds"):
            st.json([e for e in view["events"] if e["node"] not in dict(STAGES)]);st.json(state.get("retrieval_history",[]))
    with tabs[4]:
        result=view.get("execution")
        if not result:st.caption("No execution record. Nothing has been performed by the executor.")
        if result and result["status"] in {"unknown","in_flight"}:
            if operator and st.button("Inspect / reconcile outcome (no creation)"):client.reconcile(identifier);st.rerun()
        table([{"Operation":human(a.get("operation",a.get("kind","Recorded attempt"))),"Status":human(a.get("status","Not recorded")),"HTTP response":a.get("http_status","Not recorded")} for a in view.get("execution_attempts",[])])
        with st.expander("Persisted execution attempts (technical)"):st.json(view.get("execution_attempts",[]))
        if view["status"]!="awaiting_approval":
            with st.expander("Reviewed payload and decision history"):approval(client,view)


def lifecycle_panel(client,view,operator):
    with st.expander('Incident lifecycle · coordination checklist and closure draft'):
        identifier=view['workflow_id'];data=client.lifecycle(identifier)
        st.caption(data['recovery_verification'])
        if data['last_sync'] and not data['last_sync']['success']:st.warning('Latest synchronization failed: '+str(data['last_sync']['failure'])+'. Last successful observation remains below.')
        if data['last_success']:
            observed=data['last_success'];st.write('Last observed issue state: '+observed['payload']['state'])
            st.caption('Observed at '+observed['observed_at']+' · Remote updated '+observed['payload']['updated_at'])
            st.json(observed['payload'])
        if operator and (view.get('execution') or {}).get('status')=='succeeded' and (view.get('execution') or {}).get('mode')=='github':
            if st.button('Sync confirmed GitHub issue (read only)',key='sync_'+identifier):client.sync_issue(identifier);st.rerun(scope='app')
        for task in data['tasks']:
            st.write(('Superseded recommendation' if not task.get('active',True) else 'Human-confirmed complete' if task['status']=='completed' else 'AI recommendation · pending')+' · '+task['step'])
            if task.get('note'):st.caption('Operator note: '+task['note'])
            if operator and task.get('active',True):
                with st.form('task_'+task['id']):
                    status=st.selectbox('Local coordination status',['pending','completed'],index=int(task['status']=='completed'))
                    note=st.text_input('Completion/progress note',value=task['note'],max_chars=2000)
                    if st.form_submit_button('Save local progress'):
                        if not note.strip():st.error('Record a specific operator note.')
                        else:client.task(identifier,task['id'],status,note);st.rerun(scope='app')
        with st.expander('Remote observations and local task history'):st.json({'observations':data['observations'],'task_history':data['task_history']})
        with st.expander('Evidence-backed closure draft · not verified recovery'):st.json(client.closure(identifier))
