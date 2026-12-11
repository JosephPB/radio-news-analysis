"""Retrieve full-Boolean contexts from YAML, then write both chunk matching levels."""
import argparse
import json
from pathlib import Path
from chunking.chunking import BooleanQuery, ChunkConfig
from radiotalk.client import Client
from radiotalk.search import SearchBackend
from radiotalk.query_definitions import definition
from chunking.radio_queries import (
    run_query
)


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
