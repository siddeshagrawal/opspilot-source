"""Server-side authenticated API access. Never relay raw upstream error bodies."""
import os
from urllib.parse import urlparse
import httpx
from opspilot.config import Settings

class APIError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

class APIClient:
    def __init__(self, settings=None, session=None, role="operator"):
        self.settings = settings or Settings()
        self.base = os.getenv("OPSPILOT_API_URL", "http://127.0.0.1:8000").rstrip("/")
        parsed = urlparse(self.base)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.username or parsed.password:
            raise APIError("Frontend API destination must be a local HTTP backend.")
        self.session = session
        self.role=role
        if self.settings.public_guest_demo:
            self.role='reviewer'

    def request(self, method, path, **kwargs):
        headers = {"Authorization": "Bearer " + (self.settings.reviewer_auth_token if self.role=="reviewer" else self.settings.app_auth_token).get_secret_value()}
        key=kwargs.pop("idempotency_key",None)
        if key:headers["Idempotency-Key"]=key
        try:
            if self.session:
                response = self.session.request(method, path, headers=headers, **kwargs)
            else:
                with httpx.Client(base_url=self.base, timeout=httpx.Timeout(900, connect=5), trust_env=False, follow_redirects=False) as client:
                    response = client.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException:
            raise APIError("The request timed out; its outcome may still be persisted. Refresh history before submitting again.") from None
        except httpx.RequestError:
            raise APIError("Backend unavailable. Start OpsPilot, then refresh this view.") from None
        if not response.is_success:
            messages = {401:"Backend authentication failed. Check the local APP_AUTH_TOKEN configuration.",
                404:"Workflow not found. Refresh workflow history.",409:"This action is stale or already processed. Refresh the workflow before deciding again.",
                422:"The incident or decision failed validation. Check the required fields and lengths.",
                429:"Provider quota or rate limit reached. Stop submitting requests and try after the quota resets."}
            raise APIError(messages.get(response.status_code,"Backend request failed. Inspect the persisted workflow and sanitized backend logs."), response.status_code)
        return response.json()

    def health(self): return self.request("GET", "/health")
    def workflows(self): return self.request("GET", "/workflows")
    def workflow(self, identifier): return self.request("GET", "/workflows/"+identifier)
    def start(self, incident): return self.request("POST", "/workflows", json=incident)
    def submit(self, incident, key): return self.request("POST", "/workflow-jobs",json=incident,idempotency_key=key)
    def progress(self, identifier, after=0): return self.request("GET", "/workflows/"+identifier+"/progress",params={"after":after})
    def retry(self, identifier, reason): return self.request("POST", "/workflows/"+identifier+"/retry",json={"reason":reason})
    def decision(self, identifier, decision, digest, comment=""):
        return self.request("POST", "/workflows/"+identifier+"/decision", json={"decision":decision,"action_hash":digest,"comment":comment})
    def interaction(self,identifier,payload): return self.request("POST","/workflows/"+identifier+"/decision-jobs",json=payload)
    def answer(self,identifier,payload): return self.request("POST","/workflows/"+identifier+"/clarification",json=payload)
    def lifecycle(self,identifier): return self.request('GET','/workflows/'+identifier+'/lifecycle')
    def sync_issue(self,identifier): return self.request('POST','/workflows/'+identifier+'/sync-issue')
    def task(self,identifier,task_id,status,note): return self.request('POST','/workflows/'+identifier+'/tasks/'+task_id,json={'status':status,'note':note})
    def closure(self,identifier): return self.request('GET','/workflows/'+identifier+'/closure-draft')
    def knowledge(self): return self.request("GET", "/knowledge/status")
    def reconcile(self, identifier): return self.request("POST", "/workflows/"+identifier+"/reconcile")

def create_client():
    settings=Settings()
    if settings.deployment_mode=='hosted':
        import streamlit as st
        from opspilot.services.access import session_role
        role=session_role(settings,st.session_state.get('access_receipt'))
        if not role:raise APIError('Sign in required')
        return APIClient(settings,role=role)
    return APIClient(settings)
