import csv
import json
from pathlib import Path

import pytest

from chunking.chunking import BooleanQuery, ChunkConfig, chunk_text
from chunking.pilot import run_pilot
from chunking.utils import chunk_provenance, normalize_context, read_contexts_csv, utf16_to_python


@pytest.mark.parametrize('query,text,expected', [
    ('(alpha AND (beta OR gamma)) AND NOT sports', 'Alpha gamma.', True),
    ('(alpha AND (beta OR gamma)) AND NOT sports', 'Alpha gamma sports', False),
    ('(alpha AND beta) OR (gamma AND delta)', 'alpha delta', False),
    ('(alpha AND beta) OR (gamma AND delta)', 'gamma delta', True),
    ('alpha NOT (beta OR gamma)', 'alpha only', True),
    ('alpha NOT (beta OR gamma)', 'alpha gamma', False),
    ('"border wall" AND furlough*', 'BORDER, wall furloughed workers', True),
    ('"border wall"', 'border with a wall', False),
    ('war', 'reward', False),
    ('hous?', 'house', True),
    ('alpha AND NOT (beta AND gamma)', 'alpha beta', True),
])
def test_boolean(query, text, expected):
    assert BooleanQuery(query).matches(text) is expected


@pytest.mark.parametrize('query', ['', 'alpha beta', 'alpha AND', 'alpha OR beta AND gamma',
    '(alpha', 'alpha)', 'NOT alpha', 'alpha OR NOT beta', 'title:alpha', '"foo*"',
    '"unclosed', 'alpha~2', 'alpha and beta'])
def test_invalid_query(query):
    with pytest.raises(ValueError):
        BooleanQuery(query)


def test_all_existing_event_queries():
    from chunking.pilot import load_query
    files = list(Path('examples/context_queries/october_march').glob('*.yaml'))
    assert len(files) == 17
    for path in files:
        BooleanQuery(load_query(path)['query'])


def test_gap_removal_and_cross_unit_and():
    text = 'Alpha begins. Neutral one. Neutral two. Neutral three. Neutral four. Beta ends.'
    result = chunk_text(text, 'alpha AND beta', ChunkConfig(context_units=0))
    assert result['parent_query_matches']
    assert [c['text'] for c in result['chunks']] == ['Alpha begins.', 'Beta ends.']
    assert all(not c['query_matches'] for c in result['chunks'])
    assert all(text[c['start']:c['end']] == c['text'] for c in result['chunks'])
    together = chunk_text('Alpha begins. Beta ends.', 'alpha AND beta')
    assert together['chunks'][0]['query_matches']


def test_long_context_does_not_overlap_or_force_length():
    text = 'Alpha. A. B. C. D. Alpha.'
    result = chunk_text(text, 'alpha', ChunkConfig(context_units=20))
    left, right = result['chunks']
    assert left['end'] <= right['start']
    long = 'alpha ' + 'context ' * 500
    assert chunk_text(long, 'alpha')['chunks'][0]['text'] == long.strip()


def test_semantic_cannot_override_boolean_parent():
    def fail(_):
        raise AssertionError('must not score a rejected parent')
    assert chunk_text('alpha sports', 'alpha AND NOT sports', relevance_scorer=fail)['status'] == 'parent_query_mismatch'
    result = chunk_text('Alpha. Related issue.', 'alpha', ChunkConfig(context_units=0),
                        relevance_scorer=lambda values: [0.1, 0.9])
    assert result['chunks'][0]['text'] == 'Alpha. Related issue.'
    assert result['units'][1]['similarity'] == 0.9


def test_junk_is_a_barrier_and_no_silent_dedup():
    text = 'Alpha. Station jingle. Alpha. Alpha.'
    result = chunk_text(text, 'alpha', ChunkConfig(junk_phrases=('station jingle',)))
    assert [c['text'] for c in result['chunks']] == ['Alpha.', 'Alpha. Alpha.']
    assert chunk_text('Alpha jingle.', 'alpha', ChunkConfig(junk_phrases=('jingle',)))['status'] == 'no_relevant_units'


def test_phrase_crossing_newline_and_empty_text():
    result = chunk_text('New\nYork election', '"new york"')
    assert result['chunks'][0]['query_matches']
    assert result['chunks'][0]['evidence'][0]['end'] == 8
    assert not chunk_text('', 'alpha')['chunks']


def test_generic_custom_units():
    text = 'alpha then beta'
    result = chunk_text(text, 'alpha AND beta', units=[(0, 5), (6, 10), (11, 15)])
    assert result['chunks'][0]['text'] == text
    with pytest.raises(ValueError):
        chunk_text(text, 'alpha', units=[(0, 5)])


def record():
    return {'id': 'context', 'content': '😀 Alpha\nBeta', 'source_object_sha256': 'source-hash',
        'snippet_ids': ['s1', 's2'], 'source_lines': [7, 8], 'snippet_count': 2,
        'members': [
            {'snippet_id': 's1', 'source_line': 7, 'start_offset': 0, 'end_offset': 8,
             'segment_start_time': '2018-10-31T16:00:00Z', 'segment_end_time': '2018-10-31T16:00:02Z'},
            {'snippet_id': 's2', 'source_line': 8, 'start_offset': 9, 'end_offset': 13,
             'segment_start_time': '2018-10-31T16:00:02Z', 'segment_end_time': '2018-10-31T16:00:04Z'}]}


def test_exact_utf16_provenance():
    raw = record()
    r = normalize_context(raw, origin='input.csv')
    chunk = chunk_text(r['text'], 'beta', ChunkConfig(context_units=0))['chunks'][0]
    p = chunk_provenance(r, chunk)
    assert p['chunk_snippet_ids'] == ['s2']
    assert p['member_overlaps'][0]['snippet_local_start'] == 0
    assert p['member_overlaps'][0]['snippet_local_end_utf16'] == 4
    assert p['chunk_time_start'] == '2018-10-31T16:00:02Z'
    assert utf16_to_python(raw['content'], 2) == 1
    with pytest.raises(ValueError): utf16_to_python(raw['content'], 1)
    raw['members'][1]['start_offset'] = 7
    with pytest.raises(ValueError): normalize_context(raw, origin='input.csv')


def test_legacy_provenance_is_not_invented():
    raw = record(); del raw['members']
    r = normalize_context(raw, origin='input.csv')
    p = chunk_provenance(r, chunk_text(r['text'], 'beta')['chunks'][0])
    assert p['provenance_precision'] == 'context_only'
    assert p['chunk_snippet_ids'] is None
    assert p['context_snippet_ids'] == ['s1', 's2']


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)


def test_pilot_audit_reproducibility_and_html_escape(tmp_path):
    raw = record()
    raw['snippet_ids'] = 's1 s2'; raw['source_lines'] = '7 8'
    raw['members_json'] = json.dumps(raw.pop('members'))
    source = tmp_path / 'contexts.csv'; write_csv(source, [raw])
    query = tmp_path / 'query.yaml'; query.write_text('title: "<script>alert(1)</script>"\nquery: "alpha AND beta"\n')
    a = run_pilot(source, query, tmp_path / 'a')
    b = run_pilot(source, query, tmp_path / 'b')
    assert a['run_id'] == b['run_id']
    assert (tmp_path/'a/chunks.jsonl').read_bytes() == (tmp_path/'b/chunks.jsonl').read_bytes()
    assert a['counts']['chunks'] == 1
    assert '<script>' not in (tmp_path/'a/review.html').read_text()
    assert '&lt;script&gt;' in (tmp_path/'a/review.html').read_text()
    assert len(list(read_contexts_csv(source))) == 1
    with pytest.raises(FileExistsError): run_pilot(source, query, tmp_path / 'a')


def test_failed_pilot_does_not_publish(tmp_path):
    source = tmp_path/'bad.csv'; source.write_text('id,content\nx,alpha\n')
    query = tmp_path/'query.yaml'; query.write_text('query: alpha\n')
    with pytest.raises(ValueError): run_pilot(source, query, tmp_path/'out')
    assert not (tmp_path/'out').exists()


def test_flattening_includes_atoms_from_unsatisfied_branches():
    text = 'Alpha. Noise one. Noise two. Noise three. Noise four. Gamma.'
    result = chunk_text(text, '(alpha AND beta) OR gamma', ChunkConfig(context_units=0))
    assert [c['text'] for c in result['chunks']] == ['Alpha.', 'Gamma.']
    assert result['units'][0]['positive_atoms'] == ['alpha']
    strict = chunk_text(text, '(alpha AND beta) OR gamma',
                        ChunkConfig(context_units=0, matching_level='full_boolean'))
    assert [c['text'] for c in strict['chunks']] == ['Gamma.']


def test_optional_full_query_requirement():
    text = 'Alpha. One. Two. Three. Four. Beta.'
    result = chunk_text(text, 'alpha AND beta', ChunkConfig(context_units=0, require_chunk_query=True))
    assert result['parent_query_matches'] and result['chunks'] == []


def test_nested_negation_evidence():
    query = BooleanQuery('alpha AND NOT NOT beta')
    assert query.matches('alpha beta')
    assert query.supporting_atoms(query.occurrences('alpha beta')) == {0, 1}


def test_negative_only_branch_hidden_in_negation():
    with pytest.raises(ValueError):
        BooleanQuery('NOT (alpha AND NOT beta)')
    assert BooleanQuery('gamma AND NOT (alpha AND NOT beta)').matches('gamma beta')


def test_analysis_json_and_ui_csv_subset(tmp_path):
    from chunking.utils import read_analysis_json
    source = record()
    analysis = {'status': 'complete', 'documents': {'context': {'matching_document_count': 99,
        'excerpts': [{'_index': 'physical', '_source': source}]}}, 'provenance': {'request_sha256': 'request'}}
    path = tmp_path/'analysis.json'; path.write_text(json.dumps(analysis))
    r, = read_analysis_json(path)
    assert r['export_kind'] == 'analysis_json_excerpt_subset'
    assert r['source']['matching_document_count'] == 99
    del source['members']; del source['source_lines']; del source['snippet_count']
    source['snippet_ids_json'] = json.dumps(source.pop('snippet_ids')); source['scope'] = 'context'
    path = tmp_path/'ui.csv'; write_csv(path, [source])
    r, = read_contexts_csv(path)
    assert r['export_kind'] == 'ui_excerpt_csv_subset'
    assert r['provenance_precision'] == 'context_only'


def test_enriched_batch_export_to_chunker(tmp_path):
    from contextlib import contextmanager
    from radiotalk.query_definitions import definition
    from radiotalk.context_export import export
    raw = b'title: example\nstart_date: "2018-10-31"\nend_date: "2018-11-01"\nquery: "alpha AND beta"\n'
    source = record()
    source.update(callsign='TEST', context_policy_id='parent-contiguous-v1')

    class Backend:
        def query_body(self, *args, **kwargs): return {}
        @contextmanager
        def pages(self, *args, source_fields, **kwargs):
            assert 'members.start_offset' in source_fields
            assert 'context_policy_id' in source_fields
            yield [[{'_index': 'physical', '_source': source}]]

    folder = export(Backend(), raw, definition(raw), tmp_path)
    r, = read_contexts_csv(folder/'contexts.csv')
    assert r['provenance_precision'] == 'member_offsets'
    assert r['source']['context_metadata']['context_policy_id'] == 'parent-contiguous-v1'
    manifest = run_pilot(folder/'contexts.csv', folder/'query.yaml', tmp_path/'chunks')
    assert manifest['counts']['locally_matching_chunks'] == 1
