"""Measure one bounded development sample; identifier sets scale with sample size.

This audit intentionally retains per-record lengths and identifiers. Use it on
samples, not the complete corpus. Parsing and sample creation stream any size.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import statistics
from radiotalk.io import iter_records, timestamp, utc_iso


def distribution(values):
    if not values:
        return {}
    values = sorted(values)
    return {"mean": statistics.mean(values), "median": statistics.median(values),
            **{f"p{p}": values[max(0, math.ceil(len(values)*p/100)-1)] for p in (90, 95, 99)},
            "min": values[0], "max": values[-1]}


def analyze(source, max_records=250000):
    fields = defaultdict(lambda: {"present": 0, "null": 0, "types": Counter(), "example": None})
    issues = Counter()
    categorical = {k: Counter() for k in ("studio_or_telephone", "guessed_gender", "signature_length", "mean_word_confidence")}
    examples = []
    unique = {k: set() for k in ("callsign", "city", "state", "show_name", "speaker_id", "audio_chunk_id")}
    chars, words, durations, gaps = [], [], [], []
    signatures = Counter()
    hashes = set()
    chunks = defaultdict(lambda: {"callsigns": set(), "shows": set(), "speakers": set(), "count": 0})
    speaker_chunks = defaultdict(set)
    closed_chunks = set()
    stations_closed = set()
    previous = None
    n = 0
    earliest, latest = float("inf"), float("-inf")
    hours = Counter()
    def malformed(line, message):
        issues["malformed_json_lines"] += 1
    for line_no, r in iter_records(source, on_error=malformed):
        n += 1
        if n <= 6:
            examples.append({"sample_line": line_no, **{k:v for k,v in r.items() if k not in ("content", "signature", "guessed_gender", "studio_or_telephone")}})
        for k in ("studio_or_telephone", "guessed_gender"):
            categorical[k][str(r.get(k))] += 1
        if "mean_word_confidence" in r:
            categorical["mean_word_confidence"][str(r["mean_word_confidence"])] += 1
            issues["confidence_field_with_nonempty_content"] += bool(r.get("content"))
        if isinstance(r.get("signature"), str):
            categorical["signature_length"][len(r["signature"])] += 1
        if n > max_records:
            raise ValueError("Audit sample exceeds --max-records; use a bounded sample")
        for k, value in r.items():
            field = fields[k]
            field["present"] += 1
            field["null"] += value is None
            field["types"][type(value).__name__] += 1
            if field["example"] is None and value is not None:
                field["example"] = value[:100] if isinstance(value, str) else value
        for k in ("content", "callsign", "city", "state", "show_name", "segment_start_time", "segment_end_time", "audio_chunk_id"):
            if k not in r or r[k] is None:
                issues[k + "_missing_or_null"] += 1
        for k in unique:
            if r.get(k) is not None:
                unique[k].add(r[k])
        content = r.get("content")
        if isinstance(content, str):
            c, w = len(content), len(content.split())
            chars.append(c); words.append(w)
            issues["empty_content"] += not content.strip()
            issues["short_content_le_2_words"] += w <= 2
            issues["long_content_gt_200_words"] += w > 200
            issues["content_gt_1000_chars"] += c > 1000
            issues["replacement_character_records"] += "\ufffd" in content
            issues["control_character_records"] += any(ord(ch) < 32 and ch not in "\t\r\n" for ch in content)
            issues["surrogate_character_records"] += any(0xD800 <= ord(ch) <= 0xDFFF for ch in content)
            issues["non_ascii_records"] += not content.isascii()
        digest = hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()).digest()
        issues["duplicate_complete_records_excess"] += digest in hashes
        hashes.add(digest)
        if r.get("signature") is not None:
            signatures[r["signature"]] += 1
        chunk = r.get("audio_chunk_id")
        if chunk is not None:
            info = chunks[chunk]
            info["callsigns"].add(r.get("callsign")); info["shows"].add(r.get("show_name"))
            info["speakers"].add(r.get("speaker_id")); info["count"] += 1
            speaker_chunks[r.get("speaker_id")].add(chunk)
            parts = chunk.split("/")
            issues["chunk_callsign_path_mismatch"] += len(parts) < 2 or parts[1] != r.get("callsign")
        try:
            start, end = timestamp(r.get("segment_start_time")), timestamp(r.get("segment_end_time"))
            earliest, latest = min(earliest, start), max(latest, end)
            durations.append(end-start)
            hours[utc_iso(start)[:13]] += 1
            issues["negative_duration"] += end < start
            issues["zero_duration"] += end == start
            issues["outside_2018_2019"] += not (1514764800 <= start < 1577836800 and 1514764800 <= end < 1577836800)
            if previous:
                prev, prev_start, prev_end = previous
                same = chunk is not None and chunk == prev.get("audio_chunk_id")
                issues["global_start_regressions"] += start < prev_start
                issues["station_transitions"] += r.get("callsign") != prev.get("callsign")
                if same:
                    issues["same_chunk_adjacent_pairs"] += 1
                    issues["same_chunk_start_regressions"] += start < prev_start
                    gap = start-prev_end
                    gaps.append(gap)
                    issues["same_chunk_negative_gap"] += gap < -1e-6
                    issues["same_chunk_zero_gap"] += abs(gap) <= 1e-6
                    issues["same_chunk_positive_gap"] += gap > 1e-6
                else:
                    issues["chunk_transitions"] += 1
                    closed_chunks.add(prev.get("audio_chunk_id"))
                    issues["chunk_reentry_after_other_chunk"] += chunk in closed_chunks
                if r.get("callsign") != prev.get("callsign"):
                    stations_closed.add(prev.get("callsign"))
                    issues["station_reentry_after_other_station"] += r.get("callsign") in stations_closed
            previous = (r, start, end)
        except (ValueError, OverflowError, OSError):
            issues["invalid_timestamp_records"] += 1
            previous = None
    for k, field in fields.items():
        field["missing"] = n - field.pop("present")
        field["missing_pct"] = 100*field["missing"]/n if n else 0
        field["null_pct"] = 100*field["null"]/n if n else 0
    issues["duplicate_signature_values"] = sum(v > 1 for v in signatures.values())
    issues["duplicate_signature_excess_records"] = sum(v-1 for v in signatures.values())
    issues["chunks_multiple_callsigns"] = sum(len(c["callsigns"]) > 1 for c in chunks.values())
    issues["chunks_multiple_show_values_including_null"] = sum(len(c["shows"]) > 1 for c in chunks.values())
    issues["chunks_multiple_speakers"] = sum(len(c["speakers"]) > 1 for c in chunks.values())
    issues["speaker_labels_reused_across_chunks"] = sum(len(v)>1 for v in speaker_chunks.values())
    return {"records": n, "categorical": categorical, "context_examples": examples, "schema": dict(fields), "issues": dict(issues),
            "unique": {k: len(v) for k,v in unique.items()},
            "values": {k: sorted(v) for k,v in unique.items() if k in ("speaker_id", "state")},
            "characters": distribution(chars), "words_whitespace_split": distribution(words),
            "duration_seconds": distribution(durations), "same_chunk_gap_seconds": distribution(gaps),
            "records_per_chunk": distribution([v["count"] for v in chunks.values()]),
            "earliest_start_utc": utc_iso(earliest) if math.isfinite(earliest) else None,
            "latest_end_utc": utc_iso(latest) if math.isfinite(latest) else None, "hourly_start_counts": dict(sorted(hours.items())),
            "method": "Nearest-rank percentiles; duplicate excess excludes first; null signatures excluded; sample only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-records", type=int, default=250000)
    args = parser.parse_args()
    result = analyze(args.input, args.max_records)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("schema", "values")}, indent=2))


if __name__ == "__main__":
    main()
