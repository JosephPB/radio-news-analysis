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
            "chunk_time_start": min(m["segment_start_time"] for m in overlaps) if overlaps else None,
            "chunk_time_end": max(m["segment_end_time"] for m in overlaps) if overlaps else None,
            "source_metadata": {k: v for k, v in record["source"].items() if k != "content"}}
