"""Run with python -m streamlit run opspilot/frontend/app.py."""
import streamlit as st
from opspilot.frontend.client import create_client,APIError
from opspilot.frontend.components import NAV,apply_style,brand,badge
from opspilot.frontend.views import overview,incident,workspace,knowledge,evaluations

st.set_page_config(page_title="OpsPilot | Controlled incident response",page_icon="🛡️",layout="wide")
apply_style()
import os
if os.getenv("OPSPILOT_VERIFICATION_GITHUB_MOCK")=="true":st.warning("VERIFICATION ONLY · GitHub API is mocked. No real issue exists or external write occurs.")
st.session_state.setdefault("view","Overview")
if "workflow" in st.query_params and "workflow_id" not in st.session_state:
    st.session_state["workflow_id"]=st.query_params["workflow"]
    st.session_state["view"]="Workflow Workspace"
if "next_view" in st.session_state:
    st.session_state["view"]=st.session_state.pop("next_view")
from opspilot.config import Settings
from opspilot.services.access import authenticate_login,session_receipt,session_role
access_settings=Settings()
if access_settings.public_guest_demo and not session_role(access_settings,st.session_state.get('access_receipt')):
    from opspilot.frontend.landing import render_landing
    if render_landing():
        st.session_state['access_receipt']=session_receipt(access_settings,'reviewer');st.rerun()
    st.caption('Read-only synthetic demonstration · No live inference or external actions')
    st.stop()
if access_settings.deployment_mode=='hosted' and access_settings.opspilot_mode=='deterministic':
    st.info('PUBLIC REVIEWER DEMO · Read-only synthetic history with deterministic reasoning and test embeddings. Fixture decisions and simulated receipts are examples, not live AI or real human/external actions. Separately verified Gemini and GitHub evidence is labeled in Evaluations.')
if access_settings.deployment_mode=='hosted' and not session_role(access_settings,st.session_state.get('access_receipt')):
    st.title('OpsPilot · Secure sign in')
    with st.form('secure_login'):
        login_role=st.selectbox('Account',['reviewer','operator'])
        password=st.text_input('Password',type='password')
        if st.form_submit_button('Sign in'):
            if authenticate_login(access_settings,login_role,password):
                st.session_state['access_receipt']=session_receipt(access_settings,login_role);st.rerun()
            else:st.error('Sign in failed')
    st.stop()
try:
    client=create_client()
    if getattr(client,"role","operator")=="reviewer" and st.session_state["view"]=="New Incident":st.session_state["view"]="Overview"
    with st.sidebar:
        brand()
        st.caption("Intelligent Operations. Controlled Execution.")
        st.divider()
        st.radio("Command centre",[v for v in NAV if v!="New Incident"] if getattr(client,"role","operator")=="reviewer" else NAV,key="view",label_visibility="collapsed")
        st.divider()
        try:
            health=client.health();st.caption("● Backend connected")
            badge(health["agent_mode"])
            st.caption("Execution: "+("GitHub · real actions" if health["execution_mode"]=="github" else "Dry-run · simulated actions"))
        except APIError:st.error("Backend disconnected")
        s=client.settings
        with st.expander("Connection & model details"):
            st.caption("Configured chat model")
            st.code(s.gemini_model if s.chat_provider=="gemini" else s.openai_model,wrap_lines=True)
            st.caption("Current configuration only. Demo reasoning does not call this model; historical identity appears only when recorded.")
        st.caption('Access: '+getattr(client,'role','operator'))
        if access_settings.deployment_mode=='hosted' and st.button('Sign out'):
            st.session_state.clear();st.rerun()
    if getattr(client,'role','operator')=='reviewer' and st.session_state['view']=='New Incident':st.session_state['view']='Overview'
    {"Overview":overview,"New Incident":incident,"Workflow Workspace":workspace,"Knowledge Base":knowledge,"Evaluations":evaluations}[st.session_state["view"]].render(client)
except APIError as exc:
    st.error(str(exc))
    st.info("Refresh after checking the local backend. Do not resubmit an incident merely because a request timed out.")
except Exception:
    st.error("This view could not load. Check local configuration and sanitized server logs. No action was authorized by this error.")
