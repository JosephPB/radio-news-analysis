"""Exercise the one-command workflow against synthetic archives and a live engine."""
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest

from radiotalk.analysis import RadioTalkSearch
from radiotalk.client import Client
from radiotalk.common import file_hash, load_json, write_json
from radiotalk.ingest import ingest
from radiotalk.ui_support import metadata_options
from radiotalk import monthly_corpus as runner


@pytest.mark.integration
@pytest.mark.opensearch
def test_monthly_runner_and_cross_month_search(tmp_path, monkeypatch, capsys):
    endpoint = os.environ.get('RADIOTALK_OPENSEARCH_TEST_CONFIG')
    if not endpoint:
        pytest.skip('Set RADIOTALK_OPENSEARCH_TEST_CONFIG for the monthly end-to-end test')
    tag = 'rt_month_' + uuid.uuid4().hex[:12]
    records = tmp_path / 'archives'
    records.mkdir()
    config = load_json(endpoint)
    production_month_config = runner.month_config

    def scoped_config(base, month):
        cfg = production_month_config(base, month)
        for key in ('snippets_alias', 'context_alias'):
            cfg['indexes'][key] = tag + '_' + cfg['indexes'][key]
        return cfg

    config = scoped_config(config, '2018_10')
    config['request']['page_size'] = 2
    config_path = tmp_path / 'config.json'
    write_json(config_path, config)
    source_payloads = {}
    inventory = {}
    for month in runner.MONTHS:
        year, number = map(int, month.split('_'))
        day = 31 if number == 10 else 1
        start = datetime(year, number, day, 23 if number == 10 else 0, tzinfo=timezone.utc)
        row = {'content': 'Trump Trump border', 'callsign': 'TEST', 'state': 'VA',
               'segment_start_time': int(start.timestamp()), 'segment_end_time': int(start.timestamp()) + 1,
               'audio_chunk_id': f'{start.date().isoformat()}/TEST/00_00_00/0'}
        payload = gzip.compress((json.dumps(row) + '\n').encode(), mtime=0)
        source_payloads[month] = payload
        inventory[f'v1.0/monthly/{month}.json.gz'] = len(payload), 'test-etag'
    october = records / '2018_10.json.gz'
    october.write_bytes(source_payloads['2018_10'])
    monkeypatch.setattr(runner, 'SOURCE_SHA', file_hash(october))
    monkeypatch.setattr(runner, 'RECORDS', 1)
    monkeypatch.setattr(runner, 'inventory', lambda: inventory)
    monkeypatch.setattr(runner, 'month_config', scoped_config)
    downloads = []
    progress = []

    def download(month, destination, *, expected):
        progress.append(capsys.readouterr().out)
        assert progress[-1].splitlines()[-1] == f'{month}: downloading {month}.json.gz'
        assert f'({month})' in progress[-1]
        assert expected == inventory[f'v1.0/monthly/{month}.json.gz']
        if downloads:
            assert load_json(next((args.work_dir / downloads[-1]).glob('*/build.json')))['status'] == 'complete'
        downloads.append(month)
        destination.write_bytes(source_payloads[month])

    monkeypatch.setattr(runner, 'download', download)
    args = SimpleNamespace(config=config_path, data_dir=records, october_builds=tmp_path/'october',
                           work_dir=tmp_path/'work', output=tmp_path/'combined.json', min_free_gib=1,
                           resume=False, reclaim_staging=True)
    args.work_dir.mkdir()
    client = Client(config)
    try:
        original = ingest(client, [october], 'oct-test', work_dir=args.october_builds)
        runner.run(args)
        progress.append(capsys.readouterr().out)
        banners = [line for line in ''.join(progress).splitlines() if '/6]' in line]
        assert banners == [
            '[1/6] October 2018 (2018_10)',
            '[2/6] November 2018 (2018_11)',
            '[3/6] December 2018 (2018_12)',
            '[4/6] January 2019 (2019_1)',
            '[5/6] February 2019 (2019_2)',
            '[6/6] March 2019 (2019_3)',
        ]
        assert downloads == list(runner.MONTHS[1:])
        assert not list(args.work_dir.glob('*/*/sort.sqlite'))
        assert list(args.october_builds.glob('*/sort.sqlite'))
        first_profile = args.output.read_bytes()
        runner.run(args)
        assert args.output.read_bytes() == first_profile
        assert downloads == list(runner.MONTHS[1:])

        api = RadioTalkSearch.from_config(args.output)
        assert metadata_options(api)['callsign'] == ['TEST']
        assert RadioTalkSearch(client).backend.build_hash == original['build_hash']
        result = api.search('Trum* AND border NOT Canada', measurements=[{'id': 't', 'type': 'term', 'text': 'Trump'}],
                            start='2018-10-31T00:00:00Z', end='2018-11-02T00:00:00Z',
                            filters={'callsigns': ['TEST']}, interval='day', excerpt_limit=2)
        assert result['matching_snippet_count'] == result['matching_context_count'] == 2
        assert result['snippets_in_matching_contexts_count'] == 2
        assert result['occurrence_counts'] == {scope: {'t': 4} for scope in
            ('matching_snippets', 'matching_contexts', 'snippets_in_matching_contexts')}
        assert [bucket['doc_count'] for bucket in result['documents']['snippets']['timeline']] == [1, 1]
        assert all(len(hit['source_snippets']) == 1 and hit['neighboring_context']['snippets']
                   for hit in result['documents']['context']['excerpts'])
        assert result['provenance']['index_uuids'] == api.backend.index_uuids
        corrupted = load_json(args.output)
        corrupted['monthly_collection']['months'][-1]['index_uuids']['context'] = 'bad-uuid'
        with pytest.raises(ValueError, match='Monthly snapshot changed'):
            RadioTalkSearch(Client(corrupted))
    finally:
        for path in tmp_path.glob('**/build.json'):
            for name in load_json(path)['physical_indexes']:
                assert name.startswith(tag + '_')
                if client.exists(name):
                    client.request('DELETE', f'/{name}')
