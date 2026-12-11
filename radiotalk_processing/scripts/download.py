"""Download one explicitly selected monthly source, atomically and with resume."""
import argparse
from pathlib import Path
from radiotalk.download import (
    BASE, download
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        download(args.month, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Download failed: {exc}\n")


if __name__ == "__main__":
    main()
