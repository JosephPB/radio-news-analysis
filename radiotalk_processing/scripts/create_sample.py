"""Select every source record whose start is in [start, end), scanning to EOF."""
import argparse
import json
from pathlib import Path
from radiotalk.sample import (
    sha256, create_sample
)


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
