"""Empirical identifier relationships, not a context-window construction algorithm."""
import argparse
import json
from pathlib import Path
from radiotalk.context_quality import (
    inspect
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = inspect(args.input)
    args.output.write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if not k.endswith("examples")}, indent=2))


if __name__ == "__main__":
    main()
