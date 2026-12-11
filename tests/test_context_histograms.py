import csv
import json
import sqlite3

from PIL import Image
import pytest

from analysis.context_histograms import collect, generate, histogram


def write_csv(path, rows):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def test_histograms_pool_csv_and_jsonl_with_exact_duration_bins(tmp_path):
    first = {'id': 'first', 'content': "Café isn't\none word.",
             'segment_start_time': '2018-10-31T16:00:00Z',
             'segment_end_time': '2018-10-31T16:00:09.999999999Z'}
    second = {**first, 'id': 'second', 'content': '',
              'segment_end_time': '2018-10-31T16:00:10Z'}
    run = tmp_path / 'run'
    run.mkdir()
    csv_path = run / 'contexts.csv'
    json_path = run / 'contexts.jsonl'
    write_csv(csv_path, [first, second])
    json_path.write_text(json.dumps({'record': {'source': first}}) + '\n')
    with sqlite3.connect(':memory:') as db:
        assert collect([csv_path, json_path], db) == 3
        assert histogram(db, 'words', 1) == (1, [1, 0, 0, 0, 1])
        assert histogram(db, 'duration', 10_000_000_000) == (10_000_000_000, [1, 1])

    output = tmp_path / 'figures'
    assert generate([tmp_path, run], output) == (2, 3, 2)
    assert {path.name for path in output.iterdir()} == {'words_per_context.png', 'minutes_per_context.png'}
    for path in output.iterdir():
        with Image.open(path) as image:
            assert image.format == 'PNG'
            image.verify()


def test_reference_only_export_fails_with_actionable_error(tmp_path):
    write_csv(tmp_path / 'contexts.csv', [{'id': 'reference-only'}])
    with pytest.raises(ValueError, match='needs full context text'):
        generate([tmp_path], tmp_path / 'figures')
