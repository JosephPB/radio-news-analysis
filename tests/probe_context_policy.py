"""Bounded offline design check against the existing sample; creates no index."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from phase2_reference import windows, ns, stable_id
from radiotalk.io import iter_records
from radiotalk_processing.scripts.analyze import distribution
from radiotalk_processing.scripts.create_sample import sha256


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    policy_path=root/'config/context_policy.json'
    policy=json.loads(policy_path.read_text())
    manifest=json.loads(args.input.with_suffix('.jsonl.manifest.json').read_text())
    assert sha256(args.input)==manifest['sample_sha256']
    records=[]
    with args.input.with_suffix('.jsonl.lines.txt').open() as lines:
        for number,r in iter_records(args.input):
            if number>250000:
                raise ValueError('This design probe is bounded to 250,000 records')
            original_line=int(next(lines))
            r.update(id=stable_id([manifest['source_sha256'],original_line]),source_line=original_line,
                     source_object_sha256=manifest['source_sha256'],corpus_id='oct31-dev-v1')
            records.append(r)
        assert lines.read()==''
    result=windows(records,policy)
    all_ids=[r['id'] for w in result for r in w['records']]
    assert len(all_ids)==len(set(all_ids))==manifest['records']
    for w in result:
        members=w['records']
        assert len({r['callsign'] for r in members})==1
        assert len({r['audio_chunk_id'].rsplit('/',1)[0] for r in members})==1
        if len(members)>1:
            assert all(0<=ns(b['segment_start_time'])-ns(a['segment_end_time'])<=2*10**9 for a,b in zip(members,members[1:]))
            assert ns(members[-1]['segment_end_time'])-ns(members[0]['segment_start_time'])<=120*10**9
    report={'scope':'Phase 2 bounded context-policy reference model; no search/index/ingestion; not Lucene validation',
            'input_sample_sha256':manifest['sample_sha256'],'policy_file_sha256':sha256(policy_path),
            'policy_id':policy['policy_id'],'source_records':len(records),'context_documents':len(result),
            'singleton_contexts':sum(len(w['records'])==1 for w in result),
            'empty_singleton_contexts':sum(not w['content'].strip() for w in result),
            'break_after_counts':dict(sorted(Counter(w['break_after'] for w in result).items())),
            'snippets_per_context':distribution([len(w['records']) for w in result]),
            'context_span_seconds':distribution([(ns(w['records'][-1]['segment_end_time'])-ns(w['records'][0]['segment_start_time']))/10**9 for w in result]),
            'all_source_records_preserved_once':True}
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
