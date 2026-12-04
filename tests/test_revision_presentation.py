"""Display summaries must preserve exact approval/history data and expose actual changes."""
from copy import deepcopy
from opspilot.frontend.presentation import revision_changes


def test_revision_summary_shows_changed_clause_and_removed_fields_without_mutation():
    revision={'original_plan':{'action':{'title':'Investigate','body':'## Context\nUnchanged\n## Scope\nRollback requested\n','labels':['old']}},
              'revised_plan':{'action':{'title':'Coordinate only','body':'## Context\nUnchanged\n## Scope\nNo rollback authorized\n'}}}
    original=deepcopy(revision)
    rows={r['Field']:r for r in revision_changes(revision)}
    assert rows['Title']['After']=='Coordinate only'
    assert 'No rollback authorized' in rows['Body']['After']
    assert 'Unchanged' not in rows['Body']['After']
    assert rows['Labels']['After']=='Not set'
    assert revision==original


def test_revision_summary_bounds_long_values_and_handles_missing_plans():
    assert revision_changes({})==[]
    assert revision_changes({'original_plan':None,'revised_plan':None})==[]
    rows=revision_changes({'original_plan':{'action':{'body':'original'}},'revised_plan':{'action':{'body':'long '*2000}}})
    assert len(rows[0]['After'])<=300
