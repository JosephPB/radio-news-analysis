"""RadioTalk adapters. The extraction core has no dependency on this module."""
import csv
import hashlib
import json
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def utf16_to_python(text, offset):
    if type(offset) is not int or offset < 0:
        raise ValueError("Invalid UTF-16 offset")
    raw = text.encode("utf-16-le")
    if offset * 2 > len(raw):
        raise ValueError("UTF-16 offset exceeds source text")
    try:
        return len(raw[:offset * 2].decode("utf-16-le"))
    except UnicodeDecodeError as exc:
        raise ValueError("UTF-16 offset splits a surrogate pair") from exc


def timestamp_ns(value):
    """Use RadioTalk's timezone-aware parser without losing nanosecond precision."""
    from radiotalk.common import parse_time
    if not isinstance(value, str):
        raise ValueError('Member timestamps must be timezone-aware ISO strings')
    return parse_time(value)


def normalize_context(source, *, origin, row_number=None, export_kind="contexts_csv"):
    """Keep every supplied field; validate optional exact member provenance.

    Old CSVs lack per-member offsets/times: keep context-level provenance and
    explicitly decline to invent precise member attribution from newline splits.
    """
    source = dict(source)
    if source.get("context_metadata_json"):
        metadata = json.loads(source["context_metadata_json"])
        if not isinstance(metadata, dict):
            raise ValueError("context_metadata_json must be an object")
        source["context_metadata"] = metadata
    for key in ("id", "content", "source_object_sha256"):
        if not isinstance(source.get(key), str) or (key != "content" and not source[key]):
            raise ValueError(f"Missing/invalid {key} in {origin}, record {row_number}")
    ids = source.get("snippet_ids")
    if ids is None and source.get("snippet_ids_json"):
        ids = json.loads(source["snippet_ids_json"])
    if isinstance(ids, str):
        ids = ids.split()
    if ids is None and source.get("scope") == "snippets":
        ids = [source["id"]]
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("Expected unique ordered snippet IDs")
    if source.get("snippet_count") not in (None, "") and int(source["snippet_count"]) != len(ids):
        raise ValueError("Snippet count differs from ordered IDs")
    lines = source.get("source_lines")
    if isinstance(lines, str):
        lines = [int(x) for x in lines.split()]
    if lines is not None and (len(lines) != len(ids) or any(type(x) is not int or x < 1 for x in lines)):
        raise ValueError("Source lines must align with snippet IDs")
    members = source.get("members")
    if members is None and source.get("members_json"):
        members = json.loads(source["members_json"])
    exact = []
    if members is not None:
        if not isinstance(members, list) or [m.get("snippet_id") for m in members] != ids:
            raise ValueError("Member ordering differs from snippet IDs")
        previous = 0
        for i, member in enumerate(members):
            for key in ("source_line", "start_offset", "end_offset", "segment_start_time", "segment_end_time"):
                if key not in member:
                    raise ValueError(f"Member lacks {key}; enriched exports require complete provenance")
            if type(member['source_line']) is not int or member['source_line'] < 1:
                raise ValueError("Invalid member source line")
            if timestamp_ns(member['segment_end_time']) < timestamp_ns(member['segment_start_time']):
                raise ValueError('Member end timestamp precedes start')
            if lines is not None and member["source_line"] != lines[i]:
                raise ValueError("Member source line differs from CSV")
            start = utf16_to_python(source["content"], member["start_offset"])
            end = utf16_to_python(source["content"], member["end_offset"])
            if not previous <= start <= end or source["content"][previous:start].strip():
                raise ValueError("Member offsets overlap or omit text")
            exact.append({**member, "python_start": start, "python_end": end})
            previous = end
        if source["content"][previous:].strip():
            raise ValueError("Member offsets omit trailing text")
    return {"id": source["id"], "text": source["content"], "source": source,
            "snippet_ids": ids, "members": exact,
            "provenance_precision": "member_offsets" if exact else "context_only",
            "export_kind": export_kind, "input_file": str(Path(origin).resolve()),
            "input_record": row_number}


def read_contexts_csv(path):
    """Stream batch contexts.csv or UI excerpt CSV; never parse rendered highlights."""
    csv.field_size_limit(32 * 1024 * 1024)
    with open(path, newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Missing or duplicate CSV headers")
        kind = "ui_excerpt_csv_subset" if "scope" in reader.fieldnames else "contexts_csv"
        for number, row in enumerate(reader, 1):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"Malformed CSV record {number}")
            yield normalize_context(row, origin=path, row_number=number, export_kind=kind)


def read_analysis_json(path, scope="context"):
    """Read the bounded excerpt portion of RadioTalkSearch's JSON result.

    Complete aggregate counts do not make these excerpts exhaustive. Neighboring
    display-only snippets are intentionally not promoted into selected input.
    """
    with open(path, encoding="utf-8") as stream:
        result = json.load(stream)
    if result.get("status") != "complete":
        raise ValueError("Analysis result is not complete")
    population = result["documents"][scope]
    for number, hit in enumerate(population["excerpts"], 1):
        source = {**hit["_source"], "index": hit["_index"], "scope": scope,
                  "analysis_provenance": result["provenance"],
                  "matching_document_count": population["matching_document_count"]}
        yield normalize_context(source, origin=path, row_number=number,
                                export_kind="analysis_json_excerpt_subset")


def chunk_provenance(record, chunk):
    """Attribute exact text overlaps, with snippet-level time resolution only."""
    start, end = chunk["start"], chunk["end"]
    overlaps = []
    for member in record["members"]:
        a, b = max(start, member["python_start"]), min(end, member["python_end"])
        if a >= b:
            continue
        prefix = record["text"][member["python_start"]:a]
        local_text = record["text"][a:b]
        overlaps.append({**member, "overlap_start": a, "overlap_end": b,
                         "snippet_local_start": a - member["python_start"],
                         "snippet_local_end": b - member["python_start"],
                         "snippet_local_start_utf16": len(prefix.encode("utf-16-le")) // 2,
                         "snippet_local_end_utf16": len((prefix + local_text).encode("utf-16-le")) // 2})
    return {"source_id": record["id"], "source_text_sha256": hashlib.sha256(record["text"].encode()).hexdigest(),
            "input_file": record["input_file"], "input_record": record["input_record"],
            "export_kind": record["export_kind"], "provenance_precision": record["provenance_precision"],
            "context_snippet_ids": record["snippet_ids"],
            "chunk_snippet_ids": [m["snippet_id"] for m in overlaps] if overlaps else None,
            "member_overlaps": overlaps,
            "time_resolution": "overlapping_snippet_envelope_not_word_timing" if overlaps else "context_only",
            "chunk_time_start": min((m["segment_start_time"] for m in overlaps), key=timestamp_ns) if overlaps else None,
            "chunk_time_end": max((m["segment_end_time"] for m in overlaps), key=timestamp_ns) if overlaps else None,
            "source_metadata": {k: v for k, v in record["source"].items() if k != "content"}}


def verify_context_snapshot(backend):
    """Check that the already-pinned context indexes remain immutable and identical."""
    for index in backend.indexes['context'].split(','):
        expected = backend.index_uuids[index] if hasattr(backend, 'corpus_ids') else backend.index_uuids['context']
        settings = backend.client.request('GET', f'/{index}/_settings')[index]['settings']['index']
        if settings['uuid'] != expected or str(settings.get('blocks', {}).get('write')).lower() != 'true':
            raise RuntimeError('Context snapshot changed; retrieval is incomplete')


def export_selected_contexts(backend, raw_query, spec, folder):
    """Stream one complete pinned OpenSearch query into an enriched CSV + receipt.

    Call in a staging directory. SearchBackend.pages enforces exact PIT enumeration
    and rejects timeout/shard/partial results. No local text selection is performed.
    """
    from datetime import datetime, timezone
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    csv_path = folder / 'contexts.csv'
    receipt_path = folder / 'retrieval_manifest.json'
    if any((folder / name).exists() for name in ('contexts.csv', 'query.yaml', 'retrieval_manifest.json')):
        raise FileExistsError('Refusing to overwrite retrieval artifacts')
    verify_context_snapshot(backend)
    started = datetime.now(timezone.utc).isoformat()
    dsl = backend.query_body(spec['query'], 'context', start=spec['start_date']+'T00:00:00Z',
                             end=spec['end_date']+'T00:00:00Z')
    snapshot = {'indexes': backend.indexes, 'index_uuids': backend.index_uuids,
                'build_hash': backend.build_hash, 'corpus_id': backend.corpus_id,
                'engine_version': backend.version['number'], 'lucene_version': backend.version['lucene_version'],
                'indexed_metadata': backend.meta['context'], 'query_policy': backend.policy,
                'execution_code_hash': backend.execution_code_hash}
    columns = ('id', 'callsign', 'state', 'city', 'show_name', 'parent_audio_id',
               'source_object_sha256', 'segment_start_time', 'segment_end_time', 'content')
    rows = 0
    with csv_path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['index', *columns, 'snippet_count', 'snippet_ids', 'source_lines',
                         'members_json', 'context_metadata_json'])
        with backend.pages('context', dsl) as pages:
            for page in pages:
                for hit in page:
                    if hit['_index'] not in backend.indexes['context'].split(','):
                        raise ValueError('Hit came from an unpinned index')
                    source = hit['_source']
                    if hit['_id'] != source['id']:
                        raise ValueError('Hit ID differs from source ID')
                    normalized = normalize_context(source, origin=csv_path, row_number=rows+1)
                    if normalized['provenance_precision'] != 'member_offsets':
                        raise ValueError('Retrieved contexts require member offsets and timestamps')
                    members = source['members']
                    writer.writerow([hit['_index'], *(source.get(k) for k in columns), len(members),
                        ' '.join(source['snippet_ids']), ' '.join(str(m['source_line']) for m in members),
                        json.dumps(members, ensure_ascii=False),
                        json.dumps({k:v for k,v in source.items() if k not in ('content','members')}, ensure_ascii=False)])
                    rows += 1
    verify_context_snapshot(backend)
    (folder/'query.yaml').write_bytes(raw_query)
    manifest = {'schema': 'radiotalk-context-retrieval-v1', 'status': 'complete',
                'selection_authority': 'OpenSearch', 'scope': 'context', 'definition': spec,
                'query_dsl': dsl, 'snapshot': snapshot, 'row_count': rows,
                'contexts_sha256': file_sha256(csv_path), 'query_sha256': file_sha256(folder/'query.yaml'),
                'started_at': started, 'completed_at': datetime.now(timezone.utc).isoformat(),
                'enumeration': 'SearchBackend exact PIT population; exhausted without partial results',
                'export_code_sha256': file_sha256(__file__)}
    manifest['retrieval_id'] = digest(manifest)
    receipt_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    return manifest


def verify_retrieval_export(input_path, query_path, manifest_path, definition):
    """Verify integrity/binding of a completed export; not a cryptographic signature."""
    with open(manifest_path, encoding='utf-8') as stream:
        receipt = json.load(stream)
    if (receipt.get('schema') != 'radiotalk-context-retrieval-v1' or receipt.get('status') != 'complete'
            or receipt.get('selection_authority') != 'OpenSearch' or receipt.get('scope') != 'context'):
        raise ValueError('Expected a complete OpenSearch context retrieval manifest')
    if receipt.get('retrieval_id') != digest({k:v for k,v in receipt.items() if k != 'retrieval_id'}):
        raise ValueError('Retrieval manifest integrity check failed')
    if receipt.get('definition') != definition or receipt.get('query_sha256') != file_sha256(query_path):
        raise ValueError('Query does not match upstream selection')
    if receipt.get('contexts_sha256') != file_sha256(input_path):
        raise ValueError('Context CSV differs from upstream selection')
    if type(receipt.get('row_count')) is not int or receipt['row_count'] < 0:
        raise ValueError('Invalid upstream row count')
    if not receipt.get('snapshot', {}).get('indexes', {}).get('context'):
        raise ValueError('Missing upstream snapshot identity')
    return receipt


def chunk_csv_row(record, chunk, provenance, chunk_id, run_id, retrieval_id=None):
    """Inspection CSV with directly usable provenance; JSON fields retain structure."""
    source = record['source']
    metadata = source.get('context_metadata', {})
    return {'chunk_id': chunk_id, 'run_id': run_id, 'retrieval_id': retrieval_id,
            'source_id': record['id'], 'index': source.get('index'),
            **{k: source.get(k) for k in ('callsign','state','city','show_name','parent_audio_id','source_object_sha256')},
            **{k: chunk[k] for k in ('start','end','query_matches','full_boolean_match',
                                     'flattened_boolean_match','token_count','text',
                                     'start_boundary_reason','end_boundary_reason')},
            'context_break_before': source.get('break_before', metadata.get('break_before')),
            'context_break_after': source.get('break_after', metadata.get('break_after')),
            'incomplete_at_selection_edge': source.get('incomplete_at_selection_edge', metadata.get('incomplete_at_selection_edge')),
            'unit_annotations_json': json.dumps(chunk['unit_annotations'], ensure_ascii=False),
            **{k: provenance[k] for k in ('provenance_precision','source_text_sha256','chunk_time_start','chunk_time_end','time_resolution')},
            'context_snippet_ids_json': json.dumps(provenance['context_snippet_ids']),
            'chunk_snippet_ids_json': json.dumps(provenance['chunk_snippet_ids']),
            'member_overlaps_json': json.dumps(provenance['member_overlaps'], ensure_ascii=False),
            'evidence_json': json.dumps(chunk['evidence'], ensure_ascii=False),
            'source_metadata_json': json.dumps(provenance['source_metadata'], ensure_ascii=False)}


CHUNK_CSV_COLUMNS = ('chunk_id','run_id','retrieval_id','source_id','index','callsign','state','city',
    'show_name','parent_audio_id','source_object_sha256','start','end','query_matches',
    'full_boolean_match','flattened_boolean_match','token_count','text','provenance_precision',
    'source_text_sha256','chunk_time_start','chunk_time_end','time_resolution',
    'context_snippet_ids_json','chunk_snippet_ids_json','member_overlaps_json','evidence_json','source_metadata_json',
    'unit_annotations_json','start_boundary_reason','end_boundary_reason',
    'context_break_before','context_break_after','incomplete_at_selection_edge')
