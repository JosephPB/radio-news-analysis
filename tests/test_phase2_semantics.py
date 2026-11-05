import copy
import json
from pathlib import Path
import pytest
from phase2_reference import eligible, matches, ns, occurrences, utf16_length, windows

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT/'config/context_policy.json').read_text())
CASES = json.loads((ROOT/'tests/fixtures/phase2/semantics.json').read_text())


@pytest.mark.parametrize('case', CASES, ids=lambda c:c['name'])
def test_explicit_boolean_and_count_contract(case):
    # Raw query is a future live-engine contract; this oracle evaluates its
    # explicit AST over hand-annotated tokens, not a substitute Lucene parser.
    groups = sorted(windows(case['records'], POLICY), key=lambda w:[r['id'] for r in w['records']])
    assert [[r['id'] for r in w['records']] for w in groups] == case['expected_windows']
    snippets = [r for r in case['records'] if matches([r],case['ast'])]
    contexts = [i for i,w in enumerate(groups) if matches(w['records'],case['ast'])]
    assert [r['id'] for r in snippets] == case['expected_snippet_hits']
    assert contexts == case['expected_context_hits']
    selected = [groups[i] for i in contexts]
    counts = {'matching_snippets':sum(len(occurrences([r],case['measurement'])) for r in snippets),
              'matching_contexts':sum(len(occurrences(w['records'],case['measurement'])) for w in selected),
              'snippets_in_matching_contexts':sum(len(occurrences([r],case['measurement'])) for w in selected for r in w['records'])}
    assert counts == case['expected_occurrences']
    assert sorted(r['id'] for w in groups for r in w['records']) == sorted(r['id'] for r in case['records'])


def test_context_filter_does_not_leak_out_of_range_members():
    records = CASES[0]['records']
    start = records[1]['segment_start_time']
    end = records[1]['segment_end_time']
    assert eligible([records[1]], start, end)
    assert not eligible(records, start, end)  # do not trim/rebuild based on query
    assert not eligible([records[1]], start-1, start)  # exclusive upper bound


def test_reference_is_deterministic_and_policy_changes_identity():
    records = CASES[0]['records']
    a = windows(records, POLICY)
    assert windows(list(reversed(records)), POLICY) == a
    changed = {**POLICY, 'max_gap_seconds':3}
    assert windows(records, changed)[0]['id'] != a[0]['id']


def test_member_cap_is_a_real_boolean_boundary():
    policy = {**POLICY, 'max_members':1}
    groups = windows(CASES[0]['records'], policy)
    assert len(groups) == 2
    assert not any(matches(w['records'], CASES[0]['ast']) for w in groups)


def test_utf16_provenance_and_cross_boundary_span():
    records = copy.deepcopy(CASES[1]['records'])
    records[0]['content'] = '😀 new'
    w = windows(records, POLICY)[0]
    assert utf16_length('😀 new') == 6
    assert w['members'] == [{'id':'s0','start_offset':0,'end_offset':6}, {'id':'s1','start_offset':7,'end_offset':11}]
    assert w['content'].encode('utf-16-le')[3*2:11*2].decode('utf-16-le') == 'new\nyork'
    span = occurrences(w['records'], {'type':'phrase','text':'new york'})[0]
    assert [(x[1],x[2]) for x in span] == [('s0',0),('s1',0)]


def test_occurrence_anchor_is_first_source_token_not_context_start():
    records = copy.deepcopy(CASES[0]['records'])
    records[0]['tokens'] = ['noise']
    records[1]['tokens'] = ['alpha','alpha']
    spans = occurrences(records, {'type':'term','text':'alpha'})
    assert [s[0][1] for s in spans] == ['s1','s1']
    assert len({(s[0][1],s[0][2]) for s in spans}) == 2


def test_utc_day_boundary():
    records = copy.deepcopy(CASES[0]['records'])
    records[0].update(segment_start_time=1541030399,segment_end_time=1541030400)
    records[1].update(segment_start_time=1541030400,segment_end_time=1541030401)
    assert len(windows(records,POLICY)) == 2


def test_decimal_boundary_is_not_rounded_to_float_seconds():
    assert ns('1541001603.000000001')-ns('1541001601') == 2000000001
    with pytest.raises(ValueError,match='Sub-nanosecond'):
        ns('1541001603.0000000001')


def test_duplicate_leaf_does_not_multiply_occurrences():
    records = CASES[3]['records']
    ast = {'or':[{'type':'term','text':'alpha'}]*2}
    assert matches(records,ast)
    assert len(occurrences(records,{'type':'term','text':'alpha'})) == 3


def test_count_target_is_not_restricted_to_satisfying_boolean_branch():
    records=copy.deepcopy(CASES[0]['records'][:1])
    records[0]['tokens']=['alpha','gamma','alpha']
    ast={'or':[{'and':[{'type':'term','text':'alpha'},{'type':'term','text':'beta'}]}, {'type':'term','text':'gamma'}]}
    assert matches(records,ast)  # gamma branch succeeds; alpha AND beta does not
    assert len(occurrences(records,{'type':'term','text':'alpha'}))==2


def test_text_cap_and_oversize_never_truncate_source_text():
    policy={**POLICY,'max_content_utf16_units':8}
    groups=windows(CASES[0]['records'],policy)
    assert len(groups)==2
    records=copy.deepcopy(CASES[0]['records'][:1])
    records[0]['content']='a'*9
    singleton=windows(records,policy)[0]
    assert singleton['content']=='a'*9
    assert singleton['break_after']=='oversize_singleton'
