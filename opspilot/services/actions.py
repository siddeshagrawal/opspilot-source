import re
from uuid import NAMESPACE_URL, uuid5

from opspilot.schemas import ExecutionPlan, ProposedAction


def marker(action):
    return f"<!-- opspilot-action:{action.action_id} -->"


def incident_summary(body: str) -> str:
    """New proposals only: application-owned sections are rendered from canonical fields.

    Models may copy a prior rendered ticket on revision. Keep its incident summary
    and any non-application sections; never mutate the input plan or stored history.
    """
    owned = {"impact and severity", "ownership / escalation queue",
             "proposed response steps — not performed", "risks and outstanding information",
             "supporting policy and evidence references", "correlation"}
    parts = re.split(r"(?m)^##[ \t]+([^\n]+)\n?", body.replace("\r\n", "\n"))
    summaries = [parts[0].strip()] if parts[0].strip() else []
    for title, content in zip(parts[1::2], parts[2::2]):
        heading=title.strip().lower()
        if heading in owned: continue
        fragment=content.strip() if heading == "incident summary" else "## " + title.strip() + "\n" + content.strip()
        if fragment and fragment not in summaries: summaries.append(fragment)
    if not summaries: raise ValueError("Proposed body requires an incident summary")
    return "\n\n".join(summaries)


def bind_action(state, plan: ExecutionPlan, settings) -> ProposedAction:
    """Render once BEFORE independent review/approval. No post-approval payload changes."""
    action = plan.action.model_copy(deep=True)
    if action.github_owner is not None or action.github_repo is not None or action.action_id or action.workflow_id:
        raise ValueError("Agent must not select execution correlation or repository fields")
    if "opspilot-action:" in action.body:
        raise ValueError("Reserved correlation marker in proposed body")
    action.execution_mode = settings.execution_mode
    action.github_owner = settings.github_owner if settings.execution_mode == "github" else None
    action.github_repo = settings.github_repo if settings.execution_mode == "github" else None
    action.workflow_id = state["workflow_id"]
    action.action_id = str(uuid5(NAMESPACE_URL, f"opspilot:{action.workflow_id}:incident-ticket"))
    citations = {key for step in plan.grounded_steps for key in step.evidence_ids} | set(action.evidence_ids)
    references = [f"- {e['evidence_id']} — {e['document_id']} v{e['version']}, {e['section']} ({e['document_type']}); {e['source_path']}"
                  for e in state["evidence"] if e["evidence_id"] in citations]
    body = "\n\n".join([
        "## Incident summary\n" + incident_summary(action.body),
        f"## Impact and severity\nService: {action.incident_service}\nSeverity: {action.incident_severity}\nImpact: {action.impact}",
        "## Ownership / escalation queue\n" + action.owner,
        "## Proposed response steps — not performed\n" + "\n".join(f"- {step}" for step in plan.steps),
        "## Risks and outstanding information\nIncident claims remain unverified. No infrastructure remediation has been performed.\n" +
            "\n".join(f"- {item}" for item in plan.assumptions + plan.missing_information),
        "## Supporting policy and evidence references\n" + "\n".join(references),
        f"## Correlation\nWorkflow: {action.workflow_id}\nAction: {action.action_id}\nExecution mode: {action.execution_mode}\nPayload version: 3\n{marker(action)}",
    ]).replace("\r\n", "\n")
    action.body = body
    return ProposedAction.model_validate(action.model_dump())
