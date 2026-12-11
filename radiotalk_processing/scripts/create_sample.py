"""Select every source record whose start is in [start, end), scanning to EOF."""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from radiotalk.io import iter_records, timestamp, utc_iso


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def create_sample(source, output, start, end, *, overwrite=False):
    source, output = Path(source), Path(output)
    start, end = timestamp(start), timestamp(end)
    if start >= end:
        raise ValueError("start must be before end")
    if output.suffix != ".jsonl":
        raise ValueError("Output must have .jsonl suffix (uncompressed JSONL)")
    if source.resolve() == output.resolve():
        raise ValueError("Source and output must differ")
    manifest = output.with_suffix(output.suffix + ".manifest.json")
    provenance = output.with_suffix(output.suffix + ".lines.txt")
    targets = [output, manifest, provenance]
    if not overwrite and any(p.exists() for p in targets):
        raise FileExistsError("Output or sidecar exists; use --overwrite intentionally")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = []
    for target in targets:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=target.name + ".", suffix=".part", delete=False) as handle:
            temp.append(Path(handle.name))
    count = scanned = 0
    try:
        with temp[0].open("w", encoding="utf-8") as out, temp[2].open("w") as lines:
            for line_no, record in iter_records(source):
                scanned += 1
                try:
                    t = timestamp(record.get("segment_start_time"))
                except (ValueError, OverflowError, OSError) as exc:
                    raise ValueError(f"Invalid/missing start timestamp at source line {line_no}") from exc
                if start <= t < end:
                    out.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                    lines.write(str(line_no) + "\n")
                    count += 1
        metadata = {
            "source": str(source), "source_sha256": sha256(source),
            "source_bytes": source.stat().st_size, "source_records_scanned": scanned,
            "start_inclusive_utc": utc_iso(start), "end_exclusive_utc": utc_iso(end),
            "records": count, "sample_sha256": sha256(temp[0]),
            "sample_bytes": temp[0].stat().st_size, "source_lines_sha256": sha256(temp[2]),
            "selection": "segment_start_time in [start,end); entire source scanned; original order and fields preserved",
        }
        temp[1].write_text(json.dumps(metadata, indent=2) + "\n")
        for index in (0, 2, 1):  # manifest is the completion marker
            temp[index].replace(targets[index])
    finally:
        for tmp in temp:
            tmp.unlink(missing_ok=True)
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--start", required=True, help="Timezone-aware ISO 8601")
    parser.add_argument("--end", required=True, help="Exclusive timezone-aware ISO 8601")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = create_sample(args.input, args.output, args.start, args.end, overwrite=args.overwrite)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Sampling failed: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
