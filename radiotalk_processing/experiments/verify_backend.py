"""Record compact evidence from the real indexed sample; never downloads or ingests."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from radiotalk.client import Client, is_loopback
from radiotalk.common import ROOT, file_hash, identity, load_json, write_json
from radiotalk.search import SearchBackend
from urllib.parse import urlsplit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=Path('config/opensearch/local.json'))
    parser.add_argument('--output',type=Path,default=Path('docs/phase3a_results.json'))
    parser.add_argument('--local-resources',action='store_true')
    args=parser.parse_args()
    backend=SearchBackend(Client.from_path(args.config))
    client=backend.client
    build=load_json(ROOT/'data/builds'/backend.meta['snippets']['build_id']/'build.json')
    counts={scope:client.request('GET','/'+index+'/_count')['count'] for scope,index in backend.indexes.items()}
    assert counts=={'snippets':build['indexed_snippets'],'context':build['indexed_contexts']}
    current_code_hash=identity({name:file_hash(ROOT/'radiotalk_processing/src/radiotalk'/name) for name in ('common.py','client.py','context.py','ingest.py')})
    assert current_code_hash==build['code_hash'], 'Stored build differs from current ingestion code'
    checks=[]
    definitions=[{'id':'election','type':'term','text':'election'}, {'id':'election_day','type':'phrase','text':'election day'}]
    queries=['"election day"','(election OR midterm*) AND (vote OR voting) AND NOT sports']
    for query in queries:
        result={'query':query,'scopes':{}}
        for scope in ('snippets','context'):
            selected=backend.search(query,scope,limit=0,breakdowns=True)
            for buckets in selected['breakdowns'].values():
                assert sum(b['doc_count'] for b in buckets)==selected['matching_document_count']
            occurrences=backend.occurrences(query,scope,definitions)
            assert occurrences['processed_matching_documents']==selected['matching_document_count']
            result['scopes'][scope]={'matching_document_count':selected['matching_document_count'],
                'occurrence_counts':occurrences['occurrence_counts'],
                'timeline_document_count_sum':sum(b['doc_count'] for b in selected['timeline']),
                'breakdown_bucket_counts':{field:len(buckets) for field,buckets in selected['breakdowns'].items()}}
        checks.append(result)
    stats=client.request('GET','/'+','.join(backend.indexes.values())+'/_stats/store,docs')
    health=client.request('GET','/_cluster/health')
    info=client.request('GET','/_nodes/jvm,os,process')
    nodes=client.request('GET','/_nodes/stats/jvm,process')['nodes']
    resources=[]
    for node_id,node in nodes.items():
        value={'jvm_version':info['nodes'][node_id]['jvm']['version'],
               'heap_max_bytes':node['jvm']['mem']['heap_max_in_bytes'],
               'heap_used_bytes_at_verification':node['jvm']['mem']['heap_used_in_bytes'],
               'cpu_percent_at_verification':node['process']['cpu']['percent']}
        if args.local_resources:
            if not all(is_loopback(urlsplit(h).hostname) for h in client.hosts):raise ValueError('Local resources require loopback')
            pid=info['nodes'][node_id]['process']['id']
            value['process_rss_bytes_at_verification']=int(subprocess.check_output(['ps','-p',str(pid),'-o','rss='],text=True).strip())*1024
        resources.append(value)
    result={'phase':'3A','verified_at_utc':datetime.now(timezone.utc).isoformat(),'engine':backend.version,
            'build_hash':backend.build_hash,'execution_code_hash':backend.execution_code_hash,'physical_indexes':backend.indexes,
            'indexed_counts':counts,'cluster':{k:health[k] for k in ('status','number_of_nodes','number_of_data_nodes')},
            'ingest':build,'current_primary_store_bytes':{scope:stats['indices'][index]['primaries']['store']['size_in_bytes'] for scope,index in backend.indexes.items()},
            'resources':resources,'search_checks':checks,
            'notes':['Index sizes are a point-in-time measurement; background merges can change them without changing counts.',
                     'Final ingestion was a warm-cache rerun after build-metadata hardening; an earlier sample build took 68.13 seconds.',
                     'JVM RSS/heap/CPU are post-ingest snapshots, not measured ingest peaks.',
                     'Only the development sample was ingested; no full-month ingestion occurred.']}
    write_json(args.output,result)
    print(json.dumps({key:result[key] for key in ('indexed_counts','current_primary_store_bytes','resources')},indent=2))


if __name__=='__main__':main()
