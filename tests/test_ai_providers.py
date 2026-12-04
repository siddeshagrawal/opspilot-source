import json
import math
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from opspilot.config import Settings
from opspilot.knowledge.embeddings import GeminiEmbeddingProvider, OpenAIEmbeddingProvider, provider_for
from opspilot.knowledge.ingestion import fingerprint
from opspilot.schemas import (Classification, ExecutionPlan, ProposedAction, RiskReview, KnowledgeQueries, EvidenceAssessment, GroundedStep, EvidenceReference)
from opspilot.services.llm import LiveAgents, APP_ACTION_FIELDS
from opspilot.services.providers import (ProviderConfigurationError, ProviderError, ProviderRateLimitError,
    ProviderAuthenticationError, ProviderTimeoutError, ProviderUnavailableError, provider_call)


def settings(**overrides):
    return Settings(_env_file=None, app_auth_token="ephemeral-test-only", chat_provider="gemini", embedding_provider="gemini",
        gemini_api_key="ephemeral-test-only", gemini_free_tier_confirmed=True, zero_api_spend=True, **overrides)


def test_backward_defaults():
    value = Settings(_env_file=None, app_auth_token="test")
    assert value.chat_provider == "openai" and value.embedding_provider == "openai"
    assert not value.zero_api_spend


def test_embedding_dimensions_load_from_environment(monkeypatch):
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSIONS","768")
    assert settings().gemini_embedding_dimensions == 768


@pytest.mark.parametrize("role", ["chat", "embedding"])
def test_zero_spend_blocks_openai_before_client_creation(monkeypatch, role):
    value = settings()
    value.chat_provider = value.embedding_provider = "openai"
    forbidden = Mock(side_effect=AssertionError("OpenAI client must never be constructed"))
    monkeypatch.setattr("opspilot.services.llm.ChatOpenAI", forbidden)
    monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", forbidden)
    with pytest.raises(ProviderConfigurationError, match="ZERO_API_SPEND"):
        LiveAgents(value) if role == "chat" else provider_for(value)
    forbidden.assert_not_called()


@pytest.mark.parametrize("field", ["gemini_api_key", "gemini_free_tier_confirmed"])
def test_missing_key_or_eligibility_fails_closed(field):
    value = settings()
    setattr(value, field, None if field == "gemini_api_key" else False)
    with pytest.raises(ProviderConfigurationError):
        LiveAgents(value)
    with pytest.raises(ProviderConfigurationError):
        provider_for(value)


def test_deterministic_mode_does_not_contact_either_provider(monkeypatch):
    value = settings(opspilot_mode="deterministic")
    value.gemini_api_key = None
    monkeypatch.setattr("google.genai.Client", Mock(side_effect=AssertionError("No SDK call allowed")))
    assert provider_for(value).identity == "deterministic:hashed-lexical-v1:256"


CONTRACTS = [
    ("intake", Classification(category="availability",severity="medium",summary="Synthetic incident")),
    ("planner", ExecutionPlan(rationale="Investigate",steps=["Draft a ticket"],grounded_steps=[GroundedStep(recommendation="Draft a ticket",evidence_ids=["fixture-evidence"])],evidence=[EvidenceReference(source="fixture.md",excerpt="Synthetic policy",verification="retrieved",evidence_id="fixture-evidence")],action=ProposedAction(title="Incident",body="Unverified symptoms"))),
    ("reviewer", RiskReview(verdict="revise",risks=["Unverified"],feedback="Clarify impact")),
    ("knowledge_query", KnowledgeQueries(information_needs=["Policy"],policy_questions=["Authorization?"],queries=["ticket authorization"])),
    ("knowledge_assess", EvidenceAssessment(sufficient=False,relevant_ids=[],missing_information=["Policy"],conflicts=[],explanation="Not enough evidence")),
]


@pytest.mark.parametrize("role,expected", CONTRACTS)
def test_actual_google_native_structured_contract_over_mock_http(monkeypatch, role, expected):
    from langchain_google_genai import ChatGoogleGenerativeAI
    observed = []
    def handle(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.path.endswith(":generateContent")
        body = json.loads(request.content)
        observed.append(body)
        payload=expected.model_dump()
        if role=="planner":
            payload.pop("steps")
            payload.pop("evidence")
            for key in APP_ACTION_FIELDS:payload["action"].pop(key)
        return httpx.Response(200, json={"candidates":[{"content":{"role":"model","parts":[{"text":json.dumps(payload)}]},"finishReason":"STOP"}],
            "usageMetadata":{"promptTokenCount":11,"candidatesTokenCount":8,"totalTokenCount":19},"modelVersion":"gemini-3.5-flash-lite"})
    def build(**kwargs):
        assert kwargs["vertexai"] is False and kwargs["max_retries"] == 1
        assert kwargs["max_output_tokens"] == 8192
        return ChatGoogleGenerativeAI(**kwargs, client_args={"transport":httpx.MockTransport(handle)})
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", build)
    context={"synthetic":"context"}
    if role=="planner":context.update(evidence=[fixture_source()],assessment={"relevant_ids":["fixture-evidence"]})
    actual, usage = LiveAgents(settings()).call(role, context)
    assert actual == expected
    assert usage == {"input_tokens":11,"output_tokens":8,"total_tokens":19}
    assert len(observed) == 1
    config = observed[0]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert "responseJsonSchema" in config or "responseSchema" in config
    if role=="planner":
        schema=config.get("responseJsonSchema",config.get("responseSchema"))
        assert "steps" not in schema["properties"]
        assert "evidence" not in schema["properties"]
        assert "grounded_steps" in schema["required"]
        assert schema["properties"]["grounded_steps"]["minItems"]==1
        assert not APP_ACTION_FIELDS.intersection(schema["$defs"]["ProposedAction"]["properties"])


@pytest.mark.parametrize("bad_steps",[[],[{"recommendation":"Uncited action","evidence_ids":[]}]])
def test_live_planner_cannot_omit_grounding(monkeypatch,bad_steps):
    payload=CONTRACTS[1][1].model_dump(exclude={"steps"})
    for key in APP_ACTION_FIELDS:payload["action"].pop(key)
    payload["grounded_steps"]=bad_steps
    model=Mock()
    model.with_structured_output.return_value.invoke.return_value={"parsed":payload,"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI",Mock(return_value=model))
    with pytest.raises(ValueError):LiveAgents(settings()).call("planner",{})


@pytest.mark.parametrize("field",sorted(APP_ACTION_FIELDS))
def test_live_planner_cannot_override_application_execution_fields(monkeypatch,field):
    payload=CONTRACTS[1][1].model_dump(exclude={"steps"})
    for key in APP_ACTION_FIELDS:payload["action"].pop(key)
    payload["action"][field]="untrusted-value"
    model=Mock()
    model.with_structured_output.return_value.invoke.return_value={"parsed":payload,"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI",Mock(return_value=model))
    with pytest.raises(ValueError,match="application-owned"):LiveAgents(settings()).call("planner",{})


def fixture_source():
    return {"evidence_id":"fixture-evidence","document_id":"TEST","title":"Synthetic policy","section_id":"section",
        "section":"Section","version":"1","document_type":"policy","effective_date":"2026-01-01","source_path":"fixture.md",
        "text":"Synthetic policy","rank":1,"score":0.1,"method":"hybrid"}


@pytest.mark.parametrize("known",[True,False])
def test_planner_catalog_uses_only_exact_assessed_retrieved_sources(monkeypatch,known):
    payload=CONTRACTS[1][1].model_dump(exclude={"steps"})
    for key in APP_ACTION_FIELDS:payload["action"].pop(key)
    payload["evidence"]=[]
    model=Mock();model.with_structured_output.return_value.invoke.return_value={"parsed":payload,"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI",Mock(return_value=model))
    context={"evidence":[fixture_source()],"assessment":{"relevant_ids":["fixture-evidence"] if known else []}}
    if known:
        plan,_=LiveAgents(settings()).call("planner",context)
        assert plan.evidence==CONTRACTS[1][1].evidence
    else:
        with pytest.raises(ValueError,match="citation ID"):LiveAgents(settings()).call("planner",context)


def test_malformed_structured_output_rejected_without_fallback(monkeypatch):
    model = Mock()
    model.with_structured_output.return_value.invoke.return_value = {
        "parsed":None,"parsing_error":ValueError("invalid output"),"raw":AIMessage(content="invalid")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", Mock(return_value=model))
    with pytest.raises(ValueError, match="structured output"):
        LiveAgents(settings()).call("intake", {})
    assert model.with_structured_output.return_value.invoke.call_count == 1


def test_absent_usage_not_fabricated(monkeypatch):
    model = Mock()
    model.with_structured_output.return_value.invoke.return_value = {
        "parsed":CONTRACTS[0][1],"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", Mock(return_value=model))
    assert LiveAgents(settings()).call("intake", {})[1] is None


def test_gemini_embedding_tasks_normalization_dimensions_and_timeout(monkeypatch):
    calls, options = [], []
    def embed(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[3.0,4.0]+[0.0]*766) for _ in kwargs["contents"]])
    def client(**kwargs):
        options.append(kwargs)
        return SimpleNamespace(models=SimpleNamespace(embed_content=embed))
    monkeypatch.setattr("google.genai.Client", client)
    provider = provider_for(settings())
    docs = provider.embed_documents(["One policy", "Another policy"])
    query = provider.embed_query("Synthetic incident")
    assert calls[0]["config"].task_type == "RETRIEVAL_DOCUMENT"
    assert calls[1]["config"].task_type == "RETRIEVAL_QUERY"
    assert calls[0]["config"].output_dimensionality == 768
    assert len(docs)==2 and len(query)==768 and math.isclose(sum(x*x for x in query),1.0)
    assert options[0]["vertexai"] is False
    assert options[0]["http_options"].timeout == 30000
    assert options[0]["http_options"].retry_options.attempts == 1
    assert provider.embed_documents([]) == []


@pytest.mark.parametrize("values", [[1.0], [float('nan')]*768, [0.0]*768])
def test_bad_embedding_rejected(monkeypatch, values):
    monkeypatch.setattr("google.genai.Client", lambda **kw:SimpleNamespace(models=SimpleNamespace(
        embed_content=lambda **kw:SimpleNamespace(embeddings=[SimpleNamespace(values=values)]))))
    with pytest.raises(ProviderError):
        provider_for(settings()).embed_query("query")


def test_provider_model_dimension_namespace_isolation(monkeypatch):
    monkeypatch.setattr("google.genai.Client", lambda **kw:SimpleNamespace())
    first = provider_for(settings())
    second = provider_for(settings(gemini_embedding_dimensions=1536))
    ids = [first.identity,second.identity,"openai:text-embedding-3-small:768","deterministic:hashed-lexical-v1:256"]
    assert len({fingerprint({"identity":i,"schema":1}) for i in ids}) == 4


def test_independent_provider_selection_and_openai_compatibility(monkeypatch):
    value = settings()
    value.zero_api_spend = False
    value.openai_api_key = value.gemini_api_key
    value.embedding_provider = "openai"
    monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", Mock())
    assert isinstance(provider_for(value),OpenAIEmbeddingProvider)
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", Mock())
    assert LiveAgents(value).provider == "gemini"
    value.chat_provider = "openai"
    monkeypatch.setattr("opspilot.services.llm.ChatOpenAI", Mock())
    assert LiveAgents(value).provider == "openai"


@pytest.mark.parametrize("code,error",[(429,ProviderRateLimitError),(401,ProviderAuthenticationError),(503,ProviderUnavailableError),(400,ProviderError)])
def test_sanitized_failures_and_no_quota_retry(code,error):
    class Failure(Exception):
        status_code=code
    operation = Mock(side_effect=Failure("sensitive provider response must not escape"))
    with pytest.raises(error) as caught:
        provider_call(operation,retries=0)
    assert "sensitive" not in str(caught.value)
    assert operation.call_count == 1


def test_429_never_automatically_retried():
    class Quota(Exception): code=429
    operation = Mock(side_effect=Quota())
    with pytest.raises(ProviderRateLimitError): provider_call(operation,retries=2)
    assert operation.call_count == 1


def test_transient_retry_bound(monkeypatch):
    monkeypatch.setattr("opspilot.services.providers.time.sleep",lambda _:None)
    class ServerFailure(Exception): code=503
    operation=Mock(side_effect=[ServerFailure(),"ok"])
    assert provider_call(operation,retries=1) == "ok" and operation.call_count == 2
    operation=Mock(side_effect=TimeoutError())
    with pytest.raises(ProviderTimeoutError): provider_call(operation,retries=1)
    assert operation.call_count == 2


def test_retired_model_alias_and_unknown_provider_rejected():
    with pytest.raises(ValidationError): settings(gemini_model="gemini-2.5-flash")
    value = settings()
    with pytest.raises(ValidationError): Settings(_env_file=None,app_auth_token="test",chat_provider="unknown")


@pytest.mark.parametrize("model",["gemini-4-hydrogen","gemini-2.5-flash-lite"])
def test_user_confirmed_current_models_are_explicitly_allowed(model):
    assert settings(gemini_model=model).gemini_model==model


def test_compact_planner_references_hydrate_canonical_provenance(monkeypatch):
    payload=CONTRACTS[1][1].model_dump(exclude={"steps","evidence"})
    for key in APP_ACTION_FIELDS:payload["action"].pop(key)
    payload["grounded_steps"][0]["evidence_ids"]=["E1"]
    model=Mock();model.with_structured_output.return_value.invoke.return_value={"parsed":payload,"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI",Mock(return_value=model))
    plan,_=LiveAgents(settings()).call("planner",{"evidence":[fixture_source()],"assessment":{"relevant_ids":["fixture-evidence"]}})
    assert plan.grounded_steps[0].evidence_ids==["fixture-evidence"]
    assert plan.evidence[0].excerpt=="Synthetic policy"
    sent=model.with_structured_output.return_value.invoke.call_args.args[0]
    assert json.loads(sent[1][1])["evidence"][0]["evidence_id"]=="E1"


@pytest.mark.parametrize("support",["supported","unsupported","uncertain"])
def test_reviewer_hydrates_exact_claim_and_passage_without_changing_verdict(monkeypatch,support):
    payload={"verdict":"revise","risks":[],"feedback":"Assess support","evidence_ids":["E1"],"claim_support":[{"step_index":0,"evidence_ids":["E1"],"support":support,"explanation":"Independent model judgment"}]}
    model=Mock();model.with_structured_output.return_value.invoke.return_value={"parsed":payload,"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI",Mock(return_value=model))
    review,_=LiveAgents(settings()).call("reviewer",{"evidence":[fixture_source()],"plan":{"grounded_steps":[{"recommendation":"Draft a ticket","evidence_ids":["fixture-evidence"]}]}})
    assert review.claim_support[0].claim=="Draft a ticket"
    assert review.claim_support[0].quotes=={"fixture-evidence":"Synthetic policy"}
    assert review.claim_support[0].support==support
    schema=model.with_structured_output.call_args.args[0]
    assert "quotes" not in schema["$defs"]["ClaimSupport"]["properties"]


def test_reviewer_invalid_compact_reference_rejected(monkeypatch):
    payload={"verdict":"acceptable","risks":[],"feedback":"Fine","claim_support":[{"step_index":0,"evidence_ids":["E99"],"support":"supported","explanation":"Invalid reference"}]}
    model=Mock();model.with_structured_output.return_value.invoke.return_value={"parsed":payload,"parsing_error":None,"raw":AIMessage(content="{}")}
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI",Mock(return_value=model))
    with pytest.raises(ValueError,match="citations"):
        LiveAgents(settings()).call("reviewer",{"evidence":[fixture_source()],"plan":{"grounded_steps":[{"recommendation":"Draft a ticket","evidence_ids":["fixture-evidence"]}]}})
