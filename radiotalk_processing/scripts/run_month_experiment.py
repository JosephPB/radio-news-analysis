"""Explicit, resumable-by-stage October-only experiment using existing pipeline.

Never downloads or provisions resources. A completed stage is not rerun silently.
Ingestion retry semantics belong to radiotalk_processing.scripts.ingest, not this orchestration helper.
"""
import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys
from radiotalk.analysis import RadioTalkSearch
from radiotalk.client import Client
from radiotalk.common import file_hash, identity
from radiotalk.search import successful

SOURCE_SHA = '5f683e4431ea7ba1a70dde2a3d76635d9289fdb61887d30dc9f925416c756395'
RECORDS = 19780229


def verify(config, source, root):
    builds = [json.loads(p.read_text()) for p in (root/'builds').glob('*/build.json')]
    completed = [b for b in builds if b['status'] == 'complete']
    if len(completed) != 1:
        raise ValueError('Expected exactly one completed build in this run directory')
    build = completed[0]
    assert len(build['source_inputs']) == 1
    assert build['source_inputs'][0]['input_sha256'] == SOURCE_SHA
    assert build['quarantined'] == 0
    api = RadioTalkSearch.from_config(config)
    assert api.backend.build_hash == build['build_hash']
    api._verify_snapshot()
    client = Client.from_path(config)
    report = {'build': build, 'source_size_bytes': source.stat().st_size, 'checks': {}}
    names = build['physical_indexes']
    for scope, name in zip(['snippets', 'context'], names):
        aggs = {'days': {'date_histogram': {'field': 'segment_start_time', 'calendar_interval': 'day', 'time_zone': 'UTC'}}}
        if scope == 'context':
            aggs['members'] = {'sum': {'field': 'snippet_count'}}
        result = successful(client.request('POST', f'/{name}/_search?allow_partial_search_results=false',
                           {'size': 0, 'track_total_hits': True, 'query': {'match_all': {}}, 'aggs': aggs}))
        expected = build['indexed_snippets' if scope == 'snippets' else 'indexed_contexts']
        assert result['hits']['total']['value'] == expected
        if scope == 'context':
            assert result['aggregations']['members']['value'] == RECORDS
        report['checks'][scope] = result
    assert build['indexed_snippets'] == RECORDS
    selected = {}
    with gzip.open(source, 'rb') as stream:
        for count, line in enumerate(stream, 1):
            if count % 40000 == 1:
                selected[identity(['v1.0', SOURCE_SHA, count])] = json.loads(line)
    assert count == RECORDS
    ids = list(selected)
    for offset in range(0, len(ids), 100):
        batch = ids[offset:offset+100]
        docs = client.request('POST', f'/{names[0]}/_mget', {'ids': batch})['docs']
        assert len(docs) == len(batch)
        for doc in docs:
            assert doc['found'] and doc['_source']['original_record'] == selected[doc['_id']]
    report['source_records_recounted'] = count
    report['source_records_compared'] = len(selected)
    report['source_comparison_ids'] = ids
    report['stats'] = client.request('GET', f'/{",".join(names)}/_stats/store,docs,translog,merge')
    (root/'verification.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f'Verified {count:,} source records, context membership total and {len(selected)} original records')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--run-dir', type=Path, default=Path('data/aws-october'))
    parser.add_argument('--stage', choices=['ingest', 'verify', 'documents', 'complete', 'ui'], required=True)
    args = parser.parse_args()
    if sys.flags.optimize:
        parser.error('Do not use Python -O: verification assertions must remain enabled')
    if args.input.name != '2018_10.json.gz' or file_hash(args.input) != SOURCE_SHA:
        parser.error('This experiment accepts only the checksum-pinned complete October archive')
    root = args.run_dir
    root.mkdir(parents=True, exist_ok=True)
    if args.stage == 'verify':
        if (root/'verification.json').exists():
            parser.error('Verification output exists; retain it and use a fresh run directory for another experiment')
        verify(args.config, args.input, root)
        return
    py = sys.executable
    if args.stage == 'ingest':
        command = [py, '-m', 'radiotalk_processing.scripts.ingest', '--config', str(args.config), '--input', str(args.input),
                   '--corpus-id', 'oct2018-v1', '--work-dir', str(root/'builds'), '--bulk-actions', '500']
    else:
        if not (root/'verification.json').exists():
            parser.error('Run the verify stage successfully before benchmarks')
        verified = json.loads((root/'verification.json').read_text())
        api = RadioTalkSearch.from_config(args.config)
        if api.backend.build_hash != verified['build']['build_hash']:
            parser.error('Configured build differs from the verified build')
        api._verify_snapshot()
        if args.stage == 'ui':
            command = [py, '-m', 'radiotalk_processing.scripts.probe_scale_ui', '--config', str(args.config), '--output', str(root/'ui.json')]
        else:
            command = [py, '-m', 'radiotalk_processing.scripts.benchmark_scale', '--config', str(args.config), '--output', str(root/args.stage),
                       '--mode', args.stage, '--runs', '3' if args.stage == 'documents' else '2']
    process_dir = root / (args.stage + '-process')
    try:
        subprocess.run([py, '-m', 'radiotalk_processing.scripts.measure_process', '--output', str(process_dir), '--', *command],
                       check=True)
    except subprocess.CalledProcessError as exc:
        parser.exit(exc.returncode, f'{args.stage} failed. See {process_dir / "stdout.log"} for the child output.\n')


if __name__ == '__main__':
    main()
