"""Inspect real indexed RadioTalk results for the six Phase 4 research queries."""
import argparse
import json
from pathlib import Path
from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import write_json
from radiotalk.validation import (
    QUERIES, satisfies_case, verify
)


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
