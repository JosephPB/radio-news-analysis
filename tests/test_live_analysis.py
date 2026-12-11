"""Live end-to-end Phase 3B truth tables through the complete Phase 4 API."""
import copy
import json
import os
import uuid
import pytest

from radiotalk.analysis import RadioTalkSearch
from radiotalk.client import Client
from radiotalk.common import ROOT, load_json
from radiotalk.events import bind_event
from radiotalk.ingest import ingest

CASES = load_json(ROOT/'tests/fixtures/phase3b/events_and_counts.json')
pytestmark = [pytest.mark.integration, pytest.mark.opensearch]


@pytest.fixture(scope='module')
def api(tmp_path_factory):
    path = os.environ.get('RADIOTALK_OPENSEARCH_TEST_CONFIG')
    if not path:
        pytest.skip('Set RADIOTALK_OPENSEARCH_TEST_CONFIG for live analysis tests')
    config = load_json(path)
    tag = 'rt_analysis_' + uuid.uuid4().hex[:12]
    config['indexes']['snippets_alias'] = tag + '_snippets'
    config['indexes']['context_alias'] = tag + '_context'
    config['request']['page_size'] = 2
    config['request']['termvector_batch_size'] = 2
    client = Client(config)
    folder = tmp_path_factory.mktemp('analysis_contract')
    paths = []
    for i, case in enumerate(CASES):
        rows = copy.deepcopy(case['records'])
        for row in rows:
            row['callsign'] = f'P4_{i}_TEST'
            parts = row['audio_chunk_id'].split('/')
            parts[1] = row['callsign']; row['audio_chunk_id'] = '/'.join(parts)
        path = folder/f'case_{i}.jsonl'
        path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        paths.append(path)
    # A phrase crossing the hour, with a non-BMP token before it, proves token
    # ownership uses UTF-16 offsets and source snippet time, not context time.
    rows = copy.deepcopy(CASES[8]['records'])
    for i,row in enumerate(rows):
        row.update(callsign='CLOCK', audio_chunk_id=f'2018-10-31/CLOCK/16_59_58/{i}',
                   segment_start_time=1541005198+i*2, segment_end_time=1541005200+i*2)
    rows[0]['content'] = '😀 new'
    path = folder/'clock.jsonl'; path.write_text(''.join(json.dumps(row)+'\n' for row in rows)); paths.append(path)
    row = copy.deepcopy(CASES[0]['records'][0])
    row.update(callsign='HTML', audio_chunk_id='2018-10-31/HTML/16_00_00/0', content='<script>alert</script> alpha alpha')
    path = folder/'html.jsonl'; path.write_text(json.dumps(row)+'\n'); paths.append(path)
    report = None
    try:
        report = ingest(client, paths, tag, work_dir=folder/'builds', bulk_actions=5)
        assert report['quarantined'] == 0
        yield RadioTalkSearch(client)
    finally:
        if report:
            for index in report['physical_indexes']:
                assert index.startswith(tag+'_')
                client.request('DELETE','/'+index)


def reconcile(result):
    for scope, values in result['occurrence_counts'].items():
        for target, count in values.items():
            metric = result['occurrence_aggregations'][scope][target]
            assert metric['count'] == count
            assert sum(b['count'] for b in metric['timeline']) == count
            for buckets in metric['breakdowns'].values():
                assert sum(b['count'] for b in buckets) == count
    member = result['constituent_aggregations']
    assert member['count'] == result['snippets_in_matching_contexts_count']
    assert sum(b['count'] for b in member['timeline']) == member['count']
    for buckets in member['breakdowns'].values():
        assert sum(b['count'] for b in buckets) == member['count']


@pytest.mark.parametrize('index', range(len(CASES)), ids=[c['name'] for c in CASES])
def test_live_saved_event_count_specifications(api,index):
    case = CASES[index]; event = case['event']
    filters = {**event.get('filters',{}), 'callsigns':[f'P4_{index}_TEST']}
    result = api.search(event['query'], measurements=event['measurements'], start=event['search_start'],
                        end=event['search_end'], filters=filters, excerpt_limit=10)
    for key in ('matching_snippet_count','matching_context_count','snippets_in_matching_contexts_count'):
        assert result[key] == case['expected'][key]
    for scope, expected in case['expected']['occurrences'].items():
        assert result['occurrence_counts'][scope]['target'] == expected
    snippets = result['documents']['snippets']['excerpts']
    assert sorted(hit['_source']['original_record']['id'] for hit in snippets) == sorted(case['expected_snippet_ids'])
    contexts = result['documents']['context']['excerpts']
    actual = [[row['original_record']['id'] for row in hit['source_snippets']] for hit in contexts]
    assert sorted(actual) == sorted(case['expected_context_members'])
    for hit in snippets+contexts:
        assert hit['_source']['content']
        assert hit.get('highlight',{}).get('content')
        neighbors = hit['neighboring_context']
        assert neighbors['affects_counts'] is False
        assert {r['parent_audio_id'] for r in neighbors['snippets']} == {hit['_source']['parent_audio_id']}
    reconcile(result)


@pytest.mark.parametrize('interval',['hour','day','week'])
def test_live_temporal_attribution_and_calendar_intervals(api,interval):
    definitions = [{'id':'york','type':'term','text':'york'},{'id':'phrase','type':'phrase','text':'new york'}]
    result = api.search('new OR york', measurements=definitions, filters={'callsigns':['CLOCK']},
                        interval=interval, excerpt_limit=1)
    assert result['occurrence_counts']['matching_contexts'] == {'york':1,'phrase':1}
    assert result['occurrence_counts']['snippets_in_matching_contexts'] == {'york':1,'phrase':0}
    if interval == 'hour':
        series = result['occurrence_aggregations']['matching_contexts']
        assert series['york']['timeline'] == [{'start':'2018-10-31T17:00:00Z','count':1}]
        assert series['phrase']['timeline'] == [{'start':'2018-10-31T16:00:00Z','count':1}]
    reconcile(result)


def test_not_shorthand_is_native_equivalent(api):
    args = {'measurements':[{'id':'alpha','type':'term','text':'alpha'}], 'filters':{'callsigns':['P4_9_TEST']},'excerpt_limit':0}
    short = api.search('alpha NOT sports',**args)
    full = api.search('alpha AND NOT sports',**args)
    assert short['matching_snippet_count'] == full['matching_snippet_count'] == 1
    assert short['matching_context_count'] == full['matching_context_count'] == 0
    assert short['occurrence_counts'] == full['occurrence_counts']
    assert short['provenance']['query_dsl']['context']['bool']['must'][0]['query_string']['query'] == 'alpha NOT sports'


def test_highlights_escape_html_and_do_not_determine_counts(api):
    result = api.search('alpha',measurements=[{'id':'a','type':'term','text':'alpha'}],filters={'callsigns':['HTML']},excerpt_limit=1)
    highlight = ''.join(result['documents']['snippets']['excerpts'][0]['highlight']['content'])
    assert '&lt;script&gt;' in highlight and '<script>' not in highlight
    assert result['matching_snippet_count'] == 1
    assert result['occurrence_counts']['matching_snippets']['a'] == 2


def test_saved_event_execution_and_tampered_receipt(api):
    event = copy.deepcopy(CASES[0]['event']); event['filters']['callsigns'] = ['P4_0_TEST']
    settings = load_json(ROOT/'examples/events/execution_settings.json')
    settings['corpus'] = {'id':api.backend.corpus_id,'manifest_sha256':api.backend.meta['snippets']['input_manifest_sha256']}
    receipt = bind_event(event, settings)
    result = api.search_event(receipt, excerpt_limit=0)
    assert result['matching_snippet_count'] == 1
    assert result['provenance']['saved_event_binding'] == receipt
    receipt['execution_definition']['query'] = 'beta'
    with pytest.raises(ValueError,match='altered'):
        api.search_event(receipt)
    settings['corpus']['manifest_sha256'] = 'b'*64
    with pytest.raises(ValueError,match='corpus'):
        api.search_event(event,settings=settings)


def test_missing_vectors_fail_instead_of_reporting_partial_totals(api,monkeypatch):
    request = api.backend.client.request
    deleted = []
    def broken(method,path,*args,**kwargs):
        if '_mtermvectors' in path:
            return {'docs':[]}
        if method == 'DELETE' and 'point_in_time' in path:
            deleted.append(path)
        return request(method,path,*args,**kwargs)
    monkeypatch.setattr(api.backend.client,'request',broken)
    with pytest.raises(RuntimeError,match='response count mismatch'):
        api.search('alpha',measurements=[{'id':'a','type':'term','text':'alpha'}],filters={'callsigns':['P4_0_TEST']},excerpt_limit=0)
    assert deleted


def test_zero_results_and_display_limit_do_not_alter_counts(api):
    target = [{'id':'a','type':'term','text':'alpha'}]
    absent = api.search('nonexistentfixtureword',measurements=target,excerpt_limit=0)
    assert absent['matching_snippet_count'] == absent['matching_context_count'] == 0
    assert absent['snippets_in_matching_contexts_count'] == 0
    reconcile(absent)
    args = {'measurements':target,'filters':{'callsigns':['P4_1_TEST']}}
    hidden = api.search('alpha',**args,excerpt_limit=0)
    visible = api.search('alpha',**args,excerpt_limit=1)
    assert hidden['occurrence_counts'] == visible['occurrence_counts']
    assert hidden['occurrence_counts']['matching_snippets']['a'] == 3
    assert hidden['documents']['snippets']['excerpts'] == []
    # A caller may annotate returned provenance without modifying the client's pins.
    hidden['provenance']['index_uuids']['snippets'] = 'changed-by-caller'
    api._verify_snapshot()


def test_neighbor_across_filter_edge_is_explicitly_display_only(api):
    result = api.search('alpha',measurements=[{'id':'a','type':'term','text':'alpha'}],
                        filters={'callsigns':['P4_15_TEST']},end='2018-10-31T16:00:02Z',excerpt_limit=1)
    assert result['matching_snippet_count'] == 1 and result['matching_context_count'] == 0
    assert result['excluded_partial_contexts_count'] == 1
    rows = result['documents']['snippets']['excerpts'][0]['neighboring_context']['snippets']
    beta = next(row for row in rows if row['content']=='beta')
    assert beta['expanded_only'] and beta['outside_requested_selection']


def test_vectors_without_positions_cannot_silently_return_zero(api,monkeypatch):
    request = api.backend.client.request
    def missing(method,path,*args,**kwargs):
        response = request(method,path,*args,**kwargs)
        if '_mtermvectors' in path:
            for doc in response['docs']:
                doc.pop('term_vectors',None)
        return response
    monkeypatch.setattr(api.backend.client,'request',missing)
    with pytest.raises(RuntimeError,match='Missing token evidence'):
        api.search('alpha',measurements=[{'id':'a','type':'term','text':'alpha'}],filters={'callsigns':['P4_0_TEST']},excerpt_limit=0)
