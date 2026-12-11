"""Measure one bounded development sample; identifier sets scale with sample size.

This audit intentionally retains per-record lengths and identifiers. Use it on
samples, not the complete corpus. Parsing and sample creation stream any size."""
import argparse
import json
from pathlib import Path
from radiotalk.quality import (
    distribution, analyze
)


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
