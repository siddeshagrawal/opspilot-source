"""Test-only Uvicorn factory. All GitHub traffic is intercepted in-process."""
import json

import httpx

from opspilot.api import create_app as application


def create_app():
    def github(request):
        assert request.url.host == "api.github.com"
        assert request.url.path == "/repos/northstar-demo/opspilot-incidents/issues"
        assert request.method == "POST"
        payload = json.loads(request.content)
        return httpx.Response(201, json={"id": 1234, "number": 42,
            "html_url": "https://github.com/northstar-demo/opspilot-incidents/issues/42", **payload})
    return application(github_transport=httpx.MockTransport(github))
