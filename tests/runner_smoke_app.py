"""Verification-only slow deterministic agents; no inference or external write capability."""
import os
import time

from opspilot.api import create_app as application
from opspilot.config import Settings
from opspilot.services.llm import DeterministicAgents


class DelayedAgents(DeterministicAgents):
    def call(self, role, context):
        time.sleep(float(os.environ.get('OPSPILOT_VERIFY_DELAY','3')))
        return super().call(role,context)


def create_app():
    settings=Settings()
    if settings.opspilot_mode!='deterministic' or settings.execution_mode!='dry_run':
        raise ValueError('Verification factory requires deterministic dry-run isolation')
    return application(settings,DelayedAgents())
