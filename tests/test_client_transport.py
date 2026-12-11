"""HTTP failure, retry, authentication and batching contracts without a server."""
import base64
import io
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

from radiotalk.client import BulkWriter, Client, OpenSearchError, is_loopback
from radiotalk.common import ROOT, load_json


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv('RADIOTALK_OPENSEARCH_URLS', raising=False)
    monkeypatch.delenv('RADIOTALK_OPENSEARCH_CA_CERT', raising=False)
    value = Client(load_json(ROOT / 'config/opensearch/local.json'))
    monkeypatch.setattr('radiotalk.client.time.sleep', lambda _: None)
    return value


def opener(client, responses):
    pending = iter(responses)
    calls = []
    def open_request(request, timeout):
        calls.append(request)
        response = next(pending)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(response)
    client.opener = SimpleNamespace(open=open_request)
    return calls


@pytest.mark.parametrize('host,expected', [('localhost', True), ('127.0.0.2', True),
    ('::1', True), ('192.0.2.1', False), ('example.invalid', False)])
def test_loopback_detection(host, expected):
    assert is_loopback(host) is expected


def test_get_retries_and_rotates_hosts(client):
    client.hosts = ['http://127.0.0.1:19200', 'http://localhost:19201']
    calls = opener(client, [URLError('offline'), b'{"ok":true}'])
    assert client.request('GET', '/_health') == {'ok': True}
    assert [r.full_url for r in calls] == ['http://127.0.0.1:19200/_health', 'http://localhost:19201/_health']


@pytest.mark.parametrize('status', [429, 502, 503, 504])
def test_transient_http_error_retried_only_when_safe(client, status):
    error = lambda: HTTPError('http://localhost', status, 'transient', {}, io.BytesIO(b'retry'))
    calls = opener(client, [error(), b'{}'])
    assert client.request('POST', '/_bulk', b'{}\n', raw=True, retry=True) == {}
    assert len(calls) == 2 and calls[0].data == b'{}\n'
    assert calls[0].get_header('Content-type') == 'application/x-ndjson'
    calls = opener(client, [error()])
    with pytest.raises(OpenSearchError) as exc:
        client.request('POST', '/index', {'x': 1})
    assert exc.value.status == status and len(calls) == 1


def test_nontransient_http_error_not_retried(client):
    calls = opener(client, [HTTPError('http://localhost', 403, 'forbidden', {}, io.BytesIO(b'denied'))])
    with pytest.raises(OpenSearchError, match='denied') as exc:
        client.request('GET', '/')
    assert exc.value.status == 403 and len(calls) == 1


@pytest.mark.parametrize('error', [URLError('offline'), TimeoutError(), ConnectionError()])
def test_network_retry_exhaustion(client, error):
    calls = opener(client, [error] * 3)
    with pytest.raises(OpenSearchError) as exc:
        client.request('GET', '/')
    assert exc.value.status == 0 and len(calls) == 3


def test_json_serialization_empty_response_and_path_validation(client):
    calls = opener(client, [b''])
    assert client.request('PUT', '/index', {'text': 'café'}) == {}
    assert calls[0].data.decode() == '{"text":"café"}'
    with pytest.raises(ValueError, match='start with'):
        client.request('GET', 'bad-path')


def test_basic_auth_uses_environment_and_requires_both_credentials(monkeypatch):
    config = load_json(ROOT / 'config/opensearch/local.json')
    config['connection']['auth'] = 'basic_env'
    monkeypatch.delenv('RADIOTALK_OPENSEARCH_URLS', raising=False)
    monkeypatch.delenv('RADIOTALK_OPENSEARCH_CA_CERT', raising=False)
    monkeypatch.setenv('RADIOTALK_OPENSEARCH_USERNAME', 'fixture')
    monkeypatch.delenv('RADIOTALK_OPENSEARCH_PASSWORD', raising=False)
    with pytest.raises(ValueError, match='Both'):
        Client(config)
    monkeypatch.setenv('RADIOTALK_OPENSEARCH_PASSWORD', 'test-only')
    assert Client(config).headers['Authorization'] == 'Basic ' + base64.b64encode(b'fixture:test-only').decode()


@pytest.mark.parametrize('field,value', [('distribution', 'elasticsearch'), ('number', '0.0'), ('lucene_version', '0.0')])
def test_version_mismatch_is_rejected(client, field, value, monkeypatch):
    version = {'distribution': 'opensearch', 'number': '3.7.0', 'lucene_version': '10.4.0'}
    version[field] = value
    monkeypatch.setattr(client, 'request', lambda *args: {'version': version})
    with pytest.raises(ValueError):
        client.version()


def test_exists_only_swallows_missing_index(client, monkeypatch):
    def missing(*args): raise OpenSearchError(404, 'missing')
    monkeypatch.setattr(client, 'request', missing)
    assert client.exists('missing') is False
    def forbidden(*args): raise OpenSearchError(403, 'forbidden')
    monkeypatch.setattr(client, 'request', forbidden)
    with pytest.raises(OpenSearchError): client.exists('private')


def test_bulk_invalid_response_and_exhaustion(client, monkeypatch):
    monkeypatch.setattr(client, 'request', lambda *a, **k: {'items': []})
    with pytest.raises(OpenSearchError, match='count mismatch'):
        client.bulk([('index', 'id', {})])
    monkeypatch.setattr(client, 'request', lambda *a, **k: {'items': [{'index': {'status': 429}}]})
    with pytest.raises(OpenSearchError, match='exhausted'):
        client.bulk([('index', 'id', {})])


@pytest.mark.parametrize('max_actions,max_bytes', [(1, 100000), (100, 1)])
def test_bulk_writer_flushes_by_count_or_bytes(max_actions, max_bytes):
    batches = []
    writer = BulkWriter(SimpleNamespace(bulk=lambda actions: batches.append(list(actions))),
                        max_actions=max_actions, max_bytes=max_bytes)
    writer.add('index', {'id': 'a', 'content': 'first'})
    writer.add('index', {'id': 'b', 'content': 'second'})
    writer.flush(); writer.flush()
    assert [[item[1] for item in batch] for batch in batches] == [['a'], ['b']]
    assert writer.written == 2 and writer.bytes == 0 and writer.actions == []
