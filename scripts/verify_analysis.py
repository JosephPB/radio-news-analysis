"""Inspect real indexed RadioTalk results for the six Phase 4 research queries."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import write_json

QUERIES = [
    ('Trump', [('trump','term','Trump')]),
    ('"Donald Trump"', [('donald_trump','phrase','Donald Trump'),('trump','term','Trump')]),
    ('Trump OR president', [('trump','term','Trump'),('president','term','president')]),
    ('Trump AND border', [('trump','term','Trump'),('border','term','border')]),
    ('(Trump OR president) AND (border OR immigration)', [('trump','term','Trump'),('president','term','president'),('border','term','border'),('immigration','term','immigration')]),
    ('(Trump OR president) AND border NOT Canada', [('trump','term','Trump'),('president','term','president'),('border','term','border'),('canada','term','Canada')]),
]


def satisfies_case(index, analyzed):
    # Explicit predicates for these six checks only, never a production raw-query parser.
    tokens = {t['position']: t['token'] for t in analyzed}
    words = set(tokens.values())
    if index == 0: return 'trump' in words
    if index == 1: return any(word == 'donald' and tokens.get(pos+1) == 'trump' for pos,word in tokens.items())
    if index == 2: return bool({'trump','president'} & words)
    if index == 3: return {'trump','border'} <= words
    if index == 4: return bool({'trump','president'} & words) and bool({'border','immigration'} & words)
    return bool({'trump','president'} & words) and 'border' in words and 'canada' not in words


def verify(api, results_dir=None):
    backend = api.backend
    counts = {scope: backend.client.request('GET',f'/{index}/_count')['count'] for scope,index in backend.indexes.items()}
    checks = []
    for i,(query,targets) in enumerate(QUERIES):
        definitions = [{'id':name,'type':kind,'text':text} for name,kind,text in targets]
        result = api.search(query, measurements=definitions, interval=('hour','day','week')[i%3], excerpt_limit=2)
        assert result['matching_snippet_count'] > 0 and result['matching_context_count'] > 0
        inspected = []
        for scope,documents in result['documents'].items():
            for hit in documents['excerpts']:
                source = hit['_source']
                analyzed = backend.client.request('POST',f'/{backend.indexes[scope]}/_analyze',
                    {'analyzer':'radiotalk_text_v1','text':source['content']})['tokens']
                assert satisfies_case(i, analyzed), (query, source['id'])
                sources = hit['source_snippets'] if scope == 'context' else [source]
                assert '\n'.join(row['original_record']['content'] for row in sources) == source['content']
                for row in sources:
                    assert row['original_record']['callsign'] == row['callsign']
                    assert row['source_line'] > 0 and len(row['source_object_sha256']) == 64
                neighbors = hit['neighboring_context']
                assert neighbors['affects_counts'] is False
                assert {row['parent_audio_id'] for row in neighbors['snippets']} == {source['parent_audio_id']}
                assert hit['highlight']['content']
                inspected.append({'scope':scope,'id':hit['_id'],'callsign':source['callsign'],
                                  'start':source['segment_start_time'],'content_excerpt':source['content'][:420],
                                  'highlights':hit['highlight']['content'],
                                  'source_snippet_ids':[row['id'] for row in sources],
                                  'neighbor_count':len(neighbors['snippets'])})
        if i == 5:
            for scope in ('snippets','context'):
                explicit = backend.search('(Trump OR president) AND border AND NOT Canada',scope,limit=0)
                assert explicit['matching_document_count'] == result['documents'][scope]['matching_document_count']
            assert all(values['canada'] == 0 for values in result['occurrence_counts'].values())
        if results_dir:
            write_json(Path(results_dir)/f'query_{i+1}.json',result)
        checks.append({'query':query,'interval':result['documents']['snippets']['timeline_interval'],
                       **{key:result[key] for key in ('matching_snippet_count','matching_context_count',
                          'snippets_in_matching_contexts_count','occurrence_counts')},
                       'elapsed_seconds':result['provenance']['elapsed_seconds'],'inspected_records':inspected})
    # Exercise actual geographical, station, show and nanosecond-aware time filters.
    sample = api.search('Trump',measurements=[{'id':'trump','type':'term','text':'Trump'}],excerpt_limit=1)
    first = sample['documents']['snippets']['excerpts'][0]['_source']
    filters = {'callsigns':[first['callsign']], 'states':[first['state']], 'cities':[first['city']]}
    if first.get('show_name'): filters['show_names'] = [first['show_name']]
    else: filters['show_name_missing'] = True
    filtered = api.search('Trump',measurements=[{'id':'trump','type':'term','text':'Trump'}],filters=filters,
                          start=first['segment_start_time'],end=first['segment_end_time'],excerpt_limit=10)
    assert filtered['matching_snippet_count'] >= 1
    for hit in filtered['documents']['snippets']['excerpts']:
        assert api._in_selection(hit['_source'], first['segment_start_time'], first['segment_end_time'],filters)
    return {'phase':'4','verified_at_utc':datetime.now(timezone.utc).isoformat(),'indexed_counts':counts,
            'build_hash':backend.build_hash,'physical_indexes':backend.indexes,'index_uuids':backend.index_uuids,
            'engine':backend.version,'execution_code_hash':backend.execution_code_hash,
            'checks':checks,'filtered_check':{'filters':filters,'start':first['segment_start_time'],
                'end':first['segment_end_time'],'matching_snippet_count':filtered['matching_snippet_count'],
                'matching_context_count':filtered['matching_context_count'],
                'excluded_partial_contexts_count':filtered['excluded_partial_contexts_count']},
            'inspection':'Each returned excerpt was re-analyzed by the pinned engine and checked against an explicit predicate; original source text, provenance, highlights and same-parent neighbors were inspected.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=Path('config/opensearch/local.json'))
    parser.add_argument('--output',type=Path,default=Path('docs/phase4_results.json'))
    parser.add_argument('--results-dir',type=Path,default=Path('data/phase4_results'))
    args = parser.parse_args()
    report = verify(RadioTalkSearch.from_config(args.config),args.results_dir)
    write_json(args.output,report)
    print(json.dumps([{key:check[key] for key in ('query','matching_snippet_count','matching_context_count',
                      'snippets_in_matching_contexts_count','occurrence_counts','elapsed_seconds')} for check in report['checks']],indent=2))


if __name__ == '__main__': main()
