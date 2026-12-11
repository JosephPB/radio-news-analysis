"""Reproducible offline pilot on the approved RadioTalk development sample.

Uses production source normalization/context construction, then the chunker's
explicit local Boolean dialect. Does not claim an OpenSearch export or six-month
coverage. No downloads, new index, or modification of context policy.
"""
import argparse
from contextlib import ExitStack
import csv
import html
import json
from pathlib import Path
import tempfile

from chunking.chunking import BooleanQuery, TOKENIZER
from chunking.pilot import load_query, run_pilot
from chunking.utils import file_sha256
from radiotalk.common import ROOT, identity, load_json
from radiotalk.context import windows
from radiotalk.ingest import DiskSorter, inputs_for, normalize, raw_records
from radiotalk_processing.scripts.run_context_queries import COLUMNS, CONTEXT_DETAILS


def run(sample, query_paths, output):
    sample, output = Path(sample), Path(output)
    if output.exists():
        raise FileExistsError(output)
    source, = inputs_for([sample])
    if source['layout'] != 'sample' or source['expected_records'] > 250000:
        raise ValueError('This pilot requires a manifest-verified development sample of at most 250,000 records')
    specs = [(Path(p), load_query(p)) for p in query_paths]
    titles = [s['title'] for _, s in specs]
    if not titles or len(set(titles)) != len(titles) or any(t in ('.', '..') or '/' in t or '\\' in t for t in titles):
        raise ValueError('Query titles must be unique folder names')
    queries = [BooleanQuery(s['query']) for _, s in specs]
    policy = load_json(ROOT/'config/context_policy.json')
    build_id = 'offline-chunk-pilot-' + identity([source['input_sha256'], policy])[:16]
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix='sample-chunking-', dir=output.parent) as temp:
        stage = Path(temp)/'result'; stage.mkdir()
        sorter = DiskSorter(Path(temp)/'sort.sqlite')
        try:
            for line, raw, precise in raw_records(source):
                sorter.add(normalize(raw, precise, source, line, 'oct31-dev-v1', build_id))
            print(f'Normalized {sorter.count:,} records; reconstructing contexts', flush=True)
            total_contexts, counts = 0, dict.fromkeys(titles, 0)
            with ExitStack() as stack:
                writers = []
                for path, spec in specs:
                    folder = stage/spec['title']; folder.mkdir()
                    (folder/'query.yaml').write_bytes(path.read_bytes())
                    stream = stack.enter_context((folder/'contexts.csv').open('w', newline='', encoding='utf-8'))
                    writer = csv.writer(stream)
                    writer.writerow(['index', *COLUMNS, 'snippet_count', 'snippet_ids', 'source_lines',
                                     'members_json', 'context_metadata_json'])
                    writers.append(writer)
                for context, members in windows(sorter.records(), policy):
                    total_contexts += 1
                    for (_, spec), query, writer in zip(specs, queries, writers):
                        # Reproduce all-member date eligibility, not just context start.
                        if not all(spec['start_date'] <= m['segment_start_time'][:10] < spec['end_date'] for m in members):
                            continue
                        if not query.matches(context['content']):
                            continue
                        counts[spec['title']] += 1
                        writer.writerow(['offline-no-index', *(context.get(k) for k in COLUMNS), len(members),
                            ' '.join(m['id'] for m in members), ' '.join(str(m['source_line']) for m in members),
                            json.dumps(context['members']), json.dumps({k:context[k] for k in CONTEXT_DETAILS if k in context})])
            summary = {'status': 'complete', 'selection': 'offline local Boolean; NOT OpenSearch search results',
                'tokenizer': TOKENIZER, 'source': source, 'context_policy': policy, 'source_records': sorter.count,
                'context_count': total_contexts, 'matching_contexts': counts, 'pilots': {}}
            summary['preparation_code_sha256'] = {name: file_sha256(ROOT/name) for name in
                ('chuncking/scripts/run_chunking_sample_pilot.py', 'radiotalk_processing/src/radiotalk/ingest.py', 'radiotalk_processing/src/radiotalk/context.py', 'radiotalk_processing/src/radiotalk/common.py')}
            for path, spec in specs:
                folder = stage/spec['title']
                manifest = run_pilot(folder/'contexts.csv', folder/'query.yaml', folder/'chunks')
                summary['pilots'][spec['title']] = manifest['counts']
                print(spec['title'], manifest['counts'], flush=True)
            # Files are published at their final path before extraction in normal
            # use. Here rewrite temporary absolute input paths after atomic move.
            old, new = str(stage.resolve()), str(output.resolve())
            for file in stage.rglob('*'):
                if file.is_file() and file.suffix in ('.json', '.jsonl', '.html'):
                    # Pilot outputs are small subsets of this bounded sample.
                    file.write_text(file.read_text().replace(old, new))
            # Path rewrites change output bytes: refresh each manifest's hashes.
            for _, spec in specs:
                folder = stage/spec['title']/'chunks'
                manifest = json.loads((folder/'manifest.json').read_text())
                manifest['outputs_sha256'] = {p.name:file_sha256(p) for p in sorted(folder.iterdir()) if p.name != 'manifest.json'}
                (folder/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
            (stage/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
            links = ''.join(f'<li><a href="{html.escape(title)}/chunks/review.html">{html.escape(title)}</a>: '
                            f'{counts[title]} contexts, {summary["pilots"][title].get("chunks",0)} chunks</li>' for title in titles)
            (stage/'review.html').write_text('<!doctype html><meta charset="utf-8"><title>Radio chunking pilot</title>'
                '<style>body{font:17px/1.7 system-ui;max-width:900px;margin:40px auto;padding:20px}</style>'
                '<h1>Radio topic extraction pilot</h1><p>October 31 development sample only. '
                'Offline Boolean selection; lexical relevance baseline. Zero matches do not establish absence '
                'over the six-month research period.</p><ul>'+links+'</ul>')
            stage.rename(output)
            return summary
        finally:
            sorter.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sample', type=Path, default=ROOT/'data/dev_sample.jsonl')
    parser.add_argument('--queries', type=Path, nargs='+', required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    run(args.sample, args.queries, args.output_dir)


if __name__ == '__main__':
    main()
