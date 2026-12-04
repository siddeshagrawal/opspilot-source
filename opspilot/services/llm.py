import json
from typing import Protocol

from opspilot.agents import intake, planner, reviewer, knowledge_query, knowledge_assess
from opspilot.schemas import (Classification, ExecutionPlan, ProposedAction, RiskReview, KnowledgeQueries,
                              EvidenceAssessment, EvidenceReference, GroundedStep, RetrievedEvidence, ClaimSupport)
from opspilot.services.providers import guard_provider, provider_call

MODULES = {"intake": intake, "planner": planner, "reviewer": reviewer}
MODULES.update(knowledge_query=knowledge_query, knowledge_assess=knowledge_assess)
APP_ACTION_FIELDS = {"payload_version", "execution_mode", "operation", "github_owner", "github_repo", "action_id", "workflow_id"}


def ChatOpenAI(**kwargs):
    """Load the optional provider only when selected; retain the existing injectable factory seam."""
    from langchain_openai import ChatOpenAI as client
    return client(**kwargs)


class Agents(Protocol):
    mode: str

    def call(self, role: str, context: dict) -> tuple[object, dict | None]: ...


class LiveAgents:
    mode = "live"

    def __init__(self, settings):
        guard_provider(settings, settings.chat_provider)
        from opspilot.services.quota import RequestControls
        self.provider = settings.chat_provider
        self.model_id = settings.gemini_model if self.provider == "gemini" else settings.openai_model
        self.max_output = settings.ai_max_output_tokens
        self.controls = RequestControls(settings,"chat",self.model_id)
        self.retries = settings.ai_max_retries
        if self.provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI
            self.model = ChatGoogleGenerativeAI(model=settings.gemini_model, google_api_key=settings.gemini_api_key,
                vertexai=False, base_url="https://generativelanguage.googleapis.com",
                timeout=settings.ai_timeout, max_output_tokens=settings.ai_max_output_tokens,
                max_retries=1)  # google-genai attempts=1 means ONE attempt; outer policy handles retries.
            return
        if not settings.openai_api_key or not settings.openai_api_key.get_secret_value():
            raise ValueError("OPENAI_API_KEY is required in live mode")
        self.model = ChatOpenAI(model=settings.openai_model, api_key=settings.openai_api_key,
                                timeout=settings.ai_timeout, max_retries=0, temperature=0,
                                max_tokens=settings.ai_max_output_tokens)

    def call(self, role, context):
        module = MODULES[role]
        schema = module.SCHEMA
        if role == "planner":
            # One authoritative recommendation list; preserve the public ExecutionPlan contract.
            schema = module.SCHEMA.model_json_schema()
            schema["properties"].pop("steps")
            schema["properties"].pop("evidence")
            schema["required"] = [key for key in schema["required"] if key != "steps"] + ["grounded_steps"]
            schema["required"] = [key for key in schema["required"] if key != "evidence"]
            schema["properties"]["grounded_steps"]["minItems"] = 1
            schema["properties"]["grounded_steps"].pop("default", None)
            action_schema = schema["$defs"]["ProposedAction"]
            for key in APP_ACTION_FIELDS:
                action_schema["properties"].pop(key, None)
            action_schema["required"] = [key for key in action_schema.get("required", []) if key not in APP_ACTION_FIELDS]
        # Compact references are local to this request; canonical graph contracts never change.
        sources = {e["evidence_id"]: e for e in context.get("evidence", [])}
        aliases = {key: f"E{i+1}" for i, key in enumerate(sources)} if role in {"planner", "reviewer"} else {}
        reverse = {alias: key for key, alias in aliases.items()}
        def translate(value, mapping):
            if isinstance(value, str): return mapping.get(value, value)
            if isinstance(value, list): return [translate(v, mapping) for v in value]
            if isinstance(value, dict): return {mapping.get(k,k): translate(v,mapping) for k,v in value.items()}
            return value
        prompt = module.PROMPT
        if aliases:
            prompt += " Use ONLY the short evidence handles supplied in this request (E1, E2, ...). Never reconstruct canonical chunk IDs."
        if role == "reviewer":
            schema = module.SCHEMA.model_json_schema()
            claim_schema = schema["$defs"]["ClaimSupport"]
            for key in ("claim", "quotes"):
                claim_schema["properties"].pop(key)
            claim_schema["required"] = [k for k in claim_schema["required"] if k not in {"claim","quotes"}]
            prompt += " Return step_index, evidence_ids, support and explanation for each recommendation. Do not return claim or quotes: the application attaches the exact indexed recommendation and complete selected source passages. Judge whether those source passages actually support the claim; mark unsupported or uncertain honestly."
        messages=[("system", prompt), ("human", json.dumps(translate(context, aliases)))]
        reservation=len(json.dumps(messages).encode())+len(json.dumps(schema if isinstance(schema,dict) else schema.model_json_schema()).encode())+self.max_output
        response = provider_call(lambda: self.controls.call(
            lambda:self.model.with_structured_output(schema, method="json_schema", include_raw=True).invoke(messages),
            reservation,lambda r:r["raw"].usage_metadata), retries=self.retries)
        if response.get("parsing_error") or response.get("parsed") is None:
            raise ValueError("Model structured output validation failed")
        self.last_response_model=response["raw"].response_metadata.get("model_name") or response["raw"].response_metadata.get("model_version")
        raw_usage = response["raw"].usage_metadata
        usage = {k: raw_usage[k] for k in ("input_tokens", "output_tokens", "total_tokens") if k in raw_usage} if raw_usage else None
        parsed = response["parsed"]
        if isinstance(parsed, dict): parsed = translate(parsed, reverse)
        if role == "reviewer" and isinstance(parsed, dict):
            # Source hydration is mechanical, not a semantic support judgment.
            parsed = dict(parsed)
            claims = []
            steps = context.get("plan", {}).get("grounded_steps", [])
            for item in parsed.get("claim_support", []):
                item = dict(item)
                if "claim" in item or "quotes" in item:
                    raise ValueError("Reviewer must select indexed claims and source passages")
                index = item.get("step_index", -1)
                if not isinstance(index,int) or not 0 <= index < len(steps):
                    raise ValueError("Invalid claim assessment index")
                ids = item.get("evidence_ids", [])
                if not set(ids).issubset(set(steps[index]["evidence_ids"]) & sources.keys()):
                    raise ValueError("Claim assessment does not match recommendation citations")
                claims.append(dict(item, claim=steps[index]["recommendation"], quotes={key:sources[key]["text"] for key in ids}))
            parsed["claim_support"] = claims
        if role == "planner":
            if not isinstance(parsed, dict) or "steps" in parsed:
                raise ValueError("Planner must return only evidence-linked recommendations")
            if APP_ACTION_FIELDS.intersection(parsed.get("action", {})):
                raise ValueError("Planner cannot select application-owned execution fields")
            parsed = dict(parsed, steps=[GroundedStep.model_validate(step).recommendation for step in parsed.get("grounded_steps", [])])
            parsed.setdefault("evidence", [])
        validated = module.SCHEMA.model_validate(parsed)
        if role == "planner":
            # Citation IDs select source-owned metadata; never ask the model to invent missing provenance.
            retrieved = {item["evidence_id"]: item for item in context.get("evidence", [])}
            relevant = set(context.get("assessment", {}).get("relevant_ids", []))
            cited = set(validated.action.evidence_ids) | {key for step in validated.grounded_steps for key in step.evidence_ids}
            if not cited.issubset(retrieved.keys() & relevant):
                raise ValueError("Unknown or unassessed planner citation ID")
            provided = {ref.evidence_id for ref in validated.evidence}
            for key in sorted(cited - provided):
                source = RetrievedEvidence.model_validate(retrieved[key])
                validated.evidence.append(EvidenceReference(evidence_id=key,source=source.source_path,excerpt=source.text,verification="retrieved"))
            # Retain supplied references verbatim so the existing provenance validator still rejects mismatches.
            validated = module.SCHEMA.model_validate(validated.model_dump())
        return validated, usage


class DeterministicAgents:
    """Explicit local demo/test mode, never a fallback for live failures."""
    mode = "deterministic"

    def call(self, role, context):
        if role == "intake":
            text = str(context["request"]).lower()
            category = "security" if any(w in text for w in ("credential compromise", "data exposure", "unauthorized access", "security incident")) else (
                "performance" if any(w in text for w in ("latency", "slow", "connection", "53300")) else (
                    "availability" if any(w in text for w in ("api", "503", "outage", "unavailable", "deployment")) else "other"))
            return Classification(category=category, severity="critical" if category == "security" else "medium", summary=context["request"]["title"]), None
        if role == "knowledge_query":
            first = "POL-TICKET mandatory evidence POL-CHANGE authorization"
            if context.get("assessment", {}).get("missing_information"):
                first = " ".join(context["assessment"]["missing_information"])[:1200]
            return KnowledgeQueries(information_needs=["Current mandatory policies", "Incident-specific investigation"],
                policy_questions=["What fields and authorization are mandatory?"], queries=[
                    first,
                    "POL-ESC ownership POL-SEV classification",
                    context["request"]["title"] + " " + context["request"]["description"] + (
                        " POL-SEC queue" if context["classification"]["category"] == "security" else " triage")]), None
        if role == "knowledge_assess":
            from opspilot.knowledge.grounding import required_sections
            evidence = context["evidence"]
            present = {(e["document_id"], e["section_id"]) for e in evidence if e["document_type"] == "policy"}
            missing = sorted(required_sections(context["classification"]) - present)
            return EvidenceAssessment(sufficient=not missing, relevant_ids=[e["evidence_id"] for e in evidence],
                missing_information=[f"Missing policy section: {doc}/{section}" for doc, section in missing],
                conflicts=[], explanation="Deterministic coverage check only; not a semantic relevance judgment."), None
        if role == "planner":
            request = context["request"]
            relevant = set(context["assessment"]["relevant_ids"])
            evidence = [e for e in context["evidence"] if e["evidence_id"] in relevant]
            action_ids = [e["evidence_id"] for e in evidence if (e["document_id"], e["section_id"]) in {
                ("POL-TICKET", "mandatory"), ("POL-CHANGE", "authorization")}]
            owner = "Database On-call" if any(w in str(request).lower() for w in ("connection", "53300", "ledger")) else "Platform On-call"
            steps = ["Record incident with mandatory fields and unverified impact", "Ask the provisional on-call owner to verify impact; do not change production"]
            requested = str(request).lower()
            runbook_doc = "RUN-DB" if "connection" in requested or "53300" in requested else (
                "RUN-DEPLOY" if "deployment" in requested or "release" in requested else (
                    "RUN-PERF" if "latency" in requested or "slow" in requested else "RUN-TRIAGE"))
            guidance = next((e for e in evidence if e["document_id"] == runbook_doc), None)
            if guidance:
                # The deterministic agent selects a quoted advisory recommendation, not an invented diagnosis.
                steps.append("Ask the operator to review advisory guidance: " + guidance["section"])
            citation_ids = action_ids + ([guidance["evidence_id"]] if guidance else [])
            refs = [EvidenceReference(source=e["source_path"], excerpt=e["text"], verification="retrieved", evidence_id=e["evidence_id"])
                    for e in evidence if e["evidence_id"] in citation_ids]
            if context.get('human_revision_history'):
                request=dict(request,title=request['title']+' (reviewed)' if len(request['title'])<185 else request['title'])
            return ExecutionPlan(rationale="Record an unverified incident for human investigation.",
                steps=steps, grounded_steps=[GroundedStep(recommendation=step, evidence_ids=(
                    [guidance["evidence_id"]] if guidance and i == 2 else action_ids)) for i, step in enumerate(steps)],
                evidence=refs, assumptions=["Incident symptoms and impact are unverified"], missing_information=["Confirmed impact"],
                action=ProposedAction(title=request["title"], body=request["description"], evidence_ids=action_ids,
                    incident_service=request["service"], incident_severity=context["classification"]["severity"],
                    impact="unverified", owner=owner)), None
        sources={e['evidence_id']:e for e in context['evidence']}
        claims=[ClaimSupport(step_index=i,claim=step['recommendation'],evidence_ids=step['evidence_ids'],
            quotes={key:sources[key]['text'][:200] for key in step['evidence_ids']},support='supported',
            explanation='Deterministic plumbing assessment only; not live semantic entailment') for i,step in enumerate(context['plan']['grounded_steps'])]
        return RiskReview(claim_support=claims,verdict="acceptable", risks=["Incident claims are unverified"],
                          evidence_ids=context["plan"]["action"]["evidence_ids"],
                          feedback=("Only the exact application-bound GitHub coordination issue may be created after human approval."
                              if context["plan"]["action"]["execution_mode"] == "github" else
                              "Only a simulated ticket is authorized after human approval.")), None
