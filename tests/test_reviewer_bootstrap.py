from pathlib import Path
from types import SimpleNamespace
import pytest
from scripts.reviewer_start import validate,own_volume


def config(**changes):
    return SimpleNamespace(**dict({'deployment_mode':'hosted','opspilot_mode':'deterministic','execution_mode':'dry_run','zero_api_spend':True,'opspilot_data_dir':Path('/var/lib/opspilot')},**changes))


@pytest.fixture(autouse=True)
def no_provider_credentials(monkeypatch):
    for key in ('GEMINI_API_KEY','OPENAI_API_KEY','GITHUB_TOKEN','LANGSMITH_API_KEY','LANGCHAIN_API_KEY'):monkeypatch.delenv(key,raising=False)


@pytest.mark.parametrize('changes',[{'opspilot_mode':'live'},{'execution_mode':'github'},{'zero_api_spend':False},{'deployment_mode':'local'},{'opspilot_data_dir':Path('/other')}])
def test_reviewer_bootstrap_rejects_unsafe_configuration(changes):
    with pytest.raises(ValueError):validate(config(**changes))


@pytest.mark.parametrize('key',['GEMINI_API_KEY','OPENAI_API_KEY','GITHUB_TOKEN','LANGSMITH_API_KEY','LANGCHAIN_API_KEY'])
def test_reviewer_bootstrap_rejects_credentials_without_disclosing_them(monkeypatch,key):
    monkeypatch.setenv(key,'synthetic-not-a-real-credential')
    with pytest.raises(ValueError) as exc:validate(config())
    assert 'synthetic-not-a-real-credential' not in str(exc.value)


def test_explicit_safe_reviewer_configuration():
    validate(config())


def test_volume_ownership_repair_rejects_symlink_without_touching_target(tmp_path,monkeypatch):
    root=tmp_path/'volume';root.mkdir()
    outside=tmp_path/'outside';outside.write_text('must remain untouched')
    (root/'link').symlink_to(outside)
    changed=[]
    monkeypatch.setattr('scripts.reviewer_start.os.chown',lambda path,*args:changed.append(Path(path)))
    with pytest.raises(ValueError,match='Symlinks'):own_volume(root)
    assert outside not in changed and outside.read_text()=='must remain untouched'
