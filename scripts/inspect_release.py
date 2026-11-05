"""Snapshot official listing and compare bounded monthly/full gzip prefixes."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET
import zlib

BASE = "https://radio-talk.s3.amazonaws.com/"


def probe(key, size):
    req = urllib.request.Request(BASE + key, headers={"Range": f"bytes=0-{size-1}"})
    with urllib.request.urlopen(req, timeout=60) as response:
        if response.status != 206:
            raise ValueError("Server ignored bounded range request")
        data = response.read(size+1)
        if len(data) > size:
            raise ValueError("Range response exceeded requested size")
        etag = response.headers.get("ETag")
    raw = zlib.decompressobj(31).decompress(data)
    rows = [json.loads(line) for line in raw.split(b"\n")[:-1]]
    schema = defaultdict(Counter)
    for r in rows:
        for k,v in r.items():
            schema[k][type(v).__name__] += 1
    return {"key": key, "etag": etag, "compressed_bytes_read": len(data),
            "complete_lines": len(rows), "observed_types": schema,
            "first_record_metadata": {k:v for k,v in rows[0].items() if k != "content"},
            "note": "Incomplete gzip prefix; last incomplete line discarded intentionally. Not a complete-file schema guarantee."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(BASE + "?list-type=2&prefix=v1.0/", timeout=60) as response:
        listing = response.read()
    root = ET.fromstring(listing)
    ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
    if root.findtext("s:IsTruncated", namespaces=ns) != "false":
        raise ValueError("Listing is paginated; do not mistake this for a full inventory")
    files = [{child.tag.split("}")[-1]: child.text for child in item} for item in root.findall("s:Contents", ns)]
    result = {"files": files, "probes": [probe("v1.0/monthly/2018_10.json.gz", 8388608),
                                           probe("v1.0/radiotalk.json.gz", 262144)]}
    (args.output_dir / "source_listing.xml").write_bytes(listing)
    (args.output_dir / "release_probe.json").write_text(json.dumps(result, indent=2)+"\n")
    print("Official listing and bounded prefix observations saved")


if __name__ == "__main__":
    main()
