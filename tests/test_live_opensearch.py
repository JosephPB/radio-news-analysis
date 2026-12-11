"""Opt-in engine conformance; only uniquely named synthetic indexes are created/deleted."""
import copy
import gzip
from decimal import Decimal
import json
import os
from pathlib import Path
import uuid
import pytest
from radiotalk.client import Client
from radiotalk.common import ROOT,load_json
from radiotalk.ingest import ingest
from radiotalk.search import SearchBackend

pytestmark = [pytest.mark.integration, pytest.mark.opensearch]
CASES=load_json(ROOT/'tests/fixtures/phase2/semantics.json')


@pytest.fixture(scope='module')
def live(tmp_path_factory):
    if not os.environ.get('RADIOTALK_OPENSEARCH_TEST_CONFIG'):
        pytest.skip('Set RADIOTALK_OPENSEARCH_TEST_CONFIG for real engine conformance')
    config=load_json(os.environ['RADIOTALK_OPENSEARCH_TEST_CONFIG'])
    tag='rt_test_'+uuid.uuid4().hex[:12]
    config['indexes']['snippets_alias']=tag+'_snippets'
    config['indexes']['context_alias']=tag+'_context'
    config['request']['page_size']=2  # force multiple PIT pages and unordered term-vector batches
    config['request']['termvector_batch_size']=2
    client=Client(config)
    folder=tmp_path_factory.mktemp('opensearch_contract')
    paths=[]
    for i,case in enumerate(CASES):
        groups={}
        for row in case['records']:
            row=copy.deepcopy(row)
            row['callsign']=f'C{i}_'+row['callsign']
            parts=row['audio_chunk_id'].split('/')
            parts[1]=row['callsign'];row['audio_chunk_id']='/'.join(parts)
            # A distinct original source object must remain a context boundary.
            key=row['source_object_sha256'] if case['name']=='source_object_boundary' else 'one'
            groups.setdefault(key,[]).append(row)
        for key,rows in groups.items():
            path=folder/(f'case_{i}_{key}.jsonl.gz' if i==0 else f'case_{i}_{key}.jsonl')
            payload=''.join(json.dumps(r)+'\n' for r in rows).encode()
            if i==0:path.write_bytes(gzip.compress(payload,mtime=0))
            else:path.write_bytes(payload)
            paths.append(path)
    report=None
    try:
        report=ingest(client,paths,tag,work_dir=folder/'builds',bulk_actions=5)
        assert report['quarantined']==0
        backend=SearchBackend(client)
        yield backend,report
    finally:
        # Only indexes with our per-test random namespace may be removed.
        if report:
            for name in report['physical_indexes']:
                assert name.startswith(tag+'_')
                client.request('DELETE','/'+name)


@pytest.mark.parametrize('case_index',range(len(CASES)),ids=[c['name'] for c in CASES])
def test_live_boolean_boundaries_and_exact_occurrences(live,case_index):
    backend,report=live
    case=CASES[case_index]
    filters={'callsigns':sorted({f'C{case_index}_'+r['callsign'] for r in case['records']})}
    target={**case['measurement'],'id':'target'}
    for scope,key in [('snippets','expected_snippet_hits'),('context','expected_context_hits')]:
        result=backend.search(case['query'],scope,filters=filters,limit=0)
        assert result['matching_document_count']==len(case[key])
        counted=backend.occurrences(case['query'],scope,[target],filters=filters)
        for count_scope,values in counted['occurrence_counts'].items():
            assert values['target']==case['expected_occurrences'][count_scope]


def test_live_analyzer_offsets_stopwords_and_no_stemming(live):
    backend,report=live
    analyzed=backend.client.request('POST','/'+backend.indexes['snippets']+'/_analyze',
        {'analyzer':'radiotalk_text_v1','text':"The vote voting New-York O'Neil 😀 café"})['tokens']
    assert [t['token'] for t in analyzed]==['the','vote','voting','new','york',"o'neil",'😀','café']
    offsets=backend.client.request('POST','/'+backend.indexes['snippets']+'/_analyze',
        {'analyzer':'radiotalk_text_v1','text':'😀 new'})['tokens']
    assert offsets[-1]['start_offset']==3  # Java/Lucene UTF-16, not Python code points
    long_tokens=backend.client.request('POST','/'+backend.indexes['snippets']+'/_analyze',
        {'analyzer':'radiotalk_text_v1','text':'x'*256})['tokens']
    assert [t['token'] for t in long_tokens]==['x'*255,'x']
    counted=backend.occurrences('ELECT*','snippets',[{'id':'prefix','type':'prefix','text':'ELECT'}],filters={'callsigns':['C6_TEST']})
    assert counted['occurrence_counts']['matching_snippets']['prefix']==2


def test_live_source_retrieval_and_display_expansion(live):
    backend,report=live
    result=backend.search('alpha AND beta','context',filters={'callsigns':['C0_TEST']},limit=1)
    context=result['excerpts'][0]['_id']
    sources=backend.source_snippets(context)
    assert [r['content'] for r in sources]==['alpha','beta']
    expanded=backend.expand(sources[0]['id'])
    assert expanded['affects_counts'] is False
    assert len(expanded['snippets'])==2


def test_live_build_is_immutable_and_aliases_match(live):
    backend,report=live
    assert report['indexed_snippets']==sum(len(c['records']) for c in CASES)
    assert backend.meta['snippets']['build_hash']==backend.meta['context']['build_hash']
    for name in backend.indexes.values():
        blocks=backend.client.request('GET','/'+name+'/_settings')[name]['settings']['index']['blocks']
        assert blocks['write']=='true'


def test_live_partial_context_filter_diagnostic(live):
    backend,report=live
    args={'start':'2018-10-31T16:00:01Z','end':'2018-10-31T16:00:02Z','filters':{'callsigns':['C0_TEST']},'limit':0}
    assert backend.search('alpha OR beta','snippets',**args)['matching_document_count']==1
    context=backend.search('alpha OR beta','context',**args)
    assert context['matching_document_count']==0
    assert context['excluded_partial_contexts_count']==1


def test_live_calendar_histogram(live):
    backend,report=live
    result=backend.search('alpha OR beta','snippets',filters={'callsigns':['C0_TEST']},limit=0,interval='day')
    assert len(result['timeline'])==1
    assert result['timeline'][0]['doc_count']==2
    assert result['timeline_interval']=='day'


def test_live_exact_build_reuse(live):
    backend,report=live
    folder=Path(report['source_inputs'][0]['path']).parent
    reused=ingest(backend.client,[source['path'] for source in report['source_inputs']],report['corpus_id'],work_dir=folder/'builds')
    assert reused['reused'] is True
    assert reused['indexed_snippets']==report['indexed_snippets']


@pytest.mark.parametrize('failure', ['uuid', 'write_block', 'failed_count_shard'])
def test_completed_build_reuse_rejects_invalid_snapshot(live, monkeypatch, failure):
    backend, report = live
    folder = Path(report['source_inputs'][0]['path']).parent
    request = backend.client.request
    def altered(method, path, *args, **kwargs):
        assert path != '/_aliases', 'Invalid build must never be republished'
        response = request(method, path, *args, **kwargs)
        if path.endswith('/_settings') and method == 'GET':
            settings = next(iter(response.values()))['settings']['index']
            if failure == 'uuid':settings['uuid'] = 'replacement'
            if failure == 'write_block':settings['blocks']['write'] = 'false'
        if path.endswith('/_count') and failure == 'failed_count_shard':
            response['_shards']['failed'] = 1
        return response
    monkeypatch.setattr(backend.client, 'request', altered)
    with pytest.raises(ValueError, match='identity/count'):
        ingest(backend.client, [s['path'] for s in report['source_inputs']], report['corpus_id'], work_dir=folder/'builds')


def test_live_policy_drift_fails_before_search(live,tmp_path):
    backend,report=live
    config=copy.deepcopy(backend.client.config)
    policy=load_json(ROOT/'config/query_policy.json')
    policy['semantics_version']='changed'
    path=tmp_path/'changed_policy.json';path.write_text(json.dumps(policy))
    config['policies']['query']=str(path)
    with pytest.raises(ValueError,match='Query policy differs'):
        SearchBackend(Client(config))
