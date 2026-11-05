import gzip
from pathlib import Path
import pytest
from radiotalk.io import iter_records, timestamp, utc_iso

FIXTURES = Path(__file__).parent / "fixtures"


def test_valid_and_optional_fields():
    rows = list(iter_records(FIXTURES / "valid.jsonl"))
    assert len(rows) == 4
    assert rows[0][0] == 1
    assert "callsign" not in rows[0][1]
    assert rows[1][1]["show_name"] is None
    assert rows[3][1]["extra"] == {"preserve": True}


def test_gzip(tmp_path):
    path = tmp_path / "sample.jsonl.gz"
    with gzip.open(path, "wb") as stream:
        stream.write((FIXTURES / "valid.jsonl").read_bytes())
    assert list(iter_records(path)) == list(iter_records(FIXTURES / "valid.jsonl"))


def test_malformed_fails_with_line():
    with pytest.raises(ValueError, match="malformed.jsonl:2"):
        list(iter_records(FIXTURES / "malformed.jsonl"))


def test_malformed_audited():
    errors = []
    rows = list(iter_records(FIXTURES / "malformed.jsonl", on_error=lambda n, m: errors.append(n)))
    assert errors == [2, 3, 4]
    assert [n for n,r in rows] == [1, 5]


def test_invalid_utf8(tmp_path):
    p = tmp_path / "bad.jsonl"
    p.write_bytes(b'{"content":"\xff"}\n')
    with pytest.raises(UnicodeDecodeError):
        list(iter_records(p))


def test_nonfinite_json(tmp_path):
    p = tmp_path / "bad.jsonl"
    p.write_text('{"time":NaN}\n')
    with pytest.raises(ValueError):
        list(iter_records(p))


def test_timestamp_conversion():
    assert timestamp("2018-10-31T16:00:00Z") == 1541001600
    assert timestamp("2018-10-31T18:00:00+02:00") == 1541001600
    assert utc_iso(1541001600.125) == "2018-10-31T16:00:00.125000+00:00"


@pytest.mark.parametrize("value", [None, True, float("nan"), float("inf"), "2018-10-31", "nonsense", 1541001600000])
def test_invalid_timestamp(value):
    with pytest.raises((ValueError, OverflowError, OSError)):
        timestamp(value)


def test_truncated_gzip(tmp_path):
    path = tmp_path / "broken.gz"
    path.write_bytes(gzip.compress((FIXTURES / "valid.jsonl").read_bytes())[:-8])
    with pytest.raises(EOFError):
        list(iter_records(path))
