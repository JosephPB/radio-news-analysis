"""Bounded handoff tests; mocked retrieval, real six-context source fixtures."""
from contextlib import contextmanager
from copy import deepcopy
import csv
import json
from pathlib import Path

import pytest

from chunking.chunking import chunk_text
from chunking.pilot import run_pilot
from chunking.utils import (digest, export_selected_contexts, file_sha256,
                            read_contexts_csv, verify_retrieval_export)
from chuncking.scripts.run_chunking_queries import run_query
from radiotalk_processing.scripts.run_context_queries import definition

FIXTURES = Path(__file__).parent/'fixtures/chunking'
RAW = b'title: example\nstart_date: "2018-10-31"\nend_date: "2018-11-01"\nquery: "alpha AND beta"\n'


def tiny_source(text='Alpha only.'):
    return {'id': 'context1', 'content': text, 'source_object_sha256': 'source-hash',
        'snippet_ids': ['s1'], 'callsign': 'TEST', 'city': 'City', 'state': 'ST',
        'show_name': 'Show', 'parent_audio_id': 'parent',
        'segment_start_time': '2018-10-31T16:00:00Z', 'segment_end_time': '2018-10-31T16:00:04Z',
        'members': [{'snippet_id':'s1', 'source_line':7, 'start_offset':0,
            'end_offset':len(text.encode('utf-16-le'))//2,
            'segment_start_time':'2018-10-31T16:00:00Z', 'segment_end_time':'2018-10-31T16:00:04Z'}]}


class Backend:
    """Models already-selected hits, not OpenSearch's Boolean evaluator."""
    def __init__(self, sources, *, fail=False, changed=False, monthly=False):
        self.sources = sources
        self.fail, self.changed, self.monthly = fail, changed, monthly
        self.indexes = {'context': 'context-a,context-b' if monthly else 'context-a'}
        self.index_uuids = {'context-a':'uuid', 'context-b':'uuid'} if monthly else {'context':'uuid'}
        if monthly: self.corpus_ids = ['month-a','month-b']
        self.build_hash = 'build'; self.corpus_id = 'corpus'
        self.version = {'number':'test-engine', 'lucene_version':'test-lucene'}
        self.policy = {'analyzer':'test-analyzer'}
        self.meta = {'context': {'context_policy_sha256':'policy-hash'}}
        self.execution_code_hash = 'test-code'
        self.client = self
        self.settings_calls = 0
        self.query_calls = []
        self.page_calls = 0

    def request(self, method, path):
        assert method == 'GET' and path.endswith('/_settings')
        self.settings_calls += 1
        index = path.split('/')[1]
        changed = self.changed and self.settings_calls > (2 if self.monthly else 1)
        return {index: {'settings': {'index': {'uuid': 'changed' if changed else 'uuid', 'blocks': {'write':'true'}}}}}

    def query_body(self, query, scope, **kwargs):
        self.query_calls.append((query, scope, kwargs))
        return {'query_string': {'query':query}, 'test_date_filters':kwargs}

    @contextmanager
    def pages(self, scope, dsl):
        assert scope == 'context'
        self.page_calls += 1
        def iterate():
            for i, source in enumerate(self.sources):
                index = self.indexes['context'].split(',')[i % (2 if self.monthly else 1)]
                yield [{'_index':index, '_id':source['id'], '_source':source}]
            if self.fail: raise RuntimeError('Simulated incomplete PIT enumeration')
        yield iterate()


def rows(path):
    with path.open(newline='') as stream: return list(csv.DictReader(stream))


def test_upstream_gate_is_authoritative_and_single_pass(tmp_path):
    # Deliberately simulate a locally nonmatching hit selected by the upstream
    # engine. This tests the handoff contract, not engine tokenizer correctness.
    backend = Backend([tiny_source()])
    result = run_query(backend, RAW, definition(RAW), tmp_path)
    assert backend.page_calls == 1
    assert backend.query_calls == [('alpha AND beta', 'context', {
        'start':'2018-10-31T00:00:00Z', 'end':'2018-11-01T00:00:00Z'})]
    flat = rows(result/'chunks/chunks_flattened_boolean.csv')
    assert len(flat) == 1 and flat[0]['text'] == 'Alpha only.'
    assert rows(result/'chunks/chunks_full_boolean.csv') == []
    receipt = json.loads((result/'retrieval_manifest.json').read_text())
    assert flat[0]['retrieval_id'] == receipt['retrieval_id']
    assert flat[0]['source_object_sha256'] == 'source-hash'
    assert json.loads(flat[0]['chunk_snippet_ids_json']) == ['s1']
    audit = json.loads((result/'chunks/contexts.jsonl').read_text())
    assert audit['extraction']['parent_selected']
    assert not audit['extraction']['parent_query_matches']
    assert audit['record']['input_file'] == '../contexts.csv'
    manifest = json.loads((result/'chunks/manifest.json').read_text())
    assert manifest['counts']['local_parent_disagreements'] == 1
    assert manifest['counts']['parent_query_mismatch'] == 0
    assert manifest['retrieval'] == receipt
    assert (result/'chunks'/manifest['input_file']).resolve() == (result/'contexts.csv').resolve()
    root_manifest = json.loads((result/'manifest.json').read_text())
    for name, checksum in root_manifest['outputs_sha256'].items():
        assert file_sha256(result/name) == checksum
    with pytest.raises(FileExistsError): run_query(backend, RAW, definition(RAW), tmp_path)


def test_unverified_inputs_still_use_local_gate():
    assert not chunk_text('Alpha only.', 'alpha AND beta')['chunks']
    result = chunk_text('Alpha only.', 'alpha AND beta', parent_selected=True)
    assert result['chunks'][0]['text'] == 'Alpha only.'
    # Even complete lack of local positive terms does not erase the selected parent.
    result = chunk_text('Other speech.', 'alpha AND beta', parent_selected=True)
    assert result['parent_selected'] and result['status'] == 'no_relevant_units'


@pytest.mark.parametrize('event', ['midterm_elections','hurricane_michael'])
def test_real_fixture_end_to_end_and_identical_ids(event, tmp_path):
    folder = FIXTURES/event
    sources = []
    for record in read_contexts_csv(folder/'contexts.csv'):
        source = deepcopy(record['source'])
        source['snippet_ids'] = record['snippet_ids']
        source['members'] = json.loads(source.pop('members_json'))
        sources.append(source)
    backend = Backend(sources, monthly=True)
    raw = (folder/'query.yaml').read_bytes()
    result = run_query(backend, raw, definition(raw), tmp_path)
    flat = {r['chunk_id']:r for r in rows(result/'chunks/chunks_flattened_boolean.csv')}
    strict = {r['chunk_id']:r for r in rows(result/'chunks/chunks_full_boolean.csv')}
    assert flat and strict and strict.keys() <= flat.keys()
    assert all(row == flat[key] for key,row in strict.items())
    assert backend.page_calls == 1
    assert all(json.loads(r['member_overlaps_json']) for r in flat.values())
    assert len(rows(result/'contexts.csv')) == len(sources)


@pytest.mark.parametrize('failure', ['pagination','snapshot','bad_member'])
def test_failed_retrieval_publishes_no_event(tmp_path, failure):
    source = tiny_source()
    if failure == 'bad_member': source['members'][0]['end_offset'] = 99999
    backend = Backend([source], fail=failure=='pagination', changed=failure=='snapshot')
    with pytest.raises((ValueError,RuntimeError)):
        run_query(backend, RAW, definition(RAW), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_chunk_failure_also_publishes_no_event(tmp_path, monkeypatch):
    import chuncking.scripts.run_chunking_queries as runner
    def fail(*args, **kwargs): raise RuntimeError('chunk failure')
    monkeypatch.setattr(runner, 'run_pilot', fail)
    with pytest.raises(RuntimeError): runner.run_query(Backend([tiny_source()]), RAW, definition(RAW), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_empty_retrieval_has_two_csv_headers(tmp_path):
    result = run_query(Backend([]), RAW, definition(RAW), tmp_path)
    for name in ['chunks_flattened_boolean.csv','chunks_full_boolean.csv']:
        assert rows(result/'chunks'/name) == []
        assert 'retrieval_id' in (result/'chunks'/name).read_text()
    assert json.loads((result/'retrieval_manifest.json').read_text())['row_count'] == 0


@pytest.mark.parametrize('tamper', ['csv','query','status','receipt','count'])
def test_retrieval_integrity_before_trusting_selection(tmp_path, tamper):
    folder = tmp_path/'retrieval'
    receipt = export_selected_contexts(Backend([tiny_source()]), RAW, definition(RAW), folder)
    cp, qp, mp = folder/'contexts.csv', folder/'query.yaml', folder/'retrieval_manifest.json'
    if tamper == 'csv': cp.write_text(cp.read_text()+'\n')
    if tamper == 'query': qp.write_bytes(RAW.replace(b'alpha AND beta', b'alpha OR beta'))
    if tamper in ('status','receipt','count'):
        if tamper == 'status': receipt['status'] = 'incomplete'
        elif tamper == 'count': receipt['row_count'] = 2
        else: receipt['snapshot']['build_hash'] = 'changed'
        if tamper == 'count': receipt['retrieval_id'] = digest({k:v for k,v in receipt.items() if k!='retrieval_id'})
        mp.write_text(json.dumps(receipt))
    with pytest.raises(ValueError):
        run_pilot(cp, qp, tmp_path/'chunks', retrieval_manifest=mp, both_levels=True)
    assert not (tmp_path/'chunks').exists()


def test_wrong_definition_before_any_retrieval(tmp_path):
    backend = Backend([])
    spec = {**definition(RAW), 'query':'different'}
    with pytest.raises(ValueError): run_query(backend, RAW, spec, tmp_path)
    assert backend.page_calls == 0


def test_both_outputs_share_one_semantic_scoring_pass(tmp_path, monkeypatch):
    import chunking.semantic as semantic
    calls = []
    def factory(**kwargs):
        def score(texts):
            calls.append(list(texts))
            return [0.0] * len(texts)
        return score
    monkeypatch.setattr(semantic, 'minilm_scorer', factory)
    result = run_query(Backend([tiny_source('Alpha beta.')]), RAW, definition(RAW), tmp_path,
                       semantic={'topic_words':['topic'], 'revision':'fixture-only'})
    assert len(calls) == 1
    assert len(rows(result/'chunks/chunks_flattened_boolean.csv')) == 1
    assert len(rows(result/'chunks/chunks_full_boolean.csv')) == 1


def test_duplicate_yaml_titles_fail_before_connecting(tmp_path, monkeypatch):
    import chuncking.scripts.run_chunking_queries as runner
    import sys
    first, second = tmp_path/'first.yaml', tmp_path/'second.yaml'
    first.write_bytes(RAW); second.write_bytes(RAW)
    def should_not_connect(*args, **kwargs):
        raise AssertionError('No connection should be opened')
    monkeypatch.setattr(runner.Client, 'from_path', should_not_connect)
    monkeypatch.setattr(sys, 'argv', ['runner', str(first), str(second), '--output-dir', str(tmp_path/'out')])
    with pytest.raises(ValueError, match='unique'):
        runner.main()
