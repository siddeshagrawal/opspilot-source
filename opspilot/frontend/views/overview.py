from collections import Counter
import streamlit as st
from opspilot.frontend.components import header,navigate,badge,bars,journey
from opspilot.frontend.presentation import human

def render(client):
    header("OpsPilot / Operations command centre","Intelligence moves. You stay in control.","Turn incident signals into evidence-backed response plans. Independent review and your approval stand between reasoning and action.")
    if getattr(client,'role','operator')=='reviewer':
        if getattr(client.settings,'public_guest_demo',False):
            from opspilot.frontend.landing import scenario_cards
            st.subheader('Explore four controlled outcomes')
            scenario_cards()
        deterministic=getattr(getattr(client,'settings',None),'opspilot_mode',None)=='deterministic'
        st.info("Start here: open 'Clarification, revision and simulated receipt', then inspect its agent timeline, evidence, independent review and revision history. These are deterministic demonstration fixtures; no live model is running." if deterministic else "Start here: open an incident, follow its recorded agent timeline, then inspect evidence, risk review and the execution receipt. This is read-only history; recorded live reasoning is not running now.")
    if getattr(client,'role','operator')=='operator':
        st.button("+ New incident",type="primary",on_click=navigate,args=("New Incident",))
    rows=client.workflows();counts=Counter(w["status"] for w in rows)
    for col,key,label,value in zip(st.columns(4),["total","approval","completed","failures"],["Total workflows","Awaiting approval","Completed","Blocked / failed"],[len(rows),counts["awaiting_approval"],counts["completed"],counts["blocked"]+counts["failed"]]):
        with col:
            with st.container(key="kpi_"+key):st.metric(label,value)
    st.write("")
    left,right=st.columns([2.15,1])
    with left:
        st.subheader("Incident queue")
        if not rows:st.info("Your operations queue is clear. Submit a synthetic incident to begin.")
        for w in rows[:7]:
            with st.container(border=True):
                req=w["state"].get("request",{});a,b=st.columns([5,1])
                with a:
                    st.markdown("**"+req.get("title","Untitled incident")+"**")
                    st.caption(req.get("service","Unknown service")+" · "+human(w["state"].get("classification",{}).get("severity","Unclassified"))+" · "+w["workflow_id"][:8]);badge(w["status"])
                with b:st.button("Open",key="open_"+w["workflow_id"],on_click=navigate,args=("Workflow Workspace",w["workflow_id"]))
    with right:
        st.subheader("Execution outcomes")
        results=[w for w in rows if w.get("execution")]
        for w in results[:4]:
            e=w["execution"]
            with st.container(border=True):
                st.write("GitHub issue #"+str(e["issue_number"])+" confirmed" if e["status"]=="succeeded" and e["mode"]=="github" else human(e["status"]))
                st.caption("Human-authorized coordination issue" if e["status"]=="succeeded" else e["message"])
        if not results:st.caption("No actions recorded. Every execution requires approval.")
        st.subheader("Severity distribution")
        severity=Counter(w["state"].get("classification",{}).get("severity","unclassified") for w in rows)
        if severity:bars(dict(severity))
        else:st.caption("No classifications recorded yet.")
    st.caption("CONTROLLED BY DESIGN · This describes the workflow, not live agent activity.")
    journey()
