"""Explicit, resumable-by-stage October-only experiment using existing pipeline.

Never downloads or provisions resources. A completed stage is not rerun silently.
Ingestion retry semantics belong to radiotalk_processing.scripts.ingest, not this orchestration helper."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from radiotalk.analysis import RadioTalkSearch
from radiotalk.common import file_hash
from radiotalk.october_verification import (
    SOURCE_SHA, RECORDS, verify
)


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
            command = [py, '-m', 'radiotalk_processing.experiments.probe_scale_ui', '--config', str(args.config), '--output', str(root/'ui.json')]
        else:
            command = [py, '-m', 'radiotalk_processing.experiments.benchmark_scale', '--config', str(args.config), '--output', str(root/args.stage),
                       '--mode', args.stage, '--runs', '3' if args.stage == 'documents' else '2']
    process_dir = root / (args.stage + '-process')
    try:
        subprocess.run([py, '-m', 'radiotalk_processing.scripts.measure_process', '--output', str(process_dir), '--', *command],
                       check=True)
    except subprocess.CalledProcessError as exc:
        parser.exit(exc.returncode, f'{args.stage} failed. See {process_dir / "stdout.log"} for the child output.\n')


if __name__ == '__main__':
    main()
