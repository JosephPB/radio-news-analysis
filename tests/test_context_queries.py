import csv
from contextlib import contextmanager
from decimal import Decimal
import json

from PIL import Image
import pytest

from radiotalk.common import ROOT, epoch_ns, iso_ns
from radiotalk.query_definitions import definition
from radiotalk.context_export import export

RAW = b'''title: Example
start_date: "2018-10-31"
end_date: "2018-11-02"
query: '(election OR vote) AND NOT sports'
'''


@pytest.mark.parametrize("old,new", [(b"Example", b"../Example"),
                                     (b'"2018-10-31"', b"2018-10-31"),
                                     (b"2018-11-02", b"2018-10-31"),
                                     (b"title:", b"title: Duplicate\ntitle:")])
def test_invalid_definition(old, new):
    with pytest.raises(ValueError):
        definition(RAW.replace(old, new))


def test_export_development_records(tmp_path):
    sample = ROOT/"data/dev_sample.jsonl"
    if not sample.exists():
        pytest.skip("Development sample unavailable")
    with sample.open() as source:
        rows = [json.loads(next(source), parse_float=Decimal) for _ in range(2)]
    members = [{"snippet_id": str(i), "source_line": i,
                **{k: iso_ns(epoch_ns(row[k])) for k in ("segment_start_time", "segment_end_time")}}
               for i, row in enumerate(rows, 1)]

    class Backend:
        def query_body(self, query, scope, *, start, end):
            assert scope == "context" and query == definition(RAW)["query"]
            assert (start, end) == ("2018-10-31T00:00:00Z", "2018-11-02T00:00:00Z")
            return {"test": True}

        @contextmanager
        def pages(self, scope, dsl, *, source_fields):
            assert "members.segment_end_time" in source_fields
            yield [[{"_index": "test", "_source": {"id": "window", "members": members,
                    "content": "\n".join(r["content"] for r in rows)}}]]

    folder = export(Backend(), RAW, definition(RAW), tmp_path)
    assert (folder/"query.yaml").read_bytes() == RAW
    with (folder/"contexts.csv").open() as file:
        context, = csv.DictReader(file)
    expected = sum(epoch_ns(r["segment_end_time"])-epoch_ns(r["segment_start_time"]) for r in rows)
    assert int(context["snippet_duration_ns"]) == expected
    with (folder/"daily.csv").open() as file:
        day, empty = csv.DictReader(file)
    assert day["constituent_snippets"] == "2" and empty["constituent_snippets"] == "0"
    assert float(day["snippet_minutes"]) == expected/60_000_000_000
    for name in ("snippets", "minutes"):
        with Image.open(folder/(name+".png")) as image:
            image.verify()
