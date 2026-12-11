"""Reproducible offline pilot on the approved RadioTalk development sample.

Uses production source normalization/context construction, then the chunker's
explicit local Boolean dialect. Does not claim an OpenSearch export or six-month
coverage. No downloads, new index, or modification of context policy."""
import argparse
from pathlib import Path
from radiotalk.common import ROOT
from chunking.sample_pilot import (
    run
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sample', type=Path, default=ROOT/'data/dev_sample.jsonl')
    parser.add_argument('--queries', type=Path, nargs='+', required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    run(args.sample, args.queries, args.output_dir)


if __name__ == '__main__':
    main()
