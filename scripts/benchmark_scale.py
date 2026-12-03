"""Read-only scale benchmark against an explicitly selected immutable build."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import time

from radiotalk.analysis import RadioTalkSearch
from radiotalk.search import successful


CASES = [
    ('term', 'Trump', {}),
    ('phrase', '"Donald Trump"', {}),
    ('boolean_and', 'Trump AND border', {}),
    ('boolean_or', 'Trump OR president', {}),
    ('boolean_negation', '(Trump OR president) AND border NOT Canada', {}),
    ('prefix', 'elect*', {}),
    ('filtered', 'Trump', {'filters':{'callsigns':['KABC']}, 'start':'2018-10-31T00:00:00Z','end':'2018-11-01T00:00:00Z'}),
    ('absent', 'zzzznonexistentphase6', {}),
]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--mode',choices=['documents','complete'],required=True)
    parser.add_argument('--runs',type=int,default=3)
    args=parser.parse_args()
    if args.runs<1:parser.error('runs must be positive')
    args.output.mkdir(parents=True,exist_ok=True)
    api=RadioTalkSearch.from_config(args.config); backend=api.backend
    report={'started_utc':datetime.now(timezone.utc).isoformat(),'build_hash':backend.build_hash,
            'index_uuids':backend.index_uuids,'engine':backend.version,'execution_code_hash':backend.execution_code_hash,
            'mode':args.mode,'runs':args.runs,'cache_method':'No cache flush; first observation and subsequent observations retained separately; sequential single client.', 'results':[]}
    def save():
        (args.output/'benchmark.json').write_text(json.dumps(report,indent=2)+'\n')
    save()
    selected=CASES if args.mode=='documents' else [CASES[i] for i in [6,2,1,0]]
    for name,query,kwargs in selected:
        if args.mode=='documents':
            for scope in ['snippets','context']:
                dsl=backend.query_body(query,scope,**kwargs)
                for kind in ['exact_search','document_aggregations']:
                    times=[];count=None
                    for repeat in range(args.runs):
                        clock=time.perf_counter()
                        if kind=='exact_search':
                            result=successful(backend.client.request('POST',f'/{backend.indexes[scope]}/_search?allow_partial_search_results=false',
                                {'query':dsl,'size':5,'track_total_hits':True,'_source':False,'sort':[{'segment_start_time':'asc'},{'id':'asc'}]},retry=True))
                            current=result['hits']['total']['value']
                        else:
                            result=backend.search(query,scope,limit=0,breakdowns=True,interval='day',**kwargs)
                            current=result['matching_document_count']
                            assert sum(b['doc_count'] for b in result['timeline'])==current
                            assert all(sum(b['doc_count'] for b in buckets)==current for buckets in result['breakdowns'].values())
                        times.append(time.perf_counter()-clock)
                        if count is not None:assert current==count
                        count=current
                    row={'name':name,'query':query,'filters_and_dates':kwargs,'scope':scope,'kind':kind,'matching_documents':count,'seconds':times,'median_seconds':statistics.median(times)}
                    report['results'].append(row);save();print(json.dumps(row),flush=True)
        else:
            definitions=[{'id':'trump','type':'term','text':'Trump'}]
            if name=='phrase':definitions=[{'id':'phrase','type':'phrase','text':'Donald Trump'}]
            if name=='boolean_and':definitions.append({'id':'border','type':'term','text':'border'})
            times=[];counts=None
            for repeat in range(args.runs):
                print(f'Start complete analysis: {name}, run {repeat+1}',flush=True)
                clock=time.perf_counter()
                result=api.search(query,measurements=definitions,excerpt_limit=1,interval='day',**kwargs)
                times.append(time.perf_counter()-clock)
                current={key:result[key] for key in ['matching_snippet_count','matching_context_count','snippets_in_matching_contexts_count','occurrence_counts']}
                if counts is not None:assert counts==current
                counts=current
                (args.output/f'{name}-{repeat+1}.json').write_text(json.dumps(result)+'\n')
                row={'name':name,'query':query,'filters_and_dates':kwargs,'run':repeat+1,'seconds':times[-1],**counts}
                report['results'].append(row);save();print(json.dumps(row),flush=True)
    api._verify_snapshot()
    report['finished_utc']=datetime.now(timezone.utc).isoformat();save()


if __name__=='__main__':main()
