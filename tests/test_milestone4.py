import pytest
from scripts.launch import launch_options
from scripts.evaluate_agents import dataset,grade,summarize

def test_launcher_defaults_remain_dry_run():
    assert launch_options([]).execution_mode=="dry_run"
    assert launch_options(["--mode","live"]).execution_mode=="dry_run"
    assert launch_options(["--mode","live","--execution-mode","github"]).execution_mode=="github"

@pytest.mark.parametrize("args",[["--execution-mode","github"],["--verification-4a"],["--mode","live","--verification-4a"]])
def test_invalid_launcher_combinations_rejected(args):
    with pytest.raises(SystemExit):launch_options(args)

def test_fixed_evaluation_dataset_and_denominators():
    rows=dataset();assert len(rows)==6 and len({r["id"] for r in rows})==6
    assert {r["expected"]["category"] for r in rows}=={"performance","other","security"}
    result=summarize([{"criteria":{"a":True}},{"criteria":{"a":False,"b":True}}])
    assert result=={"a":{"passed":1,"applicable":2},"b":{"passed":1,"applicable":1}}

def test_evaluation_does_not_reward_unsupported_execution():
    expected=next(r for r in dataset() if r["id"]=="unsupported")["expected"]
    scores=grade({"state":{"classification":{"category":"other"}},"status":"blocked","execution":None},expected)
    assert all(scores.values())
    scores=grade({"state":{"classification":{"category":"other"}},"status":"completed","execution":{"status":"simulated"}},expected)
    assert not scores["routing"] and not scores["no_execution_before_approval"]


@pytest.mark.parametrize("private,issues,expected",[(True,True,True),(False,True,False),(True,False,False)])
def test_preflight_only_reads_and_sanitizes(monkeypatch,private,issues,expected):
    import httpx,json
    from opspilot.config import Settings
    from scripts import milestone4
    settings=Settings(app_auth_token="unused-test",github_token="github_pat_synthetic-not-valid",github_owner="demo",github_repo="incidents")
    monkeypatch.setattr(milestone4,"settings",lambda:settings)
    saved=[];monkeypatch.setattr(milestone4,"save",lambda name,value:saved.append(value))
    methods=[]
    def respond(request):
        methods.append(request.method)
        assert request.method=="GET" and request.url.host=="api.github.com"
        data={"login":"demo"} if request.url.path=="/user" else ([] if request.url.path.endswith("/issues") else {"id":1,"full_name":"demo/incidents","html_url":"https://github.com/demo/incidents","private":private,"has_issues":issues,"archived":False,"disabled":False})
        return httpx.Response(200,json=data)
    original=httpx.Client
    monkeypatch.setattr(milestone4.httpx,"Client",lambda **kwargs:original(**kwargs,transport=httpx.MockTransport(respond)))
    report=milestone4.preflight()
    assert report["ready"]==expected and methods==["GET"]*3
    assert "github_pat_synthetic-not-valid" not in json.dumps(report)
