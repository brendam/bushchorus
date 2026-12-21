"""Tests for netfetch's get_json() retries and download_file() refusals."""
import urllib.error
from email.message import Message

import pytest

import netfetch

UA = {"User-Agent": "test"}


class FakeResp:
    def __init__(self, body=b"", headers=None):
        self._body = body
        self._pos = 0
        self.headers = headers or {}

    def read(self, n=-1):
        if n is None or n < 0:
            chunk = self._body[self._pos:]
            self._pos = len(self._body)
            return chunk
        chunk = self._body[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(netfetch.time, "sleep", lambda *_: None)


def _patch_urlopen(monkeypatch, fn):
    monkeypatch.setattr(netfetch.urllib.request, "urlopen", fn)


# --- get_json ------------------------------------------------------------------

def test_get_json_returns_parsed(monkeypatch):
    _patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp(b'{"a": 1}'))
    assert netfetch.get_json("http://x", headers=UA) == {"a": 1}


def test_get_json_retries_429_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def fake(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError("http://x", 429, "Too Many", Message(), None)
        return FakeResp(b'{"ok": true}')

    _patch_urlopen(monkeypatch, fake)
    assert netfetch.get_json("http://x", headers=UA, retries=3) == {"ok": True}
    assert calls["n"] == 2


def test_get_json_retries_transient_then_raises_not_none(monkeypatch):
    def fake(req, timeout=None):
        raise urllib.error.URLError("connection reset")

    _patch_urlopen(monkeypatch, fake)
    with pytest.raises(urllib.error.URLError):  # the last attempt's error is raised
        netfetch.get_json("http://x", headers=UA, retries=3)


def test_get_json_raises_immediately_on_404(monkeypatch):
    calls = {"n": 0}

    def fake(req, timeout=None):
        calls["n"] += 1
        raise urllib.error.HTTPError("http://x", 404, "Not Found", Message(), None)

    _patch_urlopen(monkeypatch, fake)
    with pytest.raises(urllib.error.HTTPError):
        netfetch.get_json("http://x", headers=UA, retries=4)
    assert calls["n"] == 1  # a 404 raises on the first attempt


# --- download_file -------------------------------------------------------------

def test_download_writes_file_atomically(monkeypatch, tmp_path):
    _patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp(
        b"ID3audio-bytes", {"Content-Type": "audio/mpeg"}))
    dest = tmp_path / "clip.mp3"
    netfetch.download_file("http://x/clip.mp3", dest, headers=UA)
    assert dest.read_bytes() == b"ID3audio-bytes"
    assert not (tmp_path / "clip.mp3.part").exists()  # the .part file is moved into place


def test_download_rejects_html_error_body(monkeypatch, tmp_path):
    _patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp(
        b"<html>404</html>", {"Content-Type": "text/html; charset=utf-8"}))
    dest = tmp_path / "clip.mp3"
    with pytest.raises(netfetch.DownloadError):
        netfetch.download_file("http://x/clip.mp3", dest, headers=UA)
    assert not dest.exists()
    assert not (tmp_path / "clip.mp3.part").exists()


def test_download_rejects_wrong_type_when_allowlisted(monkeypatch, tmp_path):
    _patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp(
        b"audio", {"Content-Type": "audio/mpeg"}))
    dest = tmp_path / "photo.jpg"
    with pytest.raises(netfetch.DownloadError):
        netfetch.download_file("http://x/p.jpg", dest, headers=UA,
                               allow_prefixes=("image/",))


def test_download_rejects_oversize_by_content_length(monkeypatch, tmp_path):
    _patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp(
        b"x" * 10, {"Content-Type": "audio/mpeg", "Content-Length": str(10 * 1024 * 1024)}))
    with pytest.raises(netfetch.DownloadError):
        netfetch.download_file("http://x/big.mp3", tmp_path / "big.mp3",
                               headers=UA, max_mb=1)


def test_download_rejects_oversize_while_streaming(monkeypatch, tmp_path):
    """With no Content-Length header, the size cap is checked against the bytes read."""
    _patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp(
        b"x" * 5000, {"Content-Type": "audio/mpeg"}))
    dest = tmp_path / "big.mp3"
    with pytest.raises(netfetch.DownloadError):
        netfetch.download_file("http://x/big.mp3", dest, headers=UA,
                               max_mb=0.001)               # ~1 KB cap
    assert not dest.exists()
    assert not (tmp_path / "big.mp3.part").exists()
