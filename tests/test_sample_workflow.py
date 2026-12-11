"""Offline integration: sample sidecars -> contexts -> query -> chunk exports."""
import csv
import json

import pytest

from chunking import sample_pilot
from chunking.utils import file_sha256
from radiotalk.common import ROOT

pytestmark = pytest.mark.integration


def test_sample_to_chunks_preserves_provenance_and_hashes(synthetic_sample, event_yaml, tmp_path):
    output = tmp_path / 'result'
    summary = sample_pilot.run(synthetic_sample, [event_yaml], output)
    assert summary['source_records'] == 4
    assert summary['context_count'] == 3  # empty transcript is a barrier
    assert summary['matching_contexts'] == {'test_event': 1}
    assert summary['pilots']['test_event']['chunks'] > 0
    for name, checksum in summary['preparation_code_sha256'].items():
        assert file_sha256(ROOT / name) == checksum
    folder = output / 'test_event/chunks'
    manifest = json.loads((folder / 'manifest.json').read_text())
    for name, checksum in manifest['outputs_sha256'].items():
        assert file_sha256(folder / name) == checksum
    with (output / 'test_event/contexts.csv').open() as stream:
        context, = csv.DictReader(stream)
    assert context['source_lines'] == '1 2'
    assert 'Alpha beta.' in context['content']
    assert not list(tmp_path.glob('sample-chunking-*'))
    with pytest.raises(FileExistsError):
        sample_pilot.run(synthetic_sample, [event_yaml], output)


@pytest.mark.parametrize('case', ['duplicate', 'empty', 'wrong_date'])
def test_sample_query_validation(synthetic_sample, event_yaml, tmp_path, case):
    queries = [event_yaml]
    if case == 'duplicate': queries *= 2
    if case == 'empty': queries = []
    if case == 'wrong_date':
        event_yaml.write_text(event_yaml.read_text().replace('2018-10-31', '2018-10-29').replace('2018-11-01', '2018-10-30'))
        summary = sample_pilot.run(synthetic_sample, queries, tmp_path / 'output')
        assert summary['matching_contexts']['test_event'] == 0
        return
    with pytest.raises(ValueError, match='unique'):
        sample_pilot.run(synthetic_sample, queries, tmp_path / 'output')
    assert not (tmp_path / 'output').exists()


def test_sample_failure_does_not_publish_partial_results(synthetic_sample, event_yaml, tmp_path, monkeypatch):
    def fail(*args, **kwargs): raise RuntimeError('extraction failed')
    monkeypatch.setattr(sample_pilot, 'run_pilot', fail)
    with pytest.raises(RuntimeError, match='extraction failed'):
        sample_pilot.run(synthetic_sample, [event_yaml], tmp_path / 'output')
    assert not (tmp_path / 'output').exists()
    assert not list(tmp_path.glob('sample-chunking-*'))


def test_sample_rejects_non_sample_input(synthetic_sample, event_yaml, tmp_path):
    synthetic_sample.with_suffix('.jsonl.manifest.json').unlink()
    with pytest.raises(ValueError, match='development sample'):
        sample_pilot.run(synthetic_sample, [event_yaml], tmp_path / 'output')
