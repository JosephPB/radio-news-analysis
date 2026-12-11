"""Retrieve full-Boolean contexts from YAML, then write both chunk matching levels."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import tempfile

from chunking.chunking import BooleanQuery, ChunkConfig
from chunking.pilot import run_pilot
from chunking.utils import export_selected_contexts, file_sha256
from radiotalk.client import Client
from radiotalk.search import SearchBackend
from radiotalk_processing.scripts.run_context_queries import definition


def run_query(backend, raw, spec, output_dir, *, chunk_config=None, semantic=None, review_limit=100):
    """Publish an event folder only after retrieval and both chunk outputs succeed."""
    # Validate raw YAML and local chunk dialect before spending time on retrieval.
    if definition(raw) != spec:
        raise ValueError('YAML bytes do not match the query definition')
    BooleanQuery(spec['query'])
    config = replace(chunk_config or ChunkConfig(), matching_level='flattened_boolean', require_chunk_query=False)
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    target = root/spec['title']
    if target.exists():
        raise FileExistsError(f'Refusing to overwrite {target}')
    with tempfile.TemporaryDirectory(prefix='.chunk-query-', dir=root) as tmp:
        stage = Path(tmp)/'event'
        receipt = export_selected_contexts(backend, raw, spec, stage)
        result = run_pilot(stage/'contexts.csv', stage/'query.yaml', stage/'chunks',
            config=config, semantic=semantic, review_limit=review_limit,
            retrieval_manifest=stage/'retrieval_manifest.json', both_levels=True, relative_paths=True)
        manifest = {'status': 'complete', 'schema': 'radiotalk-query-chunks-v1',
            'definition': spec, 'retrieval_id': receipt['retrieval_id'], 'chunk_run_id': result['run_id'],
            'counts': result['counts'], 'runner_code_sha256': file_sha256(__file__),
            'outputs_sha256': {str(p.relative_to(stage)): file_sha256(p)
                               for p in sorted(stage.rglob('*')) if p.is_file()},
            'notes': ['OpenSearch selects parent contexts; local parent truth is diagnostic only.',
                      'Chunk full/flattened flags use the named local tokenizer.',
                      'Both CSVs share chunk IDs; full is a subset, not an additional population.']}
        (stage/'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+'\n')
        stage.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path, help='Existing four-field event YAML files')
    parser.add_argument('--config', type=Path, default=Path('.local/ec2/october-march.json'), help='OpenSearch profile')
    parser.add_argument('--output-dir', type=Path, default=Path('analysis-output/chunked-queries'))
    parser.add_argument('--chunk-config', type=Path, help='ChunkConfig JSON; always outputs both matching levels')
    parser.add_argument('--semantic-config', type=Path, help='Optional pinned MiniLM configuration')
    parser.add_argument('--review-limit', type=int, default=100)
    args = parser.parse_args()
    if args.review_limit < 0:
        parser.error('--review-limit must be nonnegative')
    config = ChunkConfig(**json.loads(args.chunk_config.read_text())) if args.chunk_config else ChunkConfig()
    semantic = json.loads(args.semantic_config.read_text()) if args.semantic_config else None
    queries = [(path, path.read_bytes()) for path in args.files]
    queries = [(path, raw, definition(raw)) for path, raw in queries]
    titles = [spec['title'] for _, _, spec in queries]
    if len(set(titles)) != len(titles):
        raise ValueError('Query titles must be unique')
    for _, _, spec in queries:
        BooleanQuery(spec['query'])
        if (args.output_dir/spec['title']).exists():
            raise FileExistsError(args.output_dir/spec['title'])
    backend = SearchBackend(Client.from_path(args.config))
    for path, raw, spec in queries:
        print(f'Retrieving and chunking {path}', flush=True)
        target = run_query(backend, raw, spec, args.output_dir, chunk_config=config,
                           semantic=semantic, review_limit=args.review_limit)
        print(f'Saved {target}', flush=True)


if __name__ == '__main__':
    main()
