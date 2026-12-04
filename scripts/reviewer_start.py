"""Explicit isolated reviewer deployment entrypoint; never used by the normal launcher."""
import os
from pathlib import Path
import subprocess
import sys


def own_volume(root):
    """Repair partial root initialization without following links outside this mount."""
    for parent,dirs,files in os.walk(root,followlinks=False):
        for path in [Path(parent)]+[Path(parent)/name for name in dirs+files]:
            if path.is_symlink():raise ValueError('Symlinks are not allowed in reviewer bootstrap storage')
            path.resolve().relative_to(root.resolve())
            if path.stat().st_uid!=10001 or path.stat().st_gid!=10001:
                os.chown(path,10001,10001)


def validate(settings):
    if (settings.deployment_mode, settings.opspilot_mode, settings.execution_mode, settings.zero_api_spend) != ('hosted','deterministic','dry_run',True):
        raise ValueError('Reviewer bootstrap requires hosted deterministic dry-run zero-spend configuration')
    if any(os.getenv(key) for key in ('GEMINI_API_KEY','OPENAI_API_KEY','GITHUB_TOKEN','LANGSMITH_API_KEY','LANGCHAIN_API_KEY')):
        raise ValueError('Reviewer deployment must not contain provider, GitHub or tracing credentials')
    if settings.opspilot_data_dir != Path('/var/lib/opspilot'):
        raise ValueError('Reviewer bootstrap requires the dedicated /var/lib/opspilot mount')


def main():
    from opspilot.config import Settings
    settings=Settings()
    validate(settings)
    root=settings.opspilot_data_dir
    if root.is_symlink():raise ValueError('Reviewer data mount must not be a symlink')
    root.mkdir(parents=True,exist_ok=True)
    # Railway mounts its volume as root. Only fix this dedicated mount, then drop
    # privilege before corpus parsing, graph creation, authentication or networking.
    if os.geteuid()==0:
        own_volume(root)
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
    if os.geteuid()!=10001:raise ValueError('Reviewer application must run as UID 10001')
    subprocess.run([sys.executable,'-m','opspilot.knowledge.cli','ingest','--mode','deterministic'],check=True)
    from opspilot.workflow.graph import WorkflowService
    from opspilot.services.llm import DeterministicAgents
    from opspilot.schemas import IncidentRequest
    service=WorkflowService(root,DeterministicAgents(),settings=settings)
    try:
        if not service.list():
            view=service.start(IncidentRequest(title='DETERMINISTIC DEMO: Aurora API latency after deployment',service='Aurora API',description='Synthetic post-deployment HTTP 503 errors and increased latency. Customer impact is unverified. Platform On-call coordinates triage. Request only a proposed incident coordination ticket and investigation steps. No rollback or infrastructure change is authorized or performed. This is deterministic demonstration data, not a live model run.'))
            if view.status not in {'awaiting_approval','blocked'}:
                raise ValueError('Synthetic reviewer workflow did not stop safely')
            if service.store.executions(view.workflow_id):raise ValueError('Reviewer seed must never execute')
    finally:service.close()
    os.execv(sys.executable,[sys.executable,'-m','scripts.container_start'])


if __name__=='__main__':main()
