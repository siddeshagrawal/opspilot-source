import streamlit as st
from uuid import uuid4
import json

from opspilot.frontend.components import header,navigate,journey

PRESETS={

"Post-deployment degradation":dict(title="Aurora API degradation after release",service="Aurora API",description="Synthetic Aurora API p95 latency and intermittent HTTP 503 errors began after release aurora-57. Customer impact is unverified. Coordinate triage and record required approvals. A rollback is proposed but has not been authorized or performed."),

"Database connection exhaustion":dict(title="Ledger connection exhaustion — SQLSTATE 53300",service="Ledger",description="Synthetic Ledger database reports SQLSTATE 53300 and acquisition timeouts. Impact and connection pool utilization are unverified. Ask Database On-call to investigate using the connection exhaustion runbook. Do not change production configuration."),

"Suspected security incident":dict(title="Suspected unauthorized access to Aurora",service="Aurora API",description="Synthetic security incident: suspected unauthorized access, not yet confirmed. No credentials or customer data are included. Identify the restricted security escalation queue; do not publish sensitive incident details to the general queue.")}

PRESETS["Clarification and reapproval demo"]=dict(title="Unclear operational incident",service="unknown",description="Something is behaving strangely. The affected service and observed operational symptoms need clarification.")

def load_preset():

    for k,v in PRESETS[st.session_state["preset"]].items(): st.session_state["incident_"+k]=v

def render(client):

    header("Operations / Intake", "Bring an incident into focus.", "Describe the signal. OpsPilot will gather evidence, propose a response and independently review risk.")

    journey()
    presets,load=st.columns([3,1],vertical_alignment="bottom")
    with presets:st.selectbox("Synthetic scenario",list(PRESETS),key="preset")
    with load:st.button("Load editable scenario",on_click=load_preset)

    for key,value in PRESETS[list(PRESETS)[0]].items():st.session_state.setdefault("incident_"+key,value)

    left,right=st.columns([2,1])

    with left:

        with st.form("incident"):

            title,service=st.columns([2,1])
            with title:st.text_input("Incident title",key="incident_title",max_chars=200)
            with service:st.text_input("Affected service",key="incident_service",max_chars=200)

            st.text_area("Symptoms, impact and context",key="incident_description",height=175,max_chars=8000)

            st.caption("Use synthetic operational information only. Submission runs agents; it does not approve an external action.")

            submit=st.form_submit_button("Generate evidence-backed response",type="primary")

        if submit:

            payload={k:st.session_state["incident_"+k].strip() for k in ("title","service","description")}

            if not all(payload.values()):st.error("Complete the title, service and incident description.");return

            signature=json.dumps(payload,sort_keys=True)
            if st.session_state.get("submission_signature")!=signature:
                st.session_state["submission_signature"]=signature
                st.session_state["submission_key"]=str(uuid4())
            view=client.submit(payload,st.session_state["submission_key"])
            st.query_params["workflow"]=view["workflow_id"]

            st.session_state["workflow_id"]=view["workflow_id"]
            st.session_state["next_view"]="Workflow Workspace"
            st.rerun()

    with right:

        with st.container(border=True):

            st.subheader("Controlled by design")

            st.write("01 · Classify the incident")

            st.write("02 · Knowledge Agent retrieves policy and runbook evidence")

            st.write("03 · Planning and Risk Agents collaborate under policy")

            st.write("04 · Pause for your decision before any action")

            st.caption("Security incidents may be blocked from the general queue. No automatic remediation is performed.")

