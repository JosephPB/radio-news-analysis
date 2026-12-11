import json
from pathlib import Path
import pytest
from radiotalk_processing.scripts.create_sample import create_sample, sha256
from radiotalk.io import iter_records

SOURCE = Path(__file__).parent / "fixtures" / "valid.jsonl"
START, END = "2018-10-31T16:00:00Z", "2018-11-01T00:00:00Z"


def test_deterministic_complete_time_selection(tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    ma = create_sample(SOURCE, a, START, END)
    mb = create_sample(SOURCE, b, START, END)
    assert a.read_bytes() == b.read_bytes()
    assert ma == mb
    rows = [r for n,r in iter_records(a)]
    assert [r["content"] for r in rows] == ["at start café", "late in file but inside"]
    assert rows[1]["extra"] == {"preserve": True}
    assert ma["source_records_scanned"] == 4
    assert ma["records"] == 2
    assert a.with_suffix(".jsonl.lines.txt").read_text() == "2\n4\n"
    assert ma["sample_sha256"] == sha256(a)
    assert json.loads(a.with_suffix(".jsonl.manifest.json").read_text()) == ma


def test_overwrite_protection(tmp_path):
    out = tmp_path / "sample.jsonl"
    create_sample(SOURCE, out, START, END)
    with pytest.raises(FileExistsError):
        create_sample(SOURCE, out, START, END)
    assert create_sample(SOURCE, out, START, END, overwrite=True)["records"] == 2


def test_bad_boundaries(tmp_path):
    with pytest.raises(ValueError, match="start must be before end"):
        create_sample(SOURCE, tmp_path / "s.jsonl", END, START)


def test_source_protected():
    with pytest.raises(ValueError, match="must differ"):
        create_sample(SOURCE, SOURCE, START, END, overwrite=True)


def test_missing_timestamp_and_atomic_failure(tmp_path):
    source, out = tmp_path / "bad.jsonl", tmp_path / "sample.jsonl"
    source.write_text('{"content":"no timestamp"}\n')
    with pytest.raises(ValueError, match="source line 1"):
        create_sample(source, out, START, END)
    assert not out.exists()
    assert not list(tmp_path.glob("*.part"))


def test_reject_misleading_gzip_extension(tmp_path):
    with pytest.raises(ValueError, match=".jsonl suffix"):
        create_sample(SOURCE, tmp_path / "s.gz", START, END)
