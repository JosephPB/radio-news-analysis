"""Fast, committed fixtures: no corpus scan, model download or search service."""
from dataclasses import replace
import json
from pathlib import Path

import pytest

from chunking.chunking import BooleanQuery, ChunkConfig, chunk_text
from chunking.pilot import load_query, run_pilot
from chunking.utils import chunk_provenance, file_sha256, read_contexts_csv

FIXTURES = Path(__file__).parent / 'fixtures/chunking'
CASES = json.loads((FIXTURES / 'cases.json').read_text())


@pytest.mark.parametrize('case', CASES, ids=lambda c: c['id'])
@pytest.mark.parametrize('level,expected_key', [('full_boolean', 'full'), ('flattened_boolean', 'flattened')])
def test_hand_annotated_passages(case, level, expected_key):
    scorer = (lambda texts: case['scores']) if 'scores' in case else None
    result = chunk_text(case['text'], case['query'],
        ChunkConfig(context_units=0, matching_level=level), relevance_scorer=scorer)
    assert result['parent_query_matches'] == case['parent_match']
    assert result['matching_level'] == level
    assert [c['text'] for c in result['chunks']] == case[expected_key]
    query = BooleanQuery(case['query'])
    for chunk in result['chunks']:
        assert case['text'][chunk['start']:chunk['end']] == chunk['text']
        assert chunk['full_boolean_match'] == (chunk['text'] in case['full'])
        assert chunk['flattened_boolean_match']
        assert chunk['query_matches'] == chunk['full_boolean_match']
        assert all(e['atom'] in [query.atoms[i][0] for i in query.positive] for e in chunk['evidence'])
    if not case['parent_match']:
        assert result['units'] == []
        assert result['rejected_chunks'] == []


def test_mode_validation_and_legacy_alias():
    with pytest.raises(ValueError): ChunkConfig(matching_level='flat')
    legacy = ChunkConfig(require_chunk_query=True)
    assert legacy.effective_matching_level == 'full_boolean'
    current = replace(legacy, matching_level='full_boolean', require_chunk_query=False)
    text = 'Alpha. One. Two. Three. Four. Beta.'
    assert chunk_text(text, 'alpha AND beta', legacy)['chunks'] == chunk_text(text, 'alpha AND beta', current)['chunks']


def test_flattened_phrase_does_not_admit_partial_phrase():
    query = BooleanQuery('"border wall" OR furlough*')
    assert not query.evaluate_flattened(query.occurrences('border alone'))
    assert query.evaluate_flattened(query.occurrences('furloughed'))
    assert not query.evaluate_flattened(query.occurrences('unfurloughed'))


def test_semantic_only_rejections_are_auditable():
    case = next(c for c in CASES if c['id'] == 'semantic_only_candidate_not_a_lexical_match')
    result = chunk_text(case['text'], case['query'], ChunkConfig(context_units=0),
                        relevance_scorer=lambda values: case['scores'])
    rejected, = result['rejected_chunks']
    assert rejected['text'] == 'Related subject.'
    assert not rejected['full_boolean_match'] and not rejected['flattened_boolean_match']
    assert rejected['rejection_reason'] == 'chunk_matching_level'


@pytest.mark.parametrize('event', ['midterm_elections', 'hurricane_michael'])
def test_six_real_contexts_preserve_provenance_and_mode_subset(event, tmp_path):
    fixture_manifest = json.loads((FIXTURES/'manifest.json').read_text())['sources'][event]
    folder = FIXTURES/event
    assert file_sha256(folder/'contexts.csv') == fixture_manifest['fixture_sha256']
    assert file_sha256(folder/'query.yaml') == fixture_manifest['query_sha256']
    records = list(read_contexts_csv(folder/'contexts.csv'))
    assert len(records) == fixture_manifest['records']
    assert [r['id'] for r in records] == fixture_manifest['context_ids']
    query = load_query(folder/'query.yaml')['query']
    for record in records:
        flat = chunk_text(record['text'], query)
        strict = chunk_text(record['text'], query, ChunkConfig(matching_level='full_boolean'))
        assert flat['parent_query_matches'] and strict['parent_query_matches']
        assert {(c['start'],c['end']) for c in strict['chunks']} <= {(c['start'],c['end']) for c in flat['chunks']}
        for chunk in flat['chunks']:
            provenance = chunk_provenance(record, chunk)
            assert provenance['provenance_precision'] == 'member_offsets'
            assert provenance['chunk_snippet_ids']
            assert set(provenance['chunk_snippet_ids']) <= set(record['snippet_ids'])
            assert record['text'][chunk['start']:chunk['end']] == chunk['text']
            for member in provenance['member_overlaps']:
                local = record['text'][member['python_start']:member['python_end']]
                assert local[member['snippet_local_start']:member['snippet_local_end']] == record['text'][member['overlap_start']:member['overlap_end']]
    for level in ('full_boolean','flattened_boolean'):
        out = tmp_path/level
        manifest = run_pilot(folder/'contexts.csv', folder/'query.yaml', out,
                             config=ChunkConfig(matching_level=level))
        chunks = [json.loads(line) for line in (out/'chunks.jsonl').read_text().splitlines()]
        assert manifest['matching_level'] == level
        assert manifest['counts']['input_contexts'] == fixture_manifest['records']
        assert manifest['counts']['full_boolean_chunks'] == sum(c['full_boolean_match'] for c in chunks)
        assert manifest['counts']['flattened_boolean_chunks'] == len(chunks)
        assert 'Full Boolean:' in (out/'review.html').read_text()
        assert 'Flattened Boolean:' in (out/'review.html').read_text()
        for name, checksum in manifest['outputs_sha256'].items():
            assert file_sha256(out/name) == checksum
