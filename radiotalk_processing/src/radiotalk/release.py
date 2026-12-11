"""Snapshot official listing and compare bounded monthly/full gzip prefixes."""
from collections import Counter, defaultdict
import json
import urllib.request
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


# Verified October release facts shared by ingestion and historical verification.
OCTOBER_SOURCE_SHA = '5f683e4431ea7ba1a70dde2a3d76635d9289fdb61887d30dc9f925416c756395'
OCTOBER_RECORDS = 19780229
