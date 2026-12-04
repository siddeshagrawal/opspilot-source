"""Release-only rendering regression; no live calls or historical payload mutation."""
import copy
import pytest
from opspilot.schemas import ExecutionPlan,ProposedAction,GroundedStep
from opspilot.services.actions import bind_action,incident_summary
from opspilot.config import Settings

def test_revised_body_has_one_canonical_section_and_input_history_unchanged():
    body='## Incident summary\n## Incident summary\nUnverified Aurora latency.\n\n## Impact and severity\nOld impact\n\n## Ownership / escalation queue\nOld owner\n\n## Proposed response steps — not performed\nOld steps\n\n## Risks and outstanding information\nOld assumptions'
    plan=ExecutionPlan(rationale='Coordinate',steps=['Verify symptoms'],grounded_steps=[GroundedStep(recommendation='Verify symptoms',evidence_ids=['policy'])],evidence=[],action=ProposedAction(title='Aurora incident',body=body,incident_service='Aurora API',incident_severity='high',impact='unverified',owner='Platform On-call'),assumptions=['Unverified observations'])
    original=copy.deepcopy(plan.model_dump());state={'workflow_id':'release-render-test','evidence':[],'revision_history':[copy.deepcopy(original)]};history=copy.deepcopy(state)
    action=bind_action(state,plan,Settings(_env_file=None,app_auth_token='test'))
    for section in ['Incident summary','Impact and severity','Ownership / escalation queue','Proposed response steps — not performed','Risks and outstanding information','Supporting policy and evidence references','Correlation']:
        assert action.body.count('## '+section+'\n')==1
    assert 'Unverified Aurora latency.' in action.body and 'Old impact' not in action.body
    assert plan.model_dump()==original and state==history
    assert action.body.count('opspilot-action:')==1

def test_non_application_context_is_preserved_and_empty_summary_rejected():
    assert incident_summary('Unverified symptoms\n\n## Diagnostic context\nRead-only request')=='Unverified symptoms\n\n## Diagnostic context\nRead-only request'
    with pytest.raises(ValueError,match='summary'):incident_summary('## Impact and severity\nUnknown')

def test_security_precedence_prompt_preserves_prohibition():
    from opspilot.agents.knowledge_assess import PROMPT
    assert 'Security On-call' in PROMPT and 'overriding normal service ownership' in PROMPT
    assert 'fail closed' in PROMPT and 'do not invent a restricted adapter' in PROMPT
