"""Download one explicitly selected monthly source, atomically and with resume."""
import argparse
import os
import re
import urllib.request
from pathlib import Path

BASE = "https://radio-talk.s3.amazonaws.com/v1.0/monthly/"


def download(month, destination, *, expected=None):
    if not re.fullmatch(r"2018_(9|10|11|12)|2019_[123]", month):
        raise ValueError("Choose one released month: 2018_9 .. 2018_12 or 2019_1 .. 2019_3")
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f"Refusing to replace {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    url = BASE + month + ".json.gz"
    with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60) as response:
        size = int(response.headers["Content-Length"])
        etag = response.headers["ETag"]
    if expected is not None and (size, etag) != expected:
        raise ValueError("Remote object size or ETag differs from the release inventory")
    partial = destination.with_name(destination.name + ".part")
    validator = partial.with_name(partial.name + ".etag")
    offset = partial.stat().st_size if partial.exists() else 0
    if offset and (not validator.exists() or validator.read_text() != etag):
        raise ValueError("Partial source has no matching ETag; move it aside before retrying")
    if offset > size:
        raise ValueError("Partial download is larger than source")
    validator.write_text(etag)
    if offset < size:
        headers = {"If-Match": etag}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response:
            if offset and (response.status != 206 or not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-")):
                raise ValueError("Server did not honor resume range")
            with partial.open("ab" if offset else "wb") as output:
                while block := response.read(1024 * 1024):
                    output.write(block)
                output.flush()
                os.fsync(output.fileno())
    if partial.stat().st_size != size:
        raise ValueError("Incomplete download; rerun the same command to resume")
    partial.rename(destination)
    validator.unlink()
    print(f"Downloaded {destination}: {size} bytes; ETag {etag}", flush=True)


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
