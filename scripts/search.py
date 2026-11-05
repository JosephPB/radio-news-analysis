"""Run real configured-endpoint searches; optional exact positional counts."""
import argparse
import json
from pathlib import Path
from radiotalk.client import Client
from radiotalk.common import ROOT, load_json
from radiotalk.search import SearchBackend


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,default=Path("config/opensearch/local.json"))
    selection=parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--query")
    selection.add_argument("--event",type=Path)
    parser.add_argument("--scope",choices=["snippets","context","both"],default="both")
    parser.add_argument("--start");parser.add_argument("--end")
    parser.add_argument("--callsign",action="append")
    parser.add_argument("--term",action="append",default=[])
    parser.add_argument("--phrase",action="append",default=[])
    parser.add_argument("--prefix",action="append",default=[])
    parser.add_argument("--limit",type=int,default=3)
    parser.add_argument("--breakdowns",action="store_true")
    parser.add_argument("--interval",choices=["hour","day","week"],default="hour")
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    backend=SearchBackend(Client.from_path(args.config))
    definitions=[{"id":f"{kind}_{i}","type":kind,"text":value} for kind in ("term","phrase","prefix") for i,value in enumerate(getattr(args,kind))]
    query,start,end,filters=args.query,args.start,args.end,({"callsigns":args.callsign} if args.callsign else {})
    requested_scopes=None
    interval=args.interval
    if args.event:
        if definitions or start or end or filters:parser.error("Event definitions cannot be silently overridden")
        from jsonschema import Draft202012Validator, FormatChecker
        event=load_json(args.event)
        Draft202012Validator(load_json(ROOT/'schemas/event_query.schema.json'),format_checker=FormatChecker()).validate(event)
        if event['corpus']['id']!=backend.corpus_id or event['corpus']['manifest_sha256']!=backend.meta['snippets']['input_manifest_sha256']:
            raise ValueError("Event corpus does not match the pinned indexed snapshot")
        query,start,end,filters=event['query'],event['time']['start_inclusive'],event['time']['end_exclusive'],event['filters']
        definitions=event['measurements']
        interval=event['timeline']['interval']
        requested_scopes=event['occurrence_scopes']
    result={"status":"complete","build_hash":backend.build_hash,"results":{}}
    for scope in (["snippets","context"] if args.scope=="both" else [args.scope]):
        output=backend.search(query,scope,start=start,end=end,filters=filters,limit=args.limit,breakdowns=args.breakdowns,interval=interval)
        if definitions:output['occurrences']=backend.occurrences(query,scope,definitions,start=start,end=end,filters=filters)
        if definitions and requested_scopes is not None:
            output['occurrences']['occurrence_counts']={k:v for k,v in output['occurrences']['occurrence_counts'].items() if k in requested_scopes}
        result['results'][scope]=output
    text=json.dumps(result,indent=2,ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(text+'\n')
    print(text)


if __name__=='__main__':
    main()
