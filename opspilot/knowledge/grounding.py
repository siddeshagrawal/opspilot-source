from opspilot.schemas import EvidenceAssessment, ExecutionPlan, RetrievedEvidence, RiskReview

CORE_SECTIONS = {("POL-TICKET", "mandatory"), ("POL-TICKET", "evidence"),
                 ("POL-CHANGE", "authorization"), ("POL-ESC", "ownership"), ("POL-SEV", "classification")}


def required_sections(classification):
    required = set(CORE_SECTIONS)
    if classification["category"] == "security":
        required.add(("POL-SEC", "queue"))
    return required


def validated_evidence(state):
    evidence = [RetrievedEvidence.model_validate(e) for e in state.get("evidence", [])]
    ids = {e.evidence_id for e in evidence}
    if len(ids) != len(evidence):
        raise ValueError("Duplicate evidence IDs")
    return {e.evidence_id: e for e in evidence}


def validate_ids(ids, evidence):
    if any(key not in evidence for key in ids):
        raise ValueError("Unknown or fabricated citation ID")


def evidence_gate(state):
    if state.get("schema_version") != 3:
        raise ValueError("Legacy checkpoint requires a new evidence-grounded workflow")
    evidence = validated_evidence(state)
    assessment = EvidenceAssessment.model_validate(state["assessment"])
    validate_ids(assessment.relevant_ids, evidence)
    relevant = {key: evidence[key] for key in assessment.relevant_ids}
    present = {(e.document_id, e.section_id) for e in relevant.values() if e.document_type == "policy"}
    if not assessment.sufficient or assessment.conflicts or state["classification"]["category"] == "other" or not required_sections(state["classification"]).issubset(present):
        raise ValueError("Insufficient or conflicting mandatory evidence")
    return relevant


def validate_plan(state, plan: ExecutionPlan):
    evidence = evidence_gate(state)
    for ref in plan.evidence:
        if ref.verification != "retrieved" or ref.evidence_id not in evidence:
            raise ValueError("Invalid evidence reference")
        source = evidence[ref.evidence_id]
        if ref.source != source.source_path or ref.excerpt != source.text:
            raise ValueError("Citation provenance does not match retrieved text")
    if not plan.grounded_steps or plan.steps != [step.recommendation for step in plan.grounded_steps]:
        raise ValueError("Every recommendation must have structured evidence support")
    for step in plan.grounded_steps:
        validate_ids(step.evidence_ids, evidence)
    if not plan.action.evidence_ids:
        raise ValueError("Proposed action requires citations")
    validate_ids(plan.action.evidence_ids, evidence)
    cited = {key for step in plan.grounded_steps for key in step.evidence_ids} | set(plan.action.evidence_ids)
    if not cited.issubset({ref.evidence_id for ref in plan.evidence}):
        raise ValueError("Citations require exact provenance references")
    action_sections = {(evidence[key].document_id, evidence[key].section_id) for key in plan.action.evidence_ids
                       if evidence[key].document_type == "policy"}
    if not {("POL-TICKET", "mandatory"), ("POL-CHANGE", "authorization")}.issubset(action_sections):
        raise ValueError("Ticket action must cite mandatory ticket and authorization policy")


def policy_violations(state, plan):
    """Allowlisted critical executable constraints; semantic entailment still needs independent review."""
    violations = []
    action = plan.action
    if not all([action.incident_service.strip(), action.incident_severity, action.impact.strip(), action.owner.strip()]):
        violations.append("TKT-001: mandatory ticket fields are missing")
    if action.incident_service != state["request"]["service"] or action.incident_severity != state["classification"]["severity"]:
        violations.append("TKT-001: service/severity must match incident classification")
    text_context = str(state["request"]).lower()
    expected_owner = "Database On-call" if any(w in text_context for w in ("connection", "53300", "ledger")) else "Platform On-call"
    if state["classification"]["category"] != "security" and action.owner != expected_owner:
        violations.append("POL-ESC ownership: ticket owner must follow current matrix")
    if state["classification"]["category"] == "security":
        violations.append("SEC-002: security incidents require a restricted adapter; general queue prohibited")
    text = " ".join([action.title, action.body]).lower()
    if any(marker in text for marker in ("-----begin private key", "sk-proj-", "ghp_", "password=")):
        violations.append("SEC-001: apparent credentials prohibited in ticket payload")
    return violations


def execution_gate(state):
    if state.get('decision_generation',0)>0 and state.get('approval'):
        approval=state['approval']
        if approval.get('generation')!=state['decision_generation'] or approval.get('workflow_id')!=state['workflow_id']:
            raise ValueError('Stale approval generation')
    plan = ExecutionPlan.model_validate(state["plan"])
    validate_plan(state, plan)
    review = RiskReview.model_validate(state["review"])
    relevant = evidence_gate(state)
    if state.get("evidence_intelligence") and claim_support_issues(state,review):raise ValueError("Unsupported or unassessed recommendations")
    validate_ids(review.evidence_ids, relevant)
    reviewed_sections = {(relevant[key].document_id, relevant[key].section_id) for key in review.evidence_ids
                         if relevant[key].document_type == "policy"}
    if not {("POL-TICKET", "mandatory"), ("POL-CHANGE", "authorization")}.issubset(reviewed_sections):
        raise ValueError("Risk review must cite binding action policies")
    if review.mandatory_violations or policy_violations(state, plan):
        raise ValueError("Unresolved mandatory policy violations")


def claim_support_issues(state,review):
    evidence=validated_evidence(state);steps=state['plan']['grounded_steps'];seen=set();issues=[]
    for claim in review.claim_support:
        if claim.step_index in seen or claim.step_index>=len(steps):raise ValueError('Invalid claim assessment index')
        seen.add(claim.step_index);step=steps[claim.step_index]
        if claim.claim!=step['recommendation'] or not set(claim.evidence_ids).issubset(step['evidence_ids']):raise ValueError('Claim assessment does not match recommendation citations')
        validate_ids(claim.evidence_ids,evidence)
        if set(claim.quotes)!=set(claim.evidence_ids):raise ValueError('Each assessed citation needs an exact retrieved quote')
        for key,quote in claim.quotes.items():
            if not quote.strip() or quote not in evidence[key].text:raise ValueError('Assessed quote is not in retrieved source')
        if claim.support!='supported':issues.append('Unsupported/uncertain recommendation '+str(claim.step_index))
    if seen!=set(range(len(steps))):issues.append('Every recommendation needs independent support assessment')
    return issues
