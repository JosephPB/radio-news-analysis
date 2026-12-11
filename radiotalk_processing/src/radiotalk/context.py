"""Streaming implementation of parent-contiguous-v1; input must be externally sorted."""
from radiotalk.common import identity, iso_ns, utf16_length


def partition(record):
    return tuple(record[k] for k in ("corpus_id", "source_object_sha256", "callsign", "parent_audio_id"))


def make_window(records, before, after, policy):
    content = "\n".join(r["content"] for r in records)
    first, last = records[0], records[-1]
    members, offset = [], 0
    for r in records:
        length = utf16_length(r["content"])
        members.append({"snippet_id":r["id"], "source_line":r["source_line"], "segment_start_time":r["segment_start_time"],
                        "segment_end_time":r["segment_end_time"], "speaker_id":r.get("speaker_id"),
                        "speaker_scope_id":r.get("speaker_scope_id"), "show_name":r.get("show_name"),
                        "start_offset":offset, "end_offset":offset+length})
        offset += length+1
    result = {k:first[k] for k in ("corpus_id", "build_id", "schema_version", "source_object_sha256", "callsign", "parent_audio_id", "show_name_missing")}
    for key in ("state", "city", "show_name"):
        if key in first:
            result[key] = first[key]
    flags = sorted({flag for r in records for flag in r["quality_flags"]})
    result.update(id=identity({"policy":policy,"partition":partition(first),"members":[r["id"] for r in records]}),
                  content=content, content_sha256=identity(content), has_content=bool(content.strip()),
                  segment_start_time=first["segment_start_time"], segment_end_time=last["segment_end_time"],
                  max_snippet_start_time=last["segment_start_time"], context_policy_id=policy["policy_id"],
                  context_policy_sha256=identity(policy), snippet_ids=[r["id"] for r in records], snippet_count=len(records),
                  speaker_ids=sorted({r["speaker_id"] for r in records if "speaker_id" in r}),
                  speaker_scope_ids=sorted({r["speaker_scope_id"] for r in records if "speaker_scope_id" in r}),
                  audio_chunk_ids=[r["audio_chunk_id"] for r in records if "audio_chunk_id" in r],
                  members=members, break_before=before, break_after=after, quality_flags=flags,
                  incomplete_at_selection_edge=any(r["_sort"]["edge"] for r in records))
    return result


def windows(sorted_records, policy):
    current, before, current_key, units = [], "partition_start", None, 0
    for record in sorted_records:
        key = partition(record)
        info = record["_sort"]
        if not current and key != current_key:
            before = "partition_start"
        blank = not record["content"].strip()
        oversized = info["end"]-info["start"] > policy["max_span_seconds"]*10**9 or utf16_length(record["content"]) > policy["max_content_utf16_units"]
        reason = None
        if current:
            previous = current[-1]
            gap = info["start"]-previous["_sort"]["end"]
            if key != current_key:
                reason = "partition_end"
            elif blank:
                reason = "empty_content"
            elif gap < 0:
                reason = "overlap"
            elif gap > policy["max_gap_seconds"]*10**9:
                reason = "gap"
            elif info["suffix"] != previous["_sort"]["suffix"]+1:
                reason = "suffix_gap"
            elif any(record.get(k) != previous.get(k) for k in policy["break_on_metadata_change"]):
                reason = "metadata"
            elif info["start"]//(86400*10**9) != previous["_sort"]["start"]//(86400*10**9):
                reason = "utc_day"
            elif info["end"]-current[0]["_sort"]["start"] > policy["max_span_seconds"]*10**9:
                reason = "span_cap"
            elif len(current) >= policy["max_members"]:
                reason = "member_cap"
            elif units+1+utf16_length(record["content"]) > policy["max_content_utf16_units"]:
                reason = "text_cap"
        if reason:
            yield make_window(current, before, reason, policy), current
            current, units = [], 0
            before = "partition_start" if reason == "partition_end" else reason
        current_key = key
        units += (1 if current else 0) + utf16_length(record["content"])
        current.append(record)
        if blank or oversized or "malformed_audio_chunk_id" in record["quality_flags"]:
            reason = "empty_content" if blank else "oversize_singleton" if oversized else "malformed_audio_chunk_id"
            if oversized:
                record["quality_flags"].append("oversize_singleton")
            yield make_window(current, before, reason, policy), current
            current, units, before = [], 0, reason
    if current:
        yield make_window(current, before, "partition_end", policy), current
