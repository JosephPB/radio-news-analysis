"""Retrieve full-Boolean contexts from YAML, then write both chunk matching levels."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile

from chunking.chunking import BooleanQuery, ChunkConfig
from chunking.pilot import run_pilot
from chunking.utils import export_selected_contexts, file_sha256
from radiotalk.query_definitions import definition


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
