from time import perf_counter
import re

from langgraph.types import interrupt
from uuid import uuid5,NAMESPACE_URL
from opspilot.schemas import ClarificationRequest, ClarificationQuestion, ClarificationResponse

from opspilot.agents import intake, planner, reviewer
from opspilot.schemas import ActivityEvent, ApprovalDecision, ExecutionPlan, RiskReview, KnowledgeQueries, EvidenceAssessment, action_hash
from opspilot.knowledge.grounding import required_sections, validate_ids, validate_plan, policy_violations
from opspilot.knowledge.index import IndexNotReady, reciprocal_rank_fusion
from opspilot.services.actions import bind_action


class Nodes:
    def __init__(self, agents, store, executor, knowledge, settings):
        self.agents, self.store, self.executor = agents, store, executor
        self.knowledge, self.settings = knowledge, settings

    def tracked(self, name, fn):
        def run(state):
            started = perf_counter()
            provenance = {"provider": getattr(self.agents,"provider",self.agents.mode),
                          "model": getattr(self.agents,"model_id",None)} if name in {"intake","planning","reviewing","knowledge_query","evidence_assessment"} else {}
            self.store.patch_projection(state["workflow_id"], {"failure_node":name})
            self.store.event(ActivityEvent(workflow_id=state["workflow_id"], node=name, status="started", metadata=provenance))
            try:
                if getattr(self.store,"shutdown_event",None) and self.store.shutdown_event.is_set():
                    from opspilot.services.providers import ShutdownRequested
                    raise ShutdownRequested("Runner shutdown; deliberate recovery required")
                update, usage = fn(state)
            except Exception as exc:
                self.store.event(ActivityEvent(workflow_id=state["workflow_id"], node=name, status="failed",
                    duration_ms=(perf_counter()-started)*1000, detail=type(exc).__name__,metadata=provenance))
                raise
            self.store.patch_projection(state["workflow_id"], update)
            self.store.event(ActivityEvent(workflow_id=state["workflow_id"], node=name, status="completed",
                duration_ms=(perf_counter()-started)*1000, token_usage=usage,
                metadata={**provenance, **({"response_model":getattr(self.agents,"last_response_model",None)} if provenance else {}), "revisions": update.get("revisions",state.get("revisions",0)), "round": update.get("retrieval_round", state.get("retrieval_round", 0)),
                    **({"sufficient": update["assessment"]["sufficient"]} if "assessment" in update else {})}))
            return update
        return run

    def intake(self, state):
        value, usage = self.agents.call("intake", {"request": state["request"],"clarification_history":state.get("clarification_history",[])})
        classification=intake.SCHEMA.model_validate(value)
        update={"classification":classification.model_dump(mode="json"),"clarification":None,"status":"running"}
        # Security cannot use the general adapter, regardless of further answers.
        # Preserve policy retrieval/review for an evidence-backed blocked report.
        if state.get("interactive") and classification.category != "security":
            questions=list(classification.clarification_questions)
            if state["request"]["service"].strip().lower() in {"unknown","unspecified","unclear","?"}:
                questions=[ClarificationQuestion(question_id="service",question="Which service is affected?",why="Determines ownership and applicable runbooks.")]+[q for q in questions if q.question_id!='service']
            ambiguous=state['request']['service'].strip().lower() in {'unknown','unspecified','unclear','?'} or any(w in (state['request']['title']+' '+state['request']['description']).lower() for w in ('something','unclear','not sure','unknown','unspecified'))
            if classification.category=='other' and not ambiguous:
                return dict(update,status='blocked'),usage
            if classification.category=='other' and not any(q.question_id=='context' for q in questions):
                questions.append(ClarificationQuestion(question_id="context",question="What operational symptoms and scope were observed?",why="Determines incident classification and whether an operational response is supported."))
            asked={q["question_id"] for h in state.get("clarification_history",[]) for q in h["request"]["questions"]}
            questions=[q for q in {q.question_id:q for q in questions}.values() if q.required or q.question_id not in asked][:3]
            if any(q.required for q in questions):
                round_number=state.get("clarification_round",0)
                if round_number>=self.settings.clarification_limit:update["status"]="blocked"
                else:
                    request=ClarificationRequest(clarification_id=str(uuid5(NAMESPACE_URL,f"{state['workflow_id']}:clarify:{state.get('decision_generation',0)}:{round_number+1}")),round=round_number+1,questions=questions)
                    update.update(clarification=request.model_dump(),status="awaiting_clarification")
        return update, usage

    def planning(self, state):
        context = {k: state[k] for k in ("request", "classification", "review", "revision_history", "evidence", "assessment", "human_revision_history", "clarification_history") if k in state}
        # Supply only assessed relevant sources; retain strict rejection of unknown citations.
        relevant=set(state['assessment']['relevant_ids'])
        context['evidence']=[e for e in state['evidence'] if e['evidence_id'] in relevant]
        value, usage = self.agents.call("planner", context)
        plan = planner.SCHEMA.model_validate(value)
        validate_plan(state, plan)
        plan.action = bind_action(state, plan, self.settings)
        return {"plan": plan.model_dump(mode="json"),
                "action_hash": action_hash(plan.action)}, usage

    def reviewing(self, state):
        value, usage = self.agents.call("reviewer", {"request": state["request"], "plan": state["plan"],
            "classification": state["classification"], "evidence": state["evidence"], "assessment": state["assessment"],"human_revision_history":state.get("human_revision_history",[])})
        review = reviewer.SCHEMA.model_validate(value)
        validate_ids(review.evidence_ids, {e["evidence_id"] for e in state["evidence"]})
        violations = policy_violations(state, ExecutionPlan.model_validate(state["plan"]))
        if review.verdict == "acceptable":
            sections = {(e["document_id"], e["section_id"]) for e in state["evidence"] if e["evidence_id"] in review.evidence_ids and e["document_type"] == "policy"}
            if not {("POL-TICKET", "mandatory"), ("POL-CHANGE", "authorization")}.issubset(sections):
                violations.append("Independent review must cite mandatory ticket and change policies")
        if state.get('evidence_intelligence'):
            from opspilot.knowledge.grounding import claim_support_issues
            violations+=claim_support_issues(state,review)
        review.mandatory_violations = list(dict.fromkeys(review.mandatory_violations + violations))[:8]
        if review.mandatory_violations and review.verdict == "acceptable":
            review.verdict = "revise"
            review.feedback += " Mandatory violations: " + "; ".join(review.mandatory_violations)
        revisions = state.get("revisions", 0)
        history = state.get("revision_history", []) + [{"revision": revisions, "plan": state["plan"],
                                                       "review": review.model_dump(mode="json")}]
        blocked = review.verdict == "blocked" or (review.verdict == "revise" and revisions >= 2)
        human_history=state.get("human_revision_history",[])
        if human_history:
            human_history=[*human_history[:-1],dict(human_history[-1],revised_plan=state["plan"],review=review.model_dump(),evidence_ids=[e["evidence_id"] for e in state["evidence"]])]
        return {"review": review.model_dump(mode="json"), "revision_history": history,"human_revision_history":human_history,
                "revisions": revisions + (1 if review.verdict == "revise" and not blocked else 0),
                "status": "blocked" if blocked else "running"}, usage

    def prepare_approval(self, state):
        from opspilot.knowledge.grounding import execution_gate
        execution_gate(state)
        history=state.get("human_revision_history",[])
        if history and "revised_plan" not in history[-1]:
            history=[*history[:-1],dict(history[-1],revised_plan=state["plan"],review=state["review"],evidence_ids=[e["evidence_id"] for e in state["evidence"]])]
        return {"status": "awaiting_approval","human_revision_history":history}, None

    def knowledge_query(self, state):
        context = {k: state[k] for k in ("request", "classification", "assessment", "retrieval_round", "human_revision_history") if k in state}
        value, usage = self.agents.call("knowledge_query", context)
        queries = KnowledgeQueries.model_validate(value)
        if any(not q.strip() or len(q) > 1200 for q in queries.queries):
            raise ValueError("Invalid retrieval query length")
        if any(re.search(r"sk-(?:proj-)?[A-Za-z0-9_-]{10,}|ghp_[A-Za-z0-9]+|password\s*=|bearer\s+[A-Za-z0-9._-]+", q, re.I) for q in queries.queries):
            raise ValueError("Potential credentials prohibited in retrieval queries")
        return {"knowledge_queries": queries.model_dump()}, usage

    def retrieve(self, state):
        started = perf_counter()
        history = state.get("retrieval_history", [])
        round_number = state.get("retrieval_round", 0)
        try:
            before = self.knowledge.status()
            if not before["ready"]:
                raise IndexNotReady("Knowledge index is unavailable")
            lanes=[];quarantined=[]
            if self.settings.evidence_lanes:
                from opspilot.knowledge.lanes import retrieve_lanes
                evidence,lanes,quarantined=retrieve_lanes(self.knowledge,state["knowledge_queries"]["queries"],state["classification"],
                    self.settings.opspilot_retrieval_mode,self.settings.opspilot_retrieval_top_k,self.settings.opspilot_context_chars)
            else:
                hits = [self.knowledge.retrieve(query, mode=self.settings.opspilot_retrieval_mode,
                    top_k=self.settings.opspilot_retrieval_top_k, context_chars=self.settings.opspilot_context_chars)
                    for query in state["knowledge_queries"]["queries"]]
                all_evidence = {e.evidence_id: e for group in hits for e in group}
                ordered, fused = reciprocal_rank_fusion([[e.evidence_id for e in group] for group in hits])
                # Mandatory policy coverage rerank ONLY among actual retrieved hits; no sources injected.
                required = required_sections(state["classification"])
                ordered.sort(key=lambda key: 0 if (all_evidence[key].document_id, all_evidence[key].section_id) in required else 1)
                evidence, used = [], 0
                for key in ordered:
                    item = all_evidence[key]
                    if used + len(item.text) <= self.settings.opspilot_context_chars:
                        evidence.append(dict(item.model_dump(), rank=len(evidence)+1, score=fused[key]))
                        used += len(item.text)
                    if len(evidence) == 12:
                        break
            update = {"evidence": evidence,"evidence_lanes":lanes,"quarantined_evidence":quarantined, "index_identity": before["embedding_provider"],
                      "index_fingerprint": before["fingerprint"]}
            after = self.knowledge.status()
            if after != before:
                raise IndexNotReady("Index changed during retrieval")
        except IndexNotReady:
            update = {"evidence": []}
        record = {"round": round_number, "queries": state["knowledge_queries"]["queries"],
                  "mode": self.settings.opspilot_retrieval_mode, "chunk_ids": [e["evidence_id"] for e in update["evidence"]],
                  "duration_ms": round((perf_counter()-started)*1000, 2),"lanes":update.get("evidence_lanes",[]),"quarantined_ids":update.get("quarantined_evidence",[])}
        self.store.event(ActivityEvent(workflow_id=state["workflow_id"], node="retrieval", status="retrieved", metadata=record,
                                      duration_ms=record["duration_ms"]))
        return dict(update, retrieval_history=history+[record]), None

    def assess(self, state):
        value, usage = self.agents.call("knowledge_assess", {k: state[k] for k in ("request", "classification", "evidence", "human_revision_history") if k in state})
        assessment = EvidenceAssessment.model_validate(value)
        evidence = {e["evidence_id"]: e for e in state["evidence"]}
        validate_ids(assessment.relevant_ids, evidence)
        present = {(evidence[key]["document_id"], evidence[key]["section_id"]) for key in assessment.relevant_ids
                   if evidence[key]["document_type"] == "policy"}
        from opspilot.knowledge.lanes import authority_conflicts
        assessment.conflicts=list(dict.fromkeys(assessment.conflicts+authority_conflicts(state["evidence"])))[:5]
        missing = required_sections(state["classification"]) - present
        if missing or assessment.conflicts or state["classification"]["category"] == "other":
            assessment.sufficient = False
            assessment.missing_information += [f"Required policy: {doc}/{section}" for doc, section in sorted(missing)]
            if state["classification"]["category"] == "other":
                assessment.missing_information.append("Unsupported or ambiguous incident category; human clarification required")
            assessment.missing_information = list(dict.fromkeys(assessment.missing_information))[:8]
        retry = state.get("retrieval_round", 0)
        blocked = not assessment.sufficient and retry >= 1  # Initial round plus ONE reformulation.
        return {"assessment": assessment.model_dump(), "retrieval_round": retry + (0 if assessment.sufficient or blocked else 1),
                "status": "blocked" if blocked else "running"}, usage

    def approval(self, state):
        # No logging, writes, or other side effects before interrupt: this node replays on resume.
        value = interrupt({"workflow_id": state["workflow_id"], "action": state["plan"]["action"],
                           "action_hash": state["action_hash"], "execution_mode": state["plan"]["action"]["execution_mode"]})
        decision = ApprovalDecision.model_validate(value)
        if state.get("decision_generation",0)>0 and (decision.generation!=state["decision_generation"] or decision.workflow_id!=state["workflow_id"]):
            raise ValueError("Stale decision generation")
        if decision.action_hash != action_hash(ExecutionPlan.model_validate(state["plan"]).action):
            raise ValueError("Stale approval")
        history=state.get("approval_history",[])+[{"generation":state.get("decision_generation",0),"decision":decision.model_dump(exclude_none=True),"action_hash":state["action_hash"]}]
        if decision.decision=="request_changes":
            if not decision.feedback or state.get("human_revisions",0)>=self.settings.human_revision_limit:raise ValueError("Human revision unavailable")
            self.store.revoke_pending_authorization(state["workflow_id"])
            feedback=decision.feedback
            request=dict(state["request"])
            if feedback.scope=="facts":
                if feedback.service:request["service"]=feedback.service
                if feedback.description:request["description"]=feedback.description
            route="intake" if feedback.scope=="facts" else "knowledge_query" if feedback.scope=="evidence" else "planning"
            revisions=state.get("human_revision_history",[])+[{"revision":state.get("human_revisions",0)+1,"original_plan":state["plan"],"feedback":feedback.model_dump(),"previous_evidence_ids":[e["evidence_id"] for e in state["evidence"]]}]
            return {"approval":{},"action_hash":None,"plan":{},"review":{},"status":"running","revision_route":route,
                "decision_generation":state.get("decision_generation",0)+1,"human_revisions":state.get("human_revisions",0)+1,
                "human_revision_history":revisions,"approval_history":history,"request":request,
                **({"evidence":[],"assessment":{},"retrieval_round":0} if route!='planning' else {})}
        return {"approval":decision.model_dump(exclude_none=True),"approval_history":history,"status":"running" if decision.decision=='approved' else 'rejected'}

    def clarification_interrupt(self,state):
        response=ClarificationResponse.model_validate(interrupt({"kind":"clarification",**state["clarification"]}))
        request=ClarificationRequest.model_validate(state["clarification"])
        if response.workflow_id!=state["workflow_id"] or response.clarification_id!=request.clarification_id:raise ValueError("Stale clarification")
        allowed={q.question_id for q in request.questions}
        if (set(response.answers)|set(response.unavailable))-allowed:raise ValueError("Unknown answer ID")
        if any(not isinstance(v,str) or not v.strip() or len(v)>1200 for v in response.answers.values()):raise ValueError("Invalid answer")
        missing=[q.question_id for q in request.questions if q.required and (q.question_id in response.unavailable or not response.answers.get(q.question_id,'').strip())]
        effective=dict(state["request"])
        if response.answers.get("service"):effective["service"]=response.answers["service"][:200]
        extra="\n".join(f"User-provided {k}: {v}" for k,v in response.answers.items() if k!='service')
        if extra:effective["description"]=(effective["description"]+"\n"+extra)[-12000:]
        history=state.get("clarification_history",[])+[{"request":request.model_dump(),"response":response.model_dump(),"provenance":"user_provided_unverified"}]
        update={"request":effective,"clarification_round":request.round,"clarification_history":history,
                "clarification":None,"status":"blocked" if missing else "running"}
        self.store.patch_projection(state["workflow_id"],update)
        self.store.event(ActivityEvent(workflow_id=state["workflow_id"],node="clarification",status="answered",metadata={"round":request.round,"unavailable_ids":response.unavailable}))
        return update

    def execute(self, state):
        return {"result": self.executor.execute(state).model_dump()}, None

    def reporting(self, state):
        if state.get("result"):
            outcome = state["result"]["status"]
            status = "completed" if outcome in {"succeeded", "simulated"} else (
                "failed" if outcome == "failed" else "reconciliation_required")
            return {"status": status, "report": state["result"]["message"]}, None
        return {"report": "Execution blocked by evidence or risk review." if state["status"] == "blocked" else "Human rejected action; no execution."}, None
