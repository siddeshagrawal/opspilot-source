"""Local browser verification factory: GitHub transport is MOCKED; no external issue exists."""
import json
import httpx
from opspilot.api import create_app as application
from opspilot.config import Settings


def create_app():
    settings=Settings()
    if settings.opspilot_mode!='deterministic' or settings.github_owner!='synthetic-demo' or settings.github_repo!='incidents':
        raise ValueError('Verification requires isolated deterministic configuration')
    def github(request):
        if request.url.host!='api.github.com':raise AssertionError('Unexpected host')
        if request.method=='POST':return httpx.Response(201,json={'id':4242,'number':7,'html_url':'https://github.com/synthetic-demo/incidents/issues/7',**json.loads(request.content)})
        if request.url.path!='/repos/synthetic-demo/incidents/issues/7':raise AssertionError('Unexpected issue')
        return httpx.Response(200,json={'id':4242,'number':7,'html_url':'https://github.com/synthetic-demo/incidents/issues/7','state':'closed','updated_at':'2026-12-02T12:00:00Z','closed_at':'2026-12-02T12:00:00Z','labels':[{'name':'incident'}]})
    return application(settings,github_transport=httpx.MockTransport(github))
