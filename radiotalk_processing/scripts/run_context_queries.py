"""Export complete context matches and daily snippet totals from YAML definitions."""
import argparse
from pathlib import Path
from radiotalk.client import Client
from radiotalk.search import SearchBackend
from radiotalk.query_definitions import FIELDS, definition
from radiotalk.context_export import (
    COLUMNS, MEMBERS, MEMBER_DETAILS, CONTEXT_DETAILS, chart, export
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, default=Path(".local/ec2/october-march.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("analysis-output"))
    args = parser.parse_args()
    backend = SearchBackend(Client.from_path(args.config))
    for path in args.files:
        raw = path.read_bytes()
        spec = definition(raw)
        print(f"Running {path} for {spec['title']}", flush=True)
        print(f"Saved {export(backend, raw, spec, args.output_dir)}", flush=True)


if __name__ == "__main__":
    main()
