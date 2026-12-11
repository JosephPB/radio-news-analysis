"""Explicit, resumable-by-stage October-only experiment using existing pipeline.

Never downloads or provisions resources. A completed stage is not rerun silently.
Ingestion retry semantics belong to radiotalk_processing.scripts.ingest, not this orchestration helper.
"""
import gzip
import json
from radiotalk.analysis import RadioTalkSearch
from radiotalk.client import Client
from radiotalk.common import identity
from radiotalk.search import successful

from radiotalk.release import OCTOBER_SOURCE_SHA as SOURCE_SHA, OCTOBER_RECORDS as RECORDS


def verify(config, source, root):
    builds = [json.loads(p.read_text()) for p in (root/'builds').glob('*/build.json')]
    completed = [b for b in builds if b['status'] == 'complete']
    if len(completed) != 1:
        raise ValueError('Expected exactly one completed build in this run directory')
    build = completed[0]
    assert len(build['source_inputs']) == 1
    assert build['source_inputs'][0]['input_sha256'] == SOURCE_SHA
    assert build['quarantined'] == 0
    api = RadioTalkSearch.from_config(config)
    assert api.backend.build_hash == build['build_hash']
    api._verify_snapshot()
    client = Client.from_path(config)
    report = {'build': build, 'source_size_bytes': source.stat().st_size, 'checks': {}}
    names = build['physical_indexes']
    for scope, name in zip(['snippets', 'context'], names):
        aggs = {'days': {'date_histogram': {'field': 'segment_start_time', 'calendar_interval': 'day', 'time_zone': 'UTC'}}}
        if scope == 'context':
            aggs['members'] = {'sum': {'field': 'snippet_count'}}
        result = successful(client.request('POST', f'/{name}/_search?allow_partial_search_results=false',
                           {'size': 0, 'track_total_hits': True, 'query': {'match_all': {}}, 'aggs': aggs}))
        expected = build['indexed_snippets' if scope == 'snippets' else 'indexed_contexts']
        assert result['hits']['total']['value'] == expected
        if scope == 'context':
            assert result['aggregations']['members']['value'] == RECORDS
        report['checks'][scope] = result
    assert build['indexed_snippets'] == RECORDS
    selected = {}
    with gzip.open(source, 'rb') as stream:
        for count, line in enumerate(stream, 1):
            if count % 40000 == 1:
                selected[identity(['v1.0', SOURCE_SHA, count])] = json.loads(line)
    assert count == RECORDS
    ids = list(selected)
    for offset in range(0, len(ids), 100):
        batch = ids[offset:offset+100]
        docs = client.request('POST', f'/{names[0]}/_mget', {'ids': batch})['docs']
        assert len(docs) == len(batch)
        for doc in docs:
            assert doc['found'] and doc['_source']['original_record'] == selected[doc['_id']]
    report['source_records_recounted'] = count
    report['source_records_compared'] = len(selected)
    report['source_comparison_ids'] = ids
    report['stats'] = client.request('GET', f'/{",".join(names)}/_stats/store,docs,translog,merge')
    (root/'verification.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f'Verified {count:,} source records, context membership total and {len(selected)} original records')
