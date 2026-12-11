"""Portable fixture data and explicit separation of local-only validation."""
import json
import os
from pathlib import Path

import pytest

from radiotalk.sample import create_sample


def pytest_addoption(parser):
    parser.addoption("--run-local-data", action="store_true",
                     help="Include checks that require the full local corpus or its index")


def pytest_collection_modifyitems(config, items):
    # Local corpus/index checks remain available through an explicit marker
    # selection; a checkout on GitHub must not depend on ignored data/ files.
    if not config.getoption('--run-local-data') and 'local_data' not in config.getoption('markexpr'):
        selected = [item for item in items if not item.get_closest_marker('local_data')]
        removed = [item for item in items if item.get_closest_marker('local_data')]
        if removed:
            config.hook.pytest_deselected(items=removed)
            items[:] = selected


def pytest_sessionstart(session):
    if os.environ.get('RADIOTALK_REQUIRE_OPENSEARCH') == '1':
        path = os.environ.get('RADIOTALK_OPENSEARCH_TEST_CONFIG')
        if not path or not Path(path).is_file():
            raise pytest.UsageError('CI integration requires RADIOTALK_OPENSEARCH_TEST_CONFIG')


@pytest.fixture
def synthetic_sample(tmp_path):
    """Real sample sidecars from production sampling, with tiny synthetic content."""
    source = tmp_path / '2018_10.jsonl'
    rows = [
        {'content': text, 'callsign': 'TEST', 'state': 'VA', 'city': 'Town',
         'show_name': 'Fixture Show', 'speaker_id': 'S1',
         'segment_start_time': 1541001600 + i * 2,
         'segment_end_time': 1541001602 + i * 2,
         'audio_chunk_id': f'2018-10-31/TEST/16_00_00/{i}'}
        for i, text in enumerate(['Alpha beta. Alpha again.', 'More beta.', '', 'Unrelated weather.'])
    ]
    source.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    sample = tmp_path / 'sample.jsonl'
    create_sample(source, sample, '2018-10-31T16:00:00Z', '2018-10-31T17:00:00Z')
    return sample


@pytest.fixture
def event_yaml(tmp_path):
    path = tmp_path / 'query.yaml'
    path.write_text('title: test_event\nstart_date: "2018-10-31"\n'
                    'end_date: "2018-11-01"\nquery: "alpha AND beta"\n')
    return path
