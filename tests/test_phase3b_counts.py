"""Offline executable specification; annotated AST/tokens, not a Lucene emulator."""
import json
from pathlib import Path

import pytest

from phase2_reference import matches, occurrences, windows
from radiotalk.common import epoch_ns, parse_time
from radiotalk.events import validate_event
from radiotalk.query import validate_query

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / 'tests/fixtures/phase3b/events_and_counts.json').read_text())
POLICY = json.loads((ROOT / 'config/context_policy.json').read_text())
QUERY_POLICY = json.loads((ROOT / 'config/query_policy.json').read_text())


def metadata_eligible(record, filters):
    """Explicit test-only keyword predicate: list OR, field AND, exact spelling."""
    fields = {'callsigns': 'callsign', 'states': 'state', 'cities': 'city', 'show_names': 'show_name'}
    if any(record.get(field) not in filters[key] for key, field in fields.items() if key in filters):
        return False
    if 'show_name_missing' in filters:
        return (record.get('show_name') is None) == filters['show_name_missing']
    return True


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['name'])
def test_saved_event_exact_populations_and_occurrence_scopes(case):
    event = validate_event(case['event'])
    # Validate raw syntax with the existing guard; the annotated AST remains the
    # offline truth table. Only live engine tests can establish Lucene parity.
    validate_query(event['query'], QUERY_POLICY)
    start, end = map(parse_time, [event['search_start'], event['search_end']])
    def eligible(record):
        return (start <= epoch_ns(record['segment_start_time']) < end and
                metadata_eligible(record, event.get('filters', {})))
    groups = sorted(windows(case['records'], POLICY), key=lambda w: [r['id'] for r in w['records']])
    assert [[r['id'] for r in w['records']] for w in groups] == case['expected_windows']
    selected_snippets = [r for r in case['records'] if eligible(r) and matches([r], case['query_ast'])]
    # Never remove ineligible constituents and then rebuild a seemingly valid hit.
    selected_contexts = [w for w in groups if all(eligible(r) for r in w['records']) and
                         matches(w['records'], case['query_ast'])]
    assert [r['id'] for r in selected_snippets] == case['expected_snippet_ids']
    assert [[r['id'] for r in w['records']] for w in selected_contexts] == case['expected_context_members']
    constituent_ids = {r['id'] for w in selected_contexts for r in w['records']}
    target = event['measurements'][0]
    observed = {
        'matching_snippet_count': len(selected_snippets),
        'matching_context_count': len(selected_contexts),
        'snippets_in_matching_contexts_count': len(constituent_ids),
        'occurrences': {
            'matching_snippets': sum(len(occurrences([r], target)) for r in selected_snippets),
            'matching_contexts': sum(len(occurrences(w['records'], target)) for w in selected_contexts),
            'snippets_in_matching_contexts': sum(len(occurrences([r], target)) for w in selected_contexts for r in w['records'])}}
    assert observed == case['expected']
    assert len(constituent_ids) == sum(len(w['records']) for w in selected_contexts)


def test_fixture_cases_have_unique_ids_and_reliable_manual_tokens():
    assert len({c['event']['event_id'] for c in CASES}) == len(CASES)
    for case in CASES:
        assert len({r['id'] for r in case['records']}) == len(case['records'])
        # Fixtures deliberately use only simple lowercase ASCII words. This is
        # an annotation sanity check, not a production tokenizer/parity claim.
        for record in case['records']:
            assert record['content'] == ' '.join(record['tokens'])
            assert all(token.isascii() and token.isalpha() and token.islower() for token in record['tokens'])
