from pathlib import Path
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
from opspilot.config import Settings
from opspilot.api import create_app
from opspilot.frontend.client import APIClient
from opspilot.services.access import session_receipt, session_role

def settings(**changes):
    values=dict(_env_file=None,public_guest_demo=True,deployment_mode='hosted',opspilot_mode='deterministic',execution_mode='dry_run',zero_api_spend=True,opspilot_data_dir=Path('/var/lib/opspilot'),app_auth_token='a'*32,reviewer_auth_token='r'*32,operator_login_password='o'*32,reviewer_login_password='v'*32)
    values['opspilot_provider_data_dir']=None
    values.update(changes)
    return Settings(**values)

@pytest.mark.parametrize('changes',[{'deployment_mode':'local'},{'opspilot_mode':'live'},{'zero_api_spend':False},{'opspilot_data_dir':Path('/tmp/private')},{'gemini_api_key':'synthetic'},{'openai_api_key':'synthetic'},{'github_token':'synthetic'}])
def test_guest_fails_closed(changes):
    with pytest.raises(ValidationError):settings(**changes)

def test_guest_forces_reviewer_even_with_signed_operator_role():
    s=settings()
    assert APIClient(s,role='operator').role=='reviewer'
    receipt=session_receipt(s,'reviewer');receipt['role']='operator'
    assert session_role(s,receipt) is None

@pytest.mark.parametrize('token',['a'*32,'r'*32])
def test_guest_backend_denies_all_writes_even_operator_token(token):
    app=create_app(settings())
    # No lifespan/database startup required: authorization rejects before service use.
    client=TestClient(app)
    response=client.post('/workflow-jobs',headers={'Authorization':'Bearer '+token,'Idempotency-Key':'guest-check'},json={'title':'Synthetic incident','service':'Aurora','description':'Synthetic post deployment latency.'})
    assert response.status_code==403

def test_guest_landing_has_no_operator_login(monkeypatch):
    monkeypatch.delenv('OPSPILOT_PROVIDER_DATA_DIR',raising=False)
    for key,value in {'PUBLIC_GUEST_DEMO':'true','DEPLOYMENT_MODE':'hosted','OPSPILOT_MODE':'deterministic','EXECUTION_MODE':'dry_run','ZERO_API_SPEND':'true','OPSPILOT_DATA_DIR':'/var/lib/opspilot','APP_AUTH_TOKEN':'a'*32,'REVIEWER_AUTH_TOKEN':'r'*32,'OPERATOR_LOGIN_PASSWORD':'o'*32,'REVIEWER_LOGIN_PASSWORD':'v'*32,'GEMINI_API_KEY':'','OPENAI_API_KEY':'','GITHUB_TOKEN':''}.items():monkeypatch.setenv(key,value)
    app=AppTest.from_file(str(Path('opspilot/frontend/app.py').resolve())).run()
    assert not app.exception
    assert any(b.label=='Explore Demo' for b in app.button)
    assert not app.text_input and not app.selectbox
    assert len(app.subheader)==4
