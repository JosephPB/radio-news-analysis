"""Ingest an explicitly selected sample/source set; never downloads data."""
import argparse
import json
from pathlib import Path
from radiotalk.client import Client
from radiotalk.ingest import ingest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,default=Path("config/opensearch/local.json"))
    parser.add_argument("--input",type=Path,nargs="+",required=True)
    parser.add_argument("--corpus-id",required=True)
    parser.add_argument("--release",default="v1.0")
    parser.add_argument("--work-dir",type=Path,default=Path("data/builds"))
    parser.add_argument("--bulk-actions",type=int,default=500)
    parser.add_argument("--resume",action="store_true")
    args=parser.parse_args()
    if args.bulk_actions<1:
        parser.error("--bulk-actions must be positive")
    result=ingest(Client.from_path(args.config),args.input,args.corpus_id,work_dir=args.work_dir,
                  release=args.release,resume=args.resume,bulk_actions=args.bulk_actions)
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
