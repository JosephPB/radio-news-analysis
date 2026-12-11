import json
import os
from pathlib import Path
import pytest
from radiotalk.io import iter_records, timestamp
from radiotalk_processing.scripts.create_sample import sha256


@pytest.mark.integration
def test_real_sample():
    value = os.environ.get("RADIOTALK_SAMPLE")
    if not value:
        pytest.skip("Set RADIOTALK_SAMPLE=data/dev_sample.jsonl to validate real local sample")
    sample = Path(value)
    manifest = json.loads(sample.with_suffix(sample.suffix + ".manifest.json").read_text())
    assert sha256(sample) == manifest["sample_sha256"]
    assert sample.stat().st_size == manifest["sample_bytes"]
    lines_path = sample.with_suffix(sample.suffix + ".lines.txt")
    assert sha256(lines_path) == manifest["source_lines_sha256"]
    start, end = timestamp(manifest["start_inclusive_utc"]), timestamp(manifest["end_exclusive_utc"])
    count, last_line = 0, 0
    with lines_path.open() as provenance:
        for number, r in iter_records(sample):
            line = int(next(provenance))
            assert line > last_line
            last_line = line
            assert start <= timestamp(r["segment_start_time"]) < end
            assert isinstance(r["content"], str)
            assert r["audio_chunk_id"] and r["callsign"]
            count += 1
        assert provenance.read() == ""
    assert 100000 <= count <= 250000
    assert count == manifest["records"]
