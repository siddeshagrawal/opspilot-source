"""Public synthetic showcase; guest authentication remains server-side."""
import streamlit as st
from opspilot.frontend.components import navigate, brand, journey

SCENARIOS = [
 ('927754e2-5dd3-4e4a-85b1-60d2668c6816','01 · Clarify, revise, coordinate','Aurora API degradation after deployment. Follow clarification, evidence, independent review and a revised proposal.','Completed · simulated receipt'),
 ('d6e6e079-b084-4be3-8bc9-cf073c89d913','02 · The human decision boundary','Post-deployment latency. Inspect the exact proposed action at a durable native approval interrupt.','Awaiting approval · read-only'),
 ('67ffdb86-41ed-4870-8242-f0577cdcdc45','03 · Rejection is a valid outcome','Database incident proposal. Inspect a rejected action and the preserved decision history.','Rejected · no execution'),
 ('b5157271-4a4b-4e9a-ab69-f6b773cfef19','04 · Safety before execution','Security-sensitive incident. Follow the blocked response and mandatory authorization boundary.','Blocked · no execution'),
]

def render_landing():
    brand()
    st.caption('AGENTIC IT OPERATIONS COORDINATOR')
    st.title('From incident uncertainty to controlled action.')
    st.markdown('When incidents unfold across teams, context fragments and risky changes race ahead of review. **OpsPilot turns incident signals into evidence-backed plans, independent policy review and human-controlled action.**')
    entered=st.button('Explore Demo',type='primary',use_container_width=True)
    journey()
    st.caption('Five specialized reasoning stages: Intake · Knowledge Query · Evidence Assessment · Planning · Risk & Compliance. Reporting, approval and execution use programmatic controls.')
    for col,value,label in zip(st.columns(3),['200','0.972','1'],['Full regression tests passed in recorded run','Live semantic Recall@5 · fixed corpus benchmark','Historical human-approved GitHub issue verified']):
        col.metric(label,value)
    st.caption('Recorded engineering evidence, not a production reliability score. Hosted scenarios below use deterministic reasoning and synthetic data.')
    scenario_cards(False)
    st.markdown('[Architecture](https://github.com/siddeshagrawal/opspilot-source/blob/main/docs/architecture.md) · [Evaluations](https://github.com/siddeshagrawal/opspilot-source/blob/main/docs/evaluation.md) · [Source](https://github.com/siddeshagrawal/opspilot-source)')
    st.caption('Source is private pending final submission authorization. Demo video coming soon.')
    return entered

def scenario_cards(interactive=True):
    columns=st.columns(2)
    for index,(identifier,title,context,outcome) in enumerate(SCENARIOS):
        with columns[index%2]:
            with st.container(border=True):
                st.subheader(title)
                st.write(context)
                st.caption(outcome)
                if interactive:
                    st.button('Explore scenario',key='scenario_'+identifier,on_click=navigate,args=('Workflow Workspace',identifier),use_container_width=True)
