import pytest


@pytest.fixture(autouse=True)
def disable_external_tracing(monkeypatch, tmp_path):
    """Deterministic tests must not export workflow contents to external tracing services."""
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    monkeypatch.setenv("EXECUTION_MODE", "dry_run")
    monkeypatch.setenv("OPSPILOT_PROVIDER_DATA_DIR", str(tmp_path / "provider-controls"))
