"""Exercise CLI parsing, delegation and output using fixtures and boundary doubles."""
import importlib
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from radiotalk.common import ROOT, load_json


@pytest.mark.parametrize('name', ['analyze', 'inspect_context', 'inspect_density'])
def test_source_inspection_commands(name, synthetic_sample, tmp_path, monkeypatch):
    module = importlib.import_module('radiotalk_processing.scripts.' + name)
    output = tmp_path / (name + '.json')
    monkeypatch.setattr(sys, 'argv', [name, '--input', str(synthetic_sample), '--output', str(output)])
    module.main()
    report = load_json(output)
    assert report and ('records' in report or 'source_records' in report or 'parent_audio_ids' in report)


def test_sample_command_writes_provenance_and_refuses_overwrite(synthetic_sample, tmp_path, monkeypatch):
    from radiotalk_processing.scripts import create_sample
    output = tmp_path / 'cli-sample.jsonl'
    monkeypatch.setattr(sys, 'argv', ['sample', '--input', str(synthetic_sample), '--output', str(output),
        '--start', '2018-10-31T16:00:00Z', '--end', '2018-10-31T17:00:00Z'])
    create_sample.main()
    assert load_json(output.with_suffix('.jsonl.manifest.json'))['records'] == 4
    assert output.with_suffix('.jsonl.lines.txt').read_text() == '1\n2\n3\n4\n'
    with pytest.raises(SystemExit) as exc: create_sample.main()
    assert exc.value.code == 1


def test_download_command_reports_errors(tmp_path, monkeypatch):
    from radiotalk_processing.scripts import download
    destination = tmp_path / 'archive.gz'
    monkeypatch.setattr(sys, 'argv', ['download', '--month', '2018_10', '--output', str(destination)])
    monkeypatch.setattr(download, 'download', lambda month, target: target.write_bytes(month.encode()))
    download.main()
    assert destination.read_bytes() == b'2018_10'
    def fail(*args): raise OSError('unavailable')
    monkeypatch.setattr(download, 'download', fail)
    with pytest.raises(SystemExit) as exc: download.main()
    assert exc.value.code == 1


def test_ingest_command_passes_explicit_inputs(tmp_path, monkeypatch, capsys):
    from radiotalk_processing.scripts import ingest
    seen = []
    monkeypatch.setattr(ingest.Client, 'from_path', lambda p: 'client')
    monkeypatch.setattr(ingest, 'ingest', lambda *args, **kwargs: seen.append((args, kwargs)) or {'status': 'complete'})
    argv = ['ingest', '--input', 'one.jsonl', 'two.jsonl', '--corpus-id', 'test',
            '--work-dir', str(tmp_path), '--resume', '--bulk-actions', '2']
    monkeypatch.setattr(sys, 'argv', argv)
    ingest.main()
    args, kwargs = seen[0]
    assert args == ('client', [Path('one.jsonl'), Path('two.jsonl')], 'test')
    assert kwargs['resume'] is True and kwargs['bulk_actions'] == 2
    assert json.loads(capsys.readouterr().out)['status'] == 'complete'
    monkeypatch.setattr(sys, 'argv', argv[:-1] + ['0'])
    with pytest.raises(SystemExit): ingest.main()
    assert len(seen) == 1


@pytest.mark.parametrize('args', [[], ['--query', 'alpha'], ['--event', 'saved.json', '--term', 'alpha'],
                                 ['--query', 'alpha', '--term', 'alpha', '--settings', 'settings.json']])
def test_analysis_cli_rejects_ambiguous_measurements_before_connecting(args, monkeypatch):
    from radiotalk_processing.scripts import analyze_query
    def no_connection(*args): pytest.fail('invalid CLI must not connect')
    monkeypatch.setattr(analyze_query.RadioTalkSearch, 'from_config', no_connection)
    monkeypatch.setattr(sys, 'argv', ['analyze', *args])
    with pytest.raises(SystemExit) as exc: analyze_query.main()
    assert exc.value.code == 2


@pytest.mark.parametrize('saved', [False, True])
def test_analysis_cli_writes_complete_result(saved, tmp_path, monkeypatch):
    from radiotalk_processing.scripts import analyze_query
    result = {'status': 'complete', 'matching_snippet_count': 2, 'matching_context_count': 1,
              'snippets_in_matching_contexts_count': 2, 'occurrence_counts': {}}
    calls = []
    def search(*args, **kwargs): calls.append((args, kwargs)); return result
    monkeypatch.setattr(analyze_query.RadioTalkSearch, 'from_config',
                        lambda p: SimpleNamespace(search=search, search_event=search))
    output = tmp_path/'result.json'
    selection = ['--query', 'alpha', '--term', 'alpha', '--callsign', 'TEST', '--interval', 'day']
    if saved:
        event = tmp_path/'event.json'; event.write_text('{"fixture":true}')
        selection = ['--event', str(event)]
    monkeypatch.setattr(sys, 'argv', ['analyze', *selection, '--output', str(output)])
    analyze_query.main()
    assert load_json(output) == result
    if not saved:
        assert calls[0][1]['filters'] == {'callsigns': ['TEST']}
        assert calls[0][1]['measurements'] == [{'id':'term_0','type':'term','text':'alpha'}]
    def fail(*a, **k): raise RuntimeError('backend unavailable')
    monkeypatch.setattr(analyze_query.RadioTalkSearch, 'from_config', fail)
    with pytest.raises(SystemExit) as exc: analyze_query.main()
    assert exc.value.code == 2


def test_search_cli_scopes_and_occurrence_targets(tmp_path, monkeypatch):
    from radiotalk_processing.scripts import search
    seen = []
    backend = SimpleNamespace(build_hash='test',
        search=lambda query, scope, **kw: seen.append((scope, kw)) or {'matching_document_count': 1},
        occurrences=lambda *a, **k: {'occurrence_counts': {'matching_snippets': {'term_0': 3}}})
    monkeypatch.setattr(search.Client, 'from_path', lambda p: None)
    monkeypatch.setattr(search, 'SearchBackend', lambda client: backend)
    output=tmp_path/'search.json'
    monkeypatch.setattr(sys, 'argv', ['search', '--query', 'alpha', '--term', 'alpha',
                                    '--callsign', 'TEST', '--output', str(output)])
    search.main()
    assert [scope for scope, _ in seen] == ['snippets', 'context']
    assert seen[0][1]['filters'] == {'callsigns': ['TEST']}
    assert load_json(output)['results']['snippets']['occurrences']['occurrence_counts']['matching_snippets']['term_0'] == 3


def test_release_command_uses_complete_listing_only(tmp_path, monkeypatch):
    from radiotalk_processing.scripts import inspect_release
    listing = b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>false</IsTruncated><Contents><Key>fixture.gz</Key></Contents></ListBucketResult>'
    monkeypatch.setattr(inspect_release.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(listing))
    monkeypatch.setattr(inspect_release, 'probe', lambda key, size: {'key': key, 'limit': size})
    monkeypatch.setattr(sys, 'argv', ['probe', '--output-dir', str(tmp_path)])
    inspect_release.main()
    assert len(load_json(tmp_path/'release_probe.json')['probes']) == 2
    listing = listing.replace(b'false', b'true')
    with pytest.raises(ValueError, match='paginated'): inspect_release.main()


def test_context_and_chunk_commands_publish_fixture_output(event_yaml, tmp_path, monkeypatch):
    from radiotalk_processing.scripts import run_context_queries
    from chuncking.scripts import run_chunking_queries
    for module, function in [(run_context_queries, 'export'), (run_chunking_queries, 'run_query')]:
        calls=[]
        monkeypatch.setattr(module.Client, 'from_path', lambda p: None)
        monkeypatch.setattr(module, 'SearchBackend', lambda c: 'backend')
        def publish(backend, raw, spec, output, **kwargs):
            calls.append((backend, spec)); return output/spec['title']
        monkeypatch.setattr(module, function, publish)
        monkeypatch.setattr(sys, 'argv', ['runner', str(event_yaml), '--output-dir', str(tmp_path/'out')])
        module.main()
        assert calls == [('backend', {'title':'test_event','start_date':'2018-10-31','end_date':'2018-11-01','query':'alpha AND beta'})]


def test_monthly_command_lock_and_validation(tmp_path, monkeypatch):
    from radiotalk_processing.scripts import run_monthly_corpus
    calls=[]
    monkeypatch.setattr(run_monthly_corpus, 'run', lambda args: calls.append(args))
    monkeypatch.setattr(sys, 'argv', ['monthly', '--work-dir', str(tmp_path), '--min-free-gib', '1'])
    run_monthly_corpus.main()
    assert calls[0].min_free_gib == 1
    def locked(*args): raise BlockingIOError()
    monkeypatch.setattr(run_monthly_corpus.fcntl, 'flock', locked)
    with pytest.raises(SystemExit) as exc: run_monthly_corpus.main()
    assert exc.value.code == 1
