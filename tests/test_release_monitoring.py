"""Bounded acquisition probes and platform adapters using mocked boundaries."""
import gzip
import io
import json
from types import SimpleNamespace

import pytest

from radiotalk import local_node, monitoring, release


class Response(io.BytesIO):
    status = 206
    headers = {'ETag': 'fixture-etag'}


def test_release_probe_discards_partial_last_record(monkeypatch):
    payload = gzip.compress(b'{"content":"private transcript","callsign":"TEST"}\n{"partial":')
    requests = []
    def fetch(request, timeout):
        requests.append(request)
        return Response(payload)
    monkeypatch.setattr(release.urllib.request, 'urlopen', fetch)
    report = release.probe('fixture.gz', len(payload))
    assert report['complete_lines'] == 1
    assert report['first_record_metadata'] == {'callsign': 'TEST'}
    assert report['observed_types']['content'] == {'str': 1}
    assert requests[0].get_header('Range') == f'bytes=0-{len(payload)-1}'


@pytest.mark.parametrize('case', ['ignored_range', 'oversized'])
def test_probe_rejects_unbounded_response(monkeypatch, case):
    response = Response(b'1234')
    if case == 'ignored_range': response.status = 200
    monkeypatch.setattr(release.urllib.request, 'urlopen', lambda *a, **k: response)
    with pytest.raises(ValueError): release.probe('fixture.gz', 3)


def test_node_status_and_monitoring_use_bounded_http(monkeypatch):
    calls = []
    def fetch(url, timeout):
        calls.append((url, timeout))
        return io.BytesIO(b'{"ok":true}')
    monkeypatch.setattr(monitoring.urllib.request, 'urlopen', fetch)
    assert local_node.info() == monitoring.fetch('/_stats') == {'ok': True}
    assert calls == [('http://127.0.0.1:9200', 2), ('http://127.0.0.1:9200/_stats', 5)]


def test_mac_hardware_adapter_without_sysctl(monkeypatch):
    monkeypatch.setattr(monitoring.platform, 'system', lambda: 'Darwin')
    monkeypatch.setattr(monitoring.subprocess, 'check_output', lambda *a, **k: 'memory\ncores\n')
    assert monitoring.hardware_info() == ['memory', 'cores']
