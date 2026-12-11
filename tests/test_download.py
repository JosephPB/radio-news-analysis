import io
from pathlib import Path
import pytest
from radiotalk_processing.scripts.download import download


class Response(io.BytesIO):
    def __init__(self, body=b"", status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}


def test_download_and_no_redownload(tmp_path, monkeypatch):
    calls = []
    def request(req, timeout):
        calls.append(req)
        return Response(headers={"Content-Length": "6", "ETag": '"abc"'}) if req.get_method() == "HEAD" else Response(b"abcdef")
    monkeypatch.setattr("urllib.request.urlopen", request)
    out = tmp_path / "month.gz"
    download("2018_10", out)
    assert out.read_bytes() == b"abcdef"
    with pytest.raises(FileExistsError):
        download("2018_10", out)
    assert len(calls) == 2


def test_resume_and_range_check(tmp_path, monkeypatch):
    out = tmp_path / "month.gz"
    part = tmp_path / "month.gz.part"
    part.write_bytes(b"abc")
    (tmp_path / "month.gz.part.etag").write_text('"abc"')
    def request(req, timeout):
        if req.get_method() == "HEAD":
            return Response(headers={"Content-Length": "6", "ETag": '"abc"'})
        assert req.headers["Range"] == "bytes=3-"
        return Response(b"def", status=206, headers={"Content-Range":"bytes 3-5/6"})
    monkeypatch.setattr("urllib.request.urlopen", request)
    download("2018_10", out)
    assert out.read_bytes() == b"abcdef"
    assert not part.exists()


def test_refuse_unvalidated_partial(tmp_path, monkeypatch):
    out = tmp_path / "month.gz"
    out.with_suffix(".gz.part").write_bytes(b"abc")
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: Response(headers={"Content-Length": "6", "ETag": '"new"'}))
    with pytest.raises(ValueError, match="matching ETag"):
        download("2018_10", out)


def test_month_must_be_explicit_release(tmp_path):
    with pytest.raises(ValueError):
        download("all", tmp_path / "all.gz")


def test_server_ignoring_range_preserves_partial(tmp_path, monkeypatch):
    out = tmp_path / "month.gz"
    part = tmp_path / "month.gz.part"
    part.write_bytes(b"abc")
    (tmp_path / "month.gz.part.etag").write_text('"abc"')
    def request(req, timeout):
        if req.get_method() == "HEAD":
            return Response(headers={"Content-Length": "6", "ETag": '"abc"'})
        return Response(b"abcdef", status=200)
    monkeypatch.setattr("urllib.request.urlopen", request)
    with pytest.raises(ValueError, match="honor resume"):
        download("2018_10", out)
    assert part.read_bytes() == b"abc"
    assert not out.exists()


def test_short_download_not_promoted(tmp_path, monkeypatch):
    out = tmp_path / "month.gz"
    def request(req, timeout):
        if req.get_method() == "HEAD":
            return Response(headers={"Content-Length": "6", "ETag": '"abc"'})
        return Response(b"abc")
    monkeypatch.setattr("urllib.request.urlopen", request)
    with pytest.raises(ValueError, match="Incomplete download"):
        download("2018_10", out)
    assert not out.exists()
    assert (tmp_path / "month.gz.part").read_bytes() == b"abc"
