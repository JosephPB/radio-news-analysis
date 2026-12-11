"""Disposable-index integration using synthetic text and committed real contexts."""
import csv
import gzip
import json
import os
import uuid

import pytest
from streamlit.testing.v1 import AppTest

from chunking.radio_queries import run_query
from radiotalk.analysis import RadioTalkSearch
from radiotalk.client import Client
from radiotalk.common import ROOT, load_json, parse_time, write_json
from radiotalk.ingest import ingest
from radiotalk.query_definitions import definition
from radiotalk.validation import verify

pytestmark = [pytest.mark.integration, pytest.mark.opensearch]


@pytest.fixture(scope='module')
def indexed(tmp_path_factory):
    value = os.environ.get('RADIOTALK_OPENSEARCH_TEST_CONFIG')
    if not value:
        pytest.skip('Set RADIOTALK_OPENSEARCH_TEST_CONFIG for disposable engine tests')
    folder = tmp_path_factory.mktemp('portable_engine')
    config = load_json(value)
    tag = 'rt_portable_' + uuid.uuid4().hex[:12]
    for scope in ('snippets', 'context'):
        config['indexes'][f'{scope}_alias'] = tag + '_' + scope
    config['request']['page_size'] = 2
    config['request']['termvector_batch_size'] = 2
    rows = [
        {'content': text, 'callsign': 'FIXTURE', 'city': 'Town', 'state': 'VA',
         'show_name': 'Test Show', 'speaker_id': 'S1',
         'audio_chunk_id': f'2018-10-31/FIXTURE/16_00_00/{i}',
         'segment_start_time': 1541001600 + 2*i, 'segment_end_time': 1541001602 + 2*i}
        for i, text in enumerate(['Donald Trump president border immigration.', 'Trump says vote.'])
    ]
    # Reconstitute snippet text from the real fixture's documented UTF-16 spans.
    for event in ('midterm_elections', 'hurricane_michael'):
        with (ROOT / 'tests/fixtures/chunking' / event / 'contexts.csv').open() as stream:
            for context in csv.DictReader(stream):
                content = context['content'].encode('utf-16-le')
                for member in json.loads(context['members_json']):
                    rows.append({'content': content[2*member['start_offset']:2*member['end_offset']].decode('utf-16-le'),
                        'callsign': context['callsign'], 'state': context['state'], 'city': context['city'],
                        'show_name': context['show_name'], 'speaker_id': member['speaker_id'],
                        'audio_chunk_id': context['parent_audio_id'] + '/' + str(member['source_line']),
                        'segment_start_time': parse_time(member['segment_start_time']) / 1e9,
                        'segment_end_time': parse_time(member['segment_end_time']) / 1e9})
    source = folder / 'portable.jsonl.gz'
    source.write_bytes(gzip.compress(''.join(json.dumps(row) + '\n' for row in rows).encode(), mtime=0))
    config_path = folder / 'profile.json'; write_json(config_path, config)
    client = Client(config)
    report = None
    try:
        report = ingest(client, [source], tag, work_dir=folder/'builds', bulk_actions=3)
        yield RadioTalkSearch(client), config_path
    finally:
        # Delete only indexes recorded by this fixture. A failed build is also
        # removed when CI destroys the disposable node.
        for name in (report or {}).get('physical_indexes', []):
            assert name.startswith(tag + '_')
            client.request('DELETE', '/' + name)


def test_real_context_retrieval_to_both_chunk_exports(indexed, tmp_path):
    api, _ = indexed
    for event in ('midterm_elections', 'hurricane_michael'):
        raw = (ROOT / 'tests/fixtures/chunking' / event / 'query.yaml').read_bytes()
        folder = run_query(api.backend, raw, definition(raw), tmp_path)
        receipt = load_json(folder / 'retrieval_manifest.json')
        manifest = load_json(folder / 'chunks/manifest.json')
        assert receipt['status'] == 'complete' and receipt['row_count'] > 0
        assert manifest['counts']['input_contexts'] == receipt['row_count']
        flattened = list(csv.DictReader((folder / 'chunks/chunks_flattened_boolean.csv').open()))
        strict = list(csv.DictReader((folder / 'chunks/chunks_full_boolean.csv').open()))
        assert flattened and strict
        assert len(strict) <= len(flattened)


def test_development_verification_recipe_on_portable_fixture(indexed, tmp_path):
    api, _ = indexed
    report = verify(api, tmp_path / 'queries')
    assert len(report['checks']) == 6
    assert len(list((tmp_path / 'queries').glob('query_*.json'))) == 6
    assert all(check['inspected_records'] for check in report['checks'])


def test_ui_against_disposable_index(indexed, monkeypatch):
    _, config_path = indexed
    monkeypatch.setenv('RADIOTALK_UI_CONFIG', str(config_path))
    app = AppTest.from_file(str(ROOT / 'radiotalk_processing/streamlit_app.py'), default_timeout=60).run()
    assert not app.exception
    app.text_area(key='query').input('Trump AND border')
    app.text_area(key='terms').input('Trump\nborder')
    app.text_area(key='phrases').input('')
    next(button for button in app.button if button.label == 'Execute search').click().run()
    assert not app.exception and not app.error
    result = app.session_state.result
    assert result['matching_snippet_count'] >= 1 and result['matching_context_count'] >= 1
    assert result['occurrence_counts']['matching_snippets']['term_1'] >= 1
    app.text_area(key='query').input('content:Trump')
    next(button for button in app.button if button.label == 'Execute search').click().run()
    assert app.error and not app.metric


def test_october_verification_algorithm_on_tiny_archive(indexed, monkeypatch):
    from radiotalk import october_verification
    from radiotalk.common import file_hash
    _, config_path = indexed
    source = config_path.parent/'portable.jsonl.gz'
    with gzip.open(source, 'rt') as stream:
        count = sum(1 for _ in stream)
    # Exercise the historical algorithm at fixture scale, never fake its results.
    monkeypatch.setattr(october_verification, 'SOURCE_SHA', file_hash(source))
    monkeypatch.setattr(october_verification, 'RECORDS', count)
    october_verification.verify(config_path, source, config_path.parent)
    report = load_json(config_path.parent/'verification.json')
    assert report['source_records_recounted'] == count
    assert report['source_records_compared'] == 1
    assert report['checks']['context']['aggregations']['members']['value'] == count
