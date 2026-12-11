"""One-off Phase 7 read-only verification and sequential measurements.

Waits for the recorded October build; never downloads or ingests. Preserved as
experiment orchestration, not a general deployment command. Run from the
repository root using the installed environment; child commands use that same
Python interpreter.
"""
import argparse
import gzip,json,subprocess,time
import sys
from pathlib import Path
from radiotalk.client import Client
from radiotalk.common import identity
from radiotalk.search import successful


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    work=Path('data/phase7')
    manifest=work/'builds/1529ae3e5f75a02b/build.json'
    while True:
        r=json.loads(manifest.read_text())
        if r['status']=='complete':break
        if r['status'] in ['failed','publication_failed']:raise RuntimeError(r)
        time.sleep(10)
    c=Client.from_path(work/'profile.json')
    assert r['source_inputs'][0]['input_sha256']=='5f683e4431ea7ba1a70dde2a3d76635d9289fdb61887d30dc9f925416c756395'
    assert len(r['source_inputs'])==1
    names=r['physical_indexes']
    checks={}
    for scope,name in zip(['snippets','context'],names):
        aggs={'first_start':{'min':{'field':'segment_start_time'}},'last_start':{'max':{'field':'segment_start_time'}},'last_end':{'max':{'field':'segment_end_time'}},'days':{'date_histogram':{'field':'segment_start_time','calendar_interval':'day','time_zone':'UTC'}}}
        if scope=='context':aggs['members']={'sum':{'field':'snippet_count'}}
        else:
            aggs.update({'first_source_line':{'min':{'field':'source_line'}},'last_source_line':{'max':{'field':'source_line'}},'content':{'terms':{'field':'has_content'}}})
        checks[scope]=successful(c.request('POST',f'/{name}/_search?allow_partial_search_results=false',{'size':0,'track_total_hits':True,'query':{'match_all':{}},'aggs':aggs}))
    assert checks['snippets']['hits']['total']['value']==r['indexed_snippets']==19780229
    assert checks['context']['hits']['total']['value']==r['indexed_contexts']
    assert checks['context']['aggregations']['members']['value']==19780229
    # Independent gzip EOF count and evenly spaced original-record comparisons.
    selected={}
    with gzip.open('data/2018_10.json.gz','rb') as stream:
        for count,line in enumerate(stream,1):
            if count%40000==1:selected[identity(['v1.0',r['source_inputs'][0]['input_sha256'],count])]=json.loads(line)
    assert count==19780229
    for offset in range(0,len(selected),100):
        ids=list(selected)[offset:offset+100]
        docs=c.request('POST',f'/{names[0]}/_mget',{'ids':ids})['docs']
        assert len(docs)==len(ids)
        for doc in docs:assert doc['found'] and doc['_source']['original_record']==selected[doc['_id']]
    checks['independent_source_records']=count
    checks['evenly_spaced_source_records_compared']=len(selected)
    checks['source_comparison_ids']=list(selected)
    checks['post_ingest_stats']=c.request('GET',f'/{",".join(names)}/_stats/store,docs,translog,merge')
    checks['development_counts']={a:c.request('GET',f'/{a}/_count')['count'] for a in ['radiotalk_snippets','radiotalk_context']}
    assert checks['development_counts']=={'radiotalk_snippets':224669,'radiotalk_context':46406}
    (work/'verification.json').write_text(json.dumps(checks,indent=2)+'\n')
    print('Full source count, source checks, context member reconciliation, and original development counts passed',flush=True)
    python=sys.executable
    for mode,runs in [('documents',3),('complete',2)]:
        subprocess.run([python,'-m','radiotalk_processing.scripts.measure_process','--output',f'data/phase7/{mode}-process','--',python,'-m','radiotalk_processing.experiments.benchmark_scale','--config','data/phase7/profile.json','--output',f'data/phase7/{mode}','--mode',mode,'--runs',str(runs)],check=True)
    subprocess.run([python,'-m','radiotalk_processing.scripts.measure_process','--output','data/phase7/ui-process','--',python,'-m','radiotalk_processing.experiments.probe_scale_ui','--config','data/phase7/profile.json','--output','data/phase7/ui.json'],check=True)
    print('PHASE7_MEASUREMENTS_COMPLETE',flush=True)


if __name__ == '__main__':
    main()
