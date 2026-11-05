"""Inspect the initial contiguous chunk-date block for interval selection only.

This is a density probe, NOT evidence that later records cannot revisit that date.
Final sampling must scan the complete source.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from radiotalk.io import iter_records, utc_iso


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    initial_date = None
    counts = Counter()
    total = 0
    for number, r in iter_records(args.input):
        day = r["audio_chunk_id"].split("/")[0]
        if initial_date is None:
            initial_date = day
        if day != initial_date:
            break
        counts[utc_iso(r["segment_start_time"])[:13]] += 1
        total += 1
    args.output.write_text(json.dumps({"initial_chunk_date": initial_date,
        "records": total, "hourly_start_counts": dict(sorted(counts.items())),
        "scope": "Initial contiguous chunk-date block only; final sample requires EOF scan"}, indent=2)+"\n")


if __name__ == "__main__":
    main()
