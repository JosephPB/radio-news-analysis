"""Read-only, bounded development-corpus audit; never downloads or ingests.

Independent source reconstruction and explicit query predicates. The only shared
linguistic authority is the pinned engine analyzer, exercised over source words,
not the stored term vectors or the production occurrence/count implementation.
"""
import argparse
from bisect import bisect_right
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import gzip
import hashlib
import io
import csv
import json
from pathlib import Path
import platform
import sqlite3
import statistics
import tempfile
import time

from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import file_hash, write_json
from radiotalk.ui_support import aggregate_csv, excerpts_csv, json_export


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def nanos(value):
    return int(Decimal(str(value))*10**9)


def utc(value):
    seconds, fraction = divmod(value, 10**9)
    return datetime.fromtimestamp(seconds, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S') + f'.{fraction:09d}Z'


def iter_windows(db):
    """Independent implementation of the documented fixed development policy."""
    group = []
    for (payload,) in db.execute('SELECT payload FROM source ORDER BY station,parent,start,end,suffix,line'):
        row = json.loads(payload)
        if group:
            first, prev = group[0], group[-1]
            join = (row['callsign']==prev['callsign'] and row['_parent']==prev['_parent']
                    and row['content'].strip() and prev['content'].strip()
                    and 0 <= nanos(row['segment_start_time'])-nanos(prev['segment_end_time']) <= 2*10**9
                    and row['_suffix']==prev['_suffix']+1
                    and all(row.get(k)==prev.get(k) for k in ('show_name','state','city'))
                    and nanos(row['segment_start_time'])//(86400*10**9)==nanos(prev['segment_start_time'])//(86400*10**9)
                    and nanos(row['segment_end_time'])-nanos(first['segment_start_time']) <= 120*10**9
                    and len(group)<128 and len('\n'.join(r['content'] for r in group+[row]).encode('utf-16-le'))//2<=32768)
            if not join:
                yield group
                group = []
        group.append(row)
    if group:yield group


CASES = [
    ('Trump', [('trump','term','Trump')], lambda t: 'trump' in t),
    ('"Donald Trump"', [('phrase','phrase','Donald Trump')], lambda t: any(a==['donald','trump'] for a in [t[i:i+2] for i in range(len(t)-1)])),
    ('Trump OR president', [('trump','term','Trump'),('president','term','president')], lambda t: 'trump' in t or 'president' in t),
    ('Trump AND border', [('trump','term','Trump'),('border','term','border')], lambda t: 'trump' in t and 'border' in t),
    ('(Trump OR president) AND border NOT Canada', [('trump','term','Trump'),('border','term','border')], lambda t: ('trump' in t or 'president' in t) and 'border' in t and 'canada' not in t),
    ('"election day"', [('phrase','phrase','election day')], lambda t: any(t[i:i+2]==['election','day'] for i in range(len(t)-1))),
    ('elect*', [('prefix','prefix','elect')], lambda t: any(w.startswith('elect') for w in t)),
    ('zzzznonexistentphase6', [('absent','term','zzzznonexistentphase6')], lambda t: 'zzzznonexistentphase6' in t),
]


def target_count(tokens, definition):
    _, kind, text = definition
    words = text.lower().split()
    if kind == 'prefix':return sum(word.startswith(words[0]) for word in tokens)
    return sum(tokens[i:i+len(words)]==words for i in range(len(tokens)-len(words)+1))


def run(args, db):
    api = RadioTalkSearch.from_config(args.config)
    backend, client = api.backend, api.backend.client
    manifest = json.loads(Path(str(args.sample)+'.manifest.json').read_text())
    assert manifest['records'] <= 250000, 'Development sample only'
    assert file_hash(args.sample)==manifest['sample_sha256']
    assert file_hash(str(args.sample)+'.lines.txt')==manifest['source_lines_sha256']
    assert file_hash(args.archive)==manifest['source_sha256']
    db.executescript('CREATE TABLE source (id TEXT PRIMARY KEY, line INTEGER UNIQUE, station TEXT, parent TEXT, start INTEGER, end INTEGER, suffix INTEGER, payload TEXT, indexed_context TEXT, seen INTEGER DEFAULT 0); CREATE TABLE expected (id TEXT PRIMARY KEY, ids TEXT, seen INTEGER DEFAULT 0);')
    vocabulary = set()
    empty = 0
    with args.sample.open() as sample, open(str(args.sample)+'.lines.txt') as lines:
        for count, (raw, original_line) in enumerate(zip(sample, lines, strict=True), 1):
            assert count <= 250000
            row = json.loads(raw)
            assert row['content'].isascii(), 'This word-based analyzer batching audit is bounded to the observed ASCII sample'
            line = int(original_line)
            doc_id = digest(['v1.0', manifest['source_sha256'], line])
            parent, suffix = row['audio_chunk_id'].rsplit('/',1)
            row.update(_id=doc_id, _line=line, _parent=parent, _suffix=int(suffix))
            db.execute('INSERT INTO source(id,line,station,parent,start,end,suffix,payload) VALUES (?,?,?,?,?,?,?,?)',
                       (doc_id,line,row['callsign'],parent,nanos(row['segment_start_time']),nanos(row['segment_end_time']),int(suffix),json.dumps(row)))
            vocabulary.update(row['content'].split())
            empty += not row['content'].strip()
    assert count == manifest['records']
    db.commit()
    words = sorted(vocabulary)
    token_map = {}
    for i in range(0,len(words),400):
        batch = words[i:i+400]
        offsets=[]; position=0
        for word in batch:offsets.append(position);position+=len(word)+1
        tokens=client.request('POST',f"/{backend.indexes['snippets']}/_analyze",{'analyzer':'radiotalk_text_v1','text':'\n'.join(batch)})['tokens']
        for word in batch:token_map[word]=[]
        for token in tokens:
            owner=bisect_right(offsets,token['start_offset'])-1
            assert token['end_offset']<=offsets[owner]+len(batch[owner])
            token_map[batch[owner]].append(token['token'])
    tokenize=lambda text: [token for word in text.split() for token in token_map[word]]
    expected=[{'matching_snippet_count':0,'matching_context_count':0,'snippets_in_matching_contexts_count':0,
               'occurrence_counts':{scope:{d[0]:0 for d in defs} for scope in ('matching_snippets','matching_contexts','snippets_in_matching_contexts')}} for _,defs,_ in CASES]
    manual=[]; n_context=0
    for group in iter_windows(db):
        n_context+=1
        ids=[r['_id'] for r in group]
        cid=digest({'policy':json.loads(Path('config/context_policy.json').read_text()),'partition':[backend.corpus_id,manifest['source_sha256'],group[0]['callsign'],group[0]['_parent']],'members':ids})
        db.execute('INSERT INTO expected(id,ids) VALUES (?,?)',(cid,json.dumps(ids)))
        streams=[tokenize(r['content']) for r in group]
        context_tokens=[t for stream in streams for t in stream]
        for index, (_, definitions, predicate) in enumerate(CASES):
            output=expected[index]
            for row,tokens in zip(group,streams):
                if predicate(tokens):
                    output['matching_snippet_count']+=1
                    for definition in definitions:output['occurrence_counts']['matching_snippets'][definition[0]]+=target_count(tokens,definition)
            if predicate(context_tokens):
                output['matching_context_count']+=1
                output['snippets_in_matching_contexts_count']+=len(group)
                for definition in definitions:
                    output['occurrence_counts']['matching_contexts'][definition[0]]+=target_count(context_tokens,definition)
                    output['occurrence_counts']['snippets_in_matching_contexts'][definition[0]]+=sum(target_count(t,definition) for t in streams)
        # Preserve small, deliberately diagnostic source examples for human review.
        reasons=[]
        if any(t.count('trump')>=3 for t in streams):reasons.append('repeated_trump')
        if CASES[5][2](context_tokens) and not any(CASES[5][2](t) for t in streams):reasons.append('cross_snippet_election_day')
        if any('trump' in t and 'canada' not in t for t in streams) and 'canada' in context_tokens:reasons.append('neighbor_negates_context')
        for reason in reasons:
            if not any(item['reason']==reason for item in manual):
                manual.append({'reason':reason,'context_id':cid,'records':[{k:v for k,v in row.items() if k!='_suffix'} for row in group]})
    db.commit()
    print(f'Independent source model: {count} records, {n_context} contexts, {len(words)} word forms',flush=True)
    # Enumerate indexes independently through scroll; do not use production PIT pages.
    def indexed(scope):
        response=client.request('POST',f"/{backend.indexes[scope]}/_search?scroll=2m&allow_partial_search_results=false",{'size':1000,'sort':['_doc'],'track_total_hits':True,'query':{'match_all':{}}})
        scroll=response['_scroll_id'];total=0
        try:
            while True:
                assert not response.get('timed_out') and response['_shards']['failed']==0
                hits=response['hits']['hits']
                if not hits:break
                for hit in hits:total+=1;yield hit['_source']
                response=client.request('POST','/_search/scroll',{'scroll':'2m','scroll_id':scroll})
                scroll=response.get('_scroll_id',scroll)
        finally:client.request('DELETE','/_search/scroll',{'scroll_id':[scroll]})
    for doc in indexed('snippets'):
        row=db.execute('SELECT payload,seen FROM source WHERE id=?',(doc['id'],)).fetchone()
        assert row and row[1]==0
        source=json.loads(row[0]); original={k:v for k,v in source.items() if not k.startswith('_')}
        assert doc['original_record']==original
        assert doc['content']==original['content'] and doc['content_sha256']==digest(original['content'])
        assert doc['source_line']==source['_line'] and doc['source_object_sha256']==manifest['source_sha256']
        assert doc['source_uri']=='s3://radio-talk/v1.0/monthly/2018_10.json.gz'
        for field in ('segment_start_time','segment_end_time'):assert doc[field]==utc(nanos(original[field]))
        for field in ('callsign','state','city','show_name','speaker_id','audio_chunk_id','signature','guessed_gender','studio_or_telephone'):
            assert doc.get(field)==original.get(field)
        assert doc['has_content']==bool(original['content'].strip())
        assert doc['show_name_missing']==(original.get('show_name') is None)
        db.execute('UPDATE source SET seen=1,indexed_context=? WHERE id=?',(doc['context_id'],doc['id']))
    assert db.execute('SELECT count(*) FROM source WHERE seen!=1').fetchone()[0]==0
    for doc in indexed('context'):
        match=db.execute('SELECT ids,seen FROM expected WHERE id=?',(doc['id'],)).fetchone()
        assert match and match[1]==0 and json.loads(match[0])==doc['snippet_ids']
        rows=[]
        for sid in doc['snippet_ids']:
            payload,cid=db.execute('SELECT payload,indexed_context FROM source WHERE id=?',(sid,)).fetchone()
            assert cid==doc['id'];rows.append(json.loads(payload))
        assert doc['snippet_count']==len(rows)==len(doc['members'])
        assert doc['content']=='\n'.join(r['content'] for r in rows)
        assert doc['content_sha256']==digest(doc['content'])
        assert doc['segment_start_time']==utc(nanos(rows[0]['segment_start_time']))
        assert doc['segment_end_time']==utc(nanos(rows[-1]['segment_end_time']))
        assert doc['max_snippet_start_time']==utc(nanos(rows[-1]['segment_start_time']))
        offset=0
        for member,row in zip(doc['members'],rows):
            assert member['snippet_id']==row['_id'] and member['source_line']==row['_line']
            assert (member['start_offset'],member['end_offset'])==(offset,offset+len(row['content']))
            for field in ('show_name','speaker_id'):assert member.get(field)==row.get(field)
            offset+=len(row['content'])+1
        for field in ('callsign','state','city','show_name'):assert all(doc.get(field)==row.get(field) for row in rows)
        db.execute('UPDATE expected SET seen=1 WHERE id=?',(doc['id'],))
    assert db.execute('SELECT count(*) FROM expected WHERE seen!=1').fetchone()[0]==0
    db.commit()
    # Direct original compressed archive lookup, stopping at the last selected example.
    wanted={row['_line']:row for case in manual for row in case['records']}
    found=0
    with gzip.open(args.archive,'rt') as stream:
        for line,raw in enumerate(stream,1):
            if line in wanted:
                assert json.loads(raw)=={k:v for k,v in wanted[line].items() if not k.startswith('_')}
                found+=1
            if line>=max(wanted):break
    assert found==len(wanted)
    print(f'All source/index/context checks passed; {found} example records checked directly in archive',flush=True)
    results=[]
    for index,(query,definitions,predicate) in enumerate(CASES):
        times=[];doc_times=[]
        for repeat in range(args.runs):
            begin=time.perf_counter()
            for scope in ('snippets','context'):backend.search(query,scope,limit=0,breakdowns=True)
            doc_times.append(time.perf_counter()-begin)
            begin=time.perf_counter()
            result=api.search(query,measurements=[dict(id=i,type=k,text=t) for i,k,t in definitions],excerpt_limit=1)
            times.append(time.perf_counter()-begin)
            for key,value in expected[index].items():assert result[key]==value,(query,key,result[key],value)
            assert json.loads(json_export(result))==result
            csv_rows=list(csv.DictReader(io.StringIO(aggregate_csv(result).decode('utf-8-sig'))))
            for scope,counts in result['occurrence_counts'].items():
                for target,total in counts.items():
                    metric=result['occurrence_aggregations'][scope][target]
                    assert total==metric['count']==sum(b['count'] for b in metric['timeline'])
                    assert all(sum(b['count'] for b in buckets)==total for buckets in metric['breakdowns'].values())
                    assert any(r['kind']=='total' and r['unit']=='occurrences' and r['scope']==scope and r['target_id']==target and int(r['count'])==total for r in csv_rows)
            for scope in ('snippets','context'):
                exported=list(csv.DictReader(io.StringIO(excerpts_csv(result,scope).decode('utf-8-sig'))))
                assert len(exported)==len(result['documents'][scope]['excerpts'])
        write_json(args.output.parent/f'query_{index+1}.json',result)
        results.append({'query':query,**expected[index],'complete_analysis_seconds':times,'analysis_median_seconds':statistics.median(times),'document_search_pair_seconds':doc_times,'csv_aggregate_rows':len(csv_rows)})
        print(query, expected[index]['matching_snippet_count'],expected[index]['matching_context_count'],round(statistics.median(times),3),flush=True)
    return {'audit':'phase6','checked_at_utc':datetime.now(timezone.utc).isoformat(),'platform':platform.platform(),'python':platform.python_version(),
            'sample_sha256':manifest['sample_sha256'],'source_sha256':manifest['source_sha256'],'build_hash':backend.build_hash,'index_uuids':backend.index_uuids,
            'execution_code_hash':backend.execution_code_hash,'engine':backend.version,'source_records_verified':count,'contexts_verified':n_context,
            'empty_records':empty,'source_vocabulary_forms':len(words),'archive_example_records_verified':found,'manual_examples':manual,'queries':results,
            'benchmark_method':'Sequential warm development node; no cache flush; complete API with one excerpt per population and default 60s expansion; document-only pair includes full metadata aggregations; no concurrency or month extrapolation.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default='config/opensearch/local.json')
    parser.add_argument('--sample',type=Path,default=Path('data/dev_sample.jsonl'))
    parser.add_argument('--archive',type=Path,default=Path('data/2018_10.json.gz'))
    parser.add_argument('--output',type=Path,default=Path('data/phase6/audit.json'))
    parser.add_argument('--runs',type=int,default=3)
    args=parser.parse_args()
    if args.runs<1:parser.error('--runs must be positive')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='phase6-',dir=args.output.parent) as scratch:
        with sqlite3.connect(Path(scratch)/'audit.sqlite') as db:
            report=run(args,db)
    write_json(args.output,report)


if __name__=='__main__':main()
