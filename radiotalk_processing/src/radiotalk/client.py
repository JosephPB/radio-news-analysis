"""Small endpoint-only OpenSearch client; no installation/location dependency."""
import base64
import copy
import ipaddress
import json
import os
from pathlib import Path
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler
from radiotalk.common import canonical, load_json


class OpenSearchError(RuntimeError):
    def __init__(self, status, detail):
        self.status = status
        super().__init__(f"OpenSearch HTTP {status}: {str(detail)[:1500]}")


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Client:
    def __init__(self, config):
        self.config = copy.deepcopy(config)
        conn = config["connection"]
        hosts = os.environ.get(conn.get("hosts_env", "RADIOTALK_OPENSEARCH_URLS"))
        self.hosts = hosts.split(",") if hosts else conn["hosts"]
        self.headers = {}
        for host in self.hosts:
            parsed = urlsplit(host)
            if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
                raise ValueError("Endpoint must be an origin without inline credentials/query/path")
            if parsed.scheme not in ("https", "http") or not parsed.hostname:
                raise ValueError("Expected an http(s) endpoint")
            if parsed.scheme == "http" and not (conn.get("allow_plain_http_loopback_only") and is_loopback(parsed.hostname)):
                raise ValueError("Plain HTTP requires explicit loopback-only opt-in")
        if not conn.get("verify_certs", True):
            raise ValueError("Disabling TLS verification is not supported")
        ca = os.environ.get(conn.get("ca_cert_path_env", "RADIOTALK_OPENSEARCH_CA_CERT"))
        context = ssl.create_default_context(cafile=ca or None)
        # Loopback is direct; remote deployments retain standard proxy support.
        handlers = [HTTPSHandler(context=context)]
        if all(is_loopback(urlsplit(h).hostname) for h in self.hosts):
            handlers.append(ProxyHandler({}))
        self.opener = build_opener(*handlers)
        if conn.get("auth") == "basic_env":
            user = os.environ.get(conn["username_env"])
            password = os.environ.get(conn["password_env"])
            if not user or not password:
                raise ValueError("Both configured credential environment variables are required")
            self.headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        elif conn.get("auth") != "none":
            raise ValueError("Unsupported authentication scheme")
        self.timeout = config["request"]["timeout_seconds"]
        self.retries = config["request"]["retry_count"]

    @classmethod
    def from_path(cls, path):
        return cls(load_json(path))

    def request(self, method, path, body=None, *, raw=False, retry=False):
        if not path.startswith("/"):
            raise ValueError("API path must start with /")
        payload = body if raw else (canonical(body).encode() if body is not None else None)
        headers = {**self.headers, "Content-Type":"application/x-ndjson" if raw else "application/json"}
        attempts = self.retries + 1 if retry or method == "GET" else 1
        for attempt in range(attempts):
            req = Request(self.hosts[attempt % len(self.hosts)].rstrip("/") + path, data=payload, headers=headers, method=method)
            try:
                with self.opener.open(req, timeout=self.timeout) as response:
                    data = response.read()
                    return json.loads(data) if data else {}
            except HTTPError as exc:
                detail = exc.read().decode(errors="replace")
                if exc.code not in (429, 502, 503, 504) or attempt+1 == attempts:
                    raise OpenSearchError(exc.code, detail) from exc
            except (URLError, TimeoutError, ConnectionError) as exc:
                if attempt+1 == attempts:
                    raise OpenSearchError(0, type(exc).__name__) from exc
            time.sleep(min(0.25 * 2**attempt, 2))

    def version(self):
        data = self.request("GET", "/")
        version = data.get("version", {})
        if version.get("distribution") != "opensearch":
            raise ValueError("Configured endpoint is not OpenSearch")
        for field, config_key in [("number", "expected_engine_version"), ("lucene_version", "expected_lucene_version")]:
            expected = self.config.get(config_key)
            if not expected or version.get(field) != expected:
                raise ValueError(f"Engine pin mismatch for {field}: expected {expected!r}, got {version.get(field)!r}")
        return data

    def exists(self, index):
        try:
            self.request("GET", f"/{index}/_mapping")
            return True
        except OpenSearchError as exc:
            if exc.status == 404:
                return False
            raise

    def bulk(self, actions):
        """Bounded caller-owned list of (index, id, source); retry only transient failures."""
        pending = list(actions)
        for attempt in range(self.retries + 1):
            payload = b"".join((canonical({"index":{"_index":index,"_id":doc_id}}) + "\n" + canonical(source) + "\n").encode() for index,doc_id,source in pending)
            result = self.request("POST", "/_bulk", payload, raw=True, retry=True)
            items = result.get("items", [])
            if len(items) != len(pending):
                raise OpenSearchError(0, "Bulk response item count mismatch")
            failed = []
            for action, item in zip(pending, items):
                status = item["index"]["status"]
                if 200 <= status < 300:
                    continue
                if status not in (429, 502, 503, 504):
                    raise OpenSearchError(status, item["index"].get("error"))
                failed.append(action)
            if not failed:
                return
            pending = failed
            if attempt < self.retries:
                time.sleep(min(0.25 * 2**attempt, 2))
        raise OpenSearchError(429, f"Bulk retries exhausted for {len(pending)} documents")


class BulkWriter:
    def __init__(self, client, max_actions=500, max_bytes=5*1024*1024):
        self.client, self.max_actions, self.max_bytes = client, max_actions, max_bytes
        self.actions, self.bytes, self.written = [], 0, 0

    def add(self, index, source):
        size = len(canonical(source).encode()) + len(index) + 150
        if self.actions and (len(self.actions) >= self.max_actions or self.bytes+size > self.max_bytes):
            self.flush()
        self.actions.append((index, source["id"], source))
        self.bytes += size

    def flush(self):
        if self.actions:
            self.client.bulk(self.actions)
            self.written += len(self.actions)
            self.actions, self.bytes = [], 0
