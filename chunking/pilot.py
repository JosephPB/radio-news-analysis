"""Stream RadioTalk exports into auditable chunks and a bounded HTML review."""
import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict
import html
import importlib.metadata
import json
from pathlib import Path
import platform
import os
import tempfile
from dataclasses import replace

from .chunking import BooleanQuery, ChunkConfig, METHOD, TOKENIZER, chunk_text
from .utils import (CHUNK_CSV_COLUMNS, chunk_csv_row, chunk_provenance, digest, file_sha256,
                    read_analysis_json, read_contexts_csv, verify_retrieval_export)


def load_query(path):
    import yaml
    raw = Path(path).read_text(encoding="utf-8")
    node = yaml.compose(raw, Loader=yaml.SafeLoader)
    if not isinstance(node, yaml.MappingNode):
        raise ValueError("Query file must be a mapping")
    keys = [k.value for k, _ in node.value]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate query fields")
    spec = yaml.safe_load(raw)
    if not isinstance(spec.get("query"), str):
        raise ValueError("Query file requires a string query")
    # Preserve the original four-field event definition verbatim in the manifest.
    # Dates describe upstream selection; this stage does not repeat date retrieval.
    return spec


ROLE_LABELS = {'lexical': 'Keyword / phrase', 'semantic': 'Semantic relevance',
               'both': 'Keyword + semantic', 'gap_bridge': 'Bridging context',
               'surrounding_context': 'Surrounding context'}


def highlighted_units(text, chunk, *, full_context=False):
    """Render exact source slices; colour retention reasons, never rewrite text."""
    start, end = (0, len(text)) if full_context else (chunk['start'], chunk['end'])
    pieces, cursor = [], start
    for unit in chunk['unit_annotations']:
        a, b = unit['start'], unit['end']
        if not cursor <= a < b <= end:
            raise ValueError('Invalid annotation offsets for review')
        pieces.append(html.escape(text[cursor:a]))
        role = unit['role']
        label = ROLE_LABELS[role]
        details = [label, f'source offsets [{a}, {b})']
        if unit['positive_atoms']: details.append('matches: ' + ', '.join(unit['positive_atoms']))
        if unit['similarity'] is not None: details.append(f'similarity: {unit["similarity"]:.3f}')
        title = html.escape(' · '.join(details), quote=True)
        pieces.append(f'<span class="retention {role}" data-role="{role}" title="{title}">{html.escape(text[a:b])}</span>')
        cursor = b
    pieces.append(html.escape(text[cursor:end]))
    return ''.join(pieces)


def review_card(record, chunk, provenance):
    text = record["text"]
    a, b = chunk["start"], chunk["end"]
    highlighted = highlighted_units(text, chunk, full_context=True)
    label = (f'Full Boolean: {"yes" if chunk["full_boolean_match"] else "no"} · '
             f'Flattened Boolean: {"yes" if chunk["flattened_boolean_match"] else "no"}')
    station = record["source"].get("callsign", "")
    return (f'<article><h2>{html.escape(str(station))} · {html.escape(label)}</h2>'
            f'<p class="chunk">{highlighted_units(text, chunk)}</p>'
            f'<p>{chunk["token_count"]} tokens · source offsets [{a}, {b}) · '
            f'{html.escape(provenance["provenance_precision"])}</p>'
            f'<p class="boundaries">Starts: {html.escape(chunk["start_boundary_reason"])} · '
            f'Ends: {html.escape(chunk["end_boundary_reason"])}</p>'
            f'<details><summary>Unit retention reasons and scores</summary><pre>{html.escape(json.dumps(chunk["unit_annotations"], ensure_ascii=False, indent=2))}</pre></details>'
            f'<details><summary>Original context and provenance</summary><pre>{highlighted}</pre>'
            f'<pre>{html.escape(json.dumps(provenance, ensure_ascii=False, indent=2))}</pre></details></article>')


def run_pilot(input_path, query_file, output_dir, *, config=None, semantic=None, review_limit=100,
              retrieval_manifest=None, both_levels=False, relative_paths=False):
    config = config or ChunkConfig()
    if type(review_limit) is not int or review_limit < 0:
        raise ValueError("review_limit must be nonnegative")
    input_path, query_file, output_dir = map(Path, (input_path, query_file, output_dir))
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite {output_dir}")
    definition = load_query(query_file)
    query = BooleanQuery(definition["query"])
    receipt = None
    if retrieval_manifest is not None:
        if input_path.suffix.lower() != '.csv':
            raise ValueError('Upstream selection requires a context CSV export')
        receipt = verify_retrieval_export(input_path, query_file, retrieval_manifest, definition)
    if both_levels and config.effective_matching_level != 'flattened_boolean':
        raise ValueError('Both-level output requires flattened candidate acceptance')
    input_reference = os.path.relpath(input_path.resolve(), output_dir.resolve()) if relative_paths else str(input_path.resolve())
    query_reference = os.path.relpath(query_file.resolve(), output_dir.resolve()) if relative_paths else str(query_file.resolve())
    scorer = None
    if semantic:
        from .semantic import minilm_scorer
        scorer = minilm_scorer(**semantic)
    package = Path(__file__).parent
    code = {name: file_sha256(package / name) for name in
            ("chunking.py", "utils.py", "pilot.py", "semantic.py")}
    versions = {}
    for name in ("PyYAML", "sentence-transformers", "torch", "transformers", "numpy"):
        try: versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError: pass
    settings = {"method": METHOD, "tokenizer": TOKENIZER, "config": asdict(config),
                "matching_level": config.effective_matching_level,
                "parent_selection_authority": "OpenSearch" if receipt else "local",
                "retrieval": receipt,
                "semantic": semantic, "code_sha256": code, "python": platform.python_version(),
                "dependencies": versions, "input_sha256": file_sha256(input_path),
                "query_file_sha256": file_sha256(query_file), "definition": definition}
    run_id = digest(settings)
    reader = read_analysis_json if input_path.suffix.lower() == ".json" else read_contexts_csv
    counts = Counter({key: 0 for key in ("input_contexts", "chunks", "locally_matching_chunks",
                     "topic_fragment_chunks", "full_boolean_chunks", "flattened_boolean_chunks",
                     "rejected_chunks", "no_chunks_at_matching_level",
                     "parent_query_mismatch", "local_parent_disagreements", "no_relevant_units", "extracted")})
    cards = []
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="chunk-pilot-", dir=output_dir.parent) as temp:
        stage = Path(temp) / "result"
        stage.mkdir()
        import csv
        with ExitStack() as stack, (stage / "chunks.jsonl").open("w", encoding="utf-8") as chunks_file, \
             (stage / "contexts.jsonl").open("w", encoding="utf-8") as contexts_file, \
             (stage / ("chunks_flattened_boolean.csv" if both_levels else "chunks.csv")).open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CHUNK_CSV_COLUMNS)
            writer.writeheader()
            strict_writer = None
            if both_levels:
                strict_file = stack.enter_context((stage/'chunks_full_boolean.csv').open('w', newline='', encoding='utf-8'))
                strict_writer = csv.DictWriter(strict_file, fieldnames=CHUNK_CSV_COLUMNS)
                strict_writer.writeheader()
            for record in reader(input_path):
                record['input_file'] = input_reference
                extraction = chunk_text(record["text"], query, config, relevance_scorer=scorer,
                                        parent_selected=receipt is not None)
                counts["input_contexts"] += 1
                if receipt and not extraction['parent_query_matches']:
                    counts['local_parent_disagreements'] += 1
                counts[extraction["status"]] += 1
                counts["rejected_chunks"] += len(extraction["rejected_chunks"])
                counts[record["provenance_precision"]] += 1
                counts[record["export_kind"]] += 1
                contexts_file.write(json.dumps({"run_id": run_id, "record": record, "extraction": extraction},
                                               ensure_ascii=False, allow_nan=False) + "\n")
                for chunk in extraction["chunks"]:
                    provenance = chunk_provenance(record, chunk)
                    chunk_id = digest([run_id, record["id"], provenance["source_text_sha256"], chunk["start"], chunk["end"]])
                    result = {"chunk_id": chunk_id, "run_id": run_id,
                              "retrieval_id": receipt['retrieval_id'] if receipt else None,
                              **chunk, "provenance": provenance}
                    chunks_file.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n")
                    row = chunk_csv_row(record, chunk, provenance, chunk_id, run_id, result['retrieval_id'])
                    writer.writerow(row)
                    if strict_writer is not None and chunk['full_boolean_match']:
                        strict_writer.writerow(row)
                    counts["chunks"] += 1
                    counts["full_boolean_chunks"] += chunk["full_boolean_match"]
                    counts["flattened_boolean_chunks"] += chunk["flattened_boolean_match"]
                    counts["locally_matching_chunks" if chunk["query_matches"] else "topic_fragment_chunks"] += 1
                    if len(cards) < review_limit:
                        cards.append(review_card(record, chunk, provenance))
        # Fail rather than publish a result against files modified during streaming.
        if file_sha256(input_path) != settings["input_sha256"] or file_sha256(query_file) != settings["query_file_sha256"]:
            raise ValueError("Input or query file changed during extraction")
        if receipt:
            if counts['input_contexts'] != receipt['row_count']:
                raise ValueError('Processed row count differs from upstream selection')
            if verify_retrieval_export(input_path, query_file, retrieval_manifest, definition) != receipt:
                raise ValueError('Retrieval manifest changed during extraction')
        manifest = {"status": "complete", "run_id": run_id, **settings,
            "input_file": input_reference, "query_file": query_reference,
            "path_base": "output_directory" if relative_paths else "absolute",
            "output_matching_levels": ["flattened_boolean", "full_boolean"] if both_levels else [config.effective_matching_level],
            "counts": dict(counts), "reviewed_preview_count": len(cards),
            "review_selection": "first N chunks in input order; not representative sampling",
            "offset_unit": "half-open Unicode code points; member original offsets are UTF-16",
            "notes": ["Dates in the query file describe upstream selection, not a new date filter.",
                      "Local tokenizer is not certified equivalent to OpenSearch/Lucene.",
                      "Chunks are topical passages, not occurrence counts or independent broadcasts.",
                      "No fixed length target; no punctuation restoration; no text rewriting."]}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        (stage / "query.yaml").write_bytes(query_file.read_bytes())
        heading = html.escape(str(definition.get("title", "Radio pilot")))
        page = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>' + heading + '</title>'
            '<style>body{font:16px/1.6 system-ui;max-width:1000px;margin:40px auto;padding:0 24px;color:#182632;background:#f5f7f8}'
            'article{background:white;border:1px solid #ccd5dc;border-radius:10px;padding:20px;margin:20px 0}'
            'h2{font-size:17px}.chunk{font-size:19px;white-space:pre-wrap}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}'
            '.retention{border-radius:3px;padding:1px 0}.lexical{background:#c9eed8;color:#123e26}'
            '.semantic{background:#d6e8ff;color:#183b63}.both{background:#e8d8fa;color:#47256b}'
            '.gap_bridge{background:#ffe5a0;color:#583b00}.surrounding_context{background:#e5e9ed;color:#35414c}'
            '.legend{display:flex;flex-wrap:wrap;gap:8px}.legend span{padding:4px 8px;border-radius:4px}'
            '.boundaries{font-size:13px;color:#526373}summary{cursor:pointer}</style>'
            f'<h1>{heading}</h1><p>Topic-coherent extraction pilot · {"semantic + lexical" if semantic else "lexical Boolean baseline"}</p>'
            f'<p>Chunk matching level: {html.escape(config.effective_matching_level)}. '
            f'Parent selection authority: {"OpenSearch (verified export)" if receipt else "local full Boolean"}.</p>'
            f'<pre>{html.escape(definition["query"])}</pre>'
            f'<p>{counts["input_contexts"]} input contexts; {counts["chunks"]} chunks. '
            f'Showing the first {len(cards)} chunks. Source context is preserved below each passage.</p>'
            '<p>Lengths emerge from relevance and continuity. Local Boolean truth is shown separately. '
            'Snippet times are not word-level timing. This preview is not a representative sample.</p>'
            '<div class="legend" aria-label="Retention reason colour key">' +
            ''.join(f'<span class="{role}">{label}</span>' for role,label in ROLE_LABELS.items()) + '</div>'
            '<p>Colour describes why a unit was retained, not a human judgement of relevance. '
            'Hover over coloured text for matches, scores and source offsets. Uncoloured original text was not retained.</p>'
            + ''.join(cards) + '</html>')
        (stage / "review.html").write_text(page, encoding="utf-8")
        # Include hashes of outputs in the manifest (excluding the manifest itself).
        manifest["outputs_sha256"] = {p.name: file_sha256(p) for p in sorted(stage.iterdir()) if p.name != "manifest.json"}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        stage.rename(output_dir)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--query-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, help="JSON with ChunkConfig fields")
    parser.add_argument("--semantic-config", type=Path, help="JSON: topic_words, pinned revision, optional model_name")
    parser.add_argument("--review-limit", type=int, default=100)
    parser.add_argument("--matching-level", choices=("full_boolean", "flattened_boolean"),
                        help="Chunk acceptance level; overrides config and legacy require_chunk_query")
    parser.add_argument('--retrieval-manifest', type=Path, help='Use verified OpenSearch parent selection')
    parser.add_argument('--both-levels', action='store_true', help='Write both chunk CSVs in one pass')
    args = parser.parse_args()
    config = ChunkConfig(**json.loads(args.config.read_text())) if args.config else ChunkConfig()
    if args.matching_level:
        config = replace(config, matching_level=args.matching_level, require_chunk_query=False)
    semantic = json.loads(args.semantic_config.read_text()) if args.semantic_config else None
    manifest = run_pilot(args.input, args.query_file, args.output_dir, config=config,
                         semantic=semantic, review_limit=args.review_limit,
                         retrieval_manifest=args.retrieval_manifest, both_levels=args.both_levels)
    print(json.dumps({"output": str(args.output_dir), "counts": manifest["counts"]}, indent=2))


if __name__ == "__main__":
    main()
