"""Tests de la mise à jour (versions, API simulée, téléchargement vérifié, lancement)."""
import hashlib
import json
import urllib.request
from unittest import mock

from vinted import updates


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeUrlopen:
    def __init__(self, payload=None, exc=None):
        self.payload = payload
        self.exc = exc
        self.seen = {}

    def __call__(self, req, timeout=6):
        self.seen["url"] = req.full_url
        self.seen["auth"] = req.get_header("Authorization")
        self.seen["timeout"] = timeout
        if self.exc:
            raise self.exc
        return FakeResp(self.payload)


def test_versions():
    assert updates.parse_version("v3.3") == (3, 3)
    assert updates.parse_version("3.10.1") == (3, 10, 1)
    assert updates.parse_version("") == () and updates.parse_version("n'importe quoi") == ()
    assert updates.is_newer("v3.4", "3.3") and updates.is_newer("3.10", "3.9")
    assert not updates.is_newer("v3.3", "3.3") and not updates.is_newer("v3.2", "3.3")
    assert not updates.is_newer("?", "3.3")


def test_latest_release_with_token():
    payload = json.dumps({"tag_name": "v3.4", "html_url": "https://example.test/release",
                          "name": "Bordereaux & Ventes 3.4",
                          "assets": [{"name": "BordereauxVentes-Setup-3.4.exe",
                                      "url": "https://api.github.test/assets/1",
                                      "browser_download_url": "https://github.test/dl/3.4.exe",
                                      "size": 1234,
                                      "digest": "sha256:abcd"}]}).encode()
    fake = FakeUrlopen(payload)
    with mock.patch.object(updates, "_token", return_value="jeton-test"), \
            mock.patch.object(updates.urllib.request, "urlopen", fake):
        rel = updates.check_for_update(current="3.3")
    assert rel and rel["version"] == "3.4" and rel["url"] == "https://example.test/release"
    assert rel["assets"] == [{"name": "BordereauxVentes-Setup-3.4.exe",
                              "url": "https://api.github.test/assets/1",
                              "browser_url": "https://github.test/dl/3.4.exe",
                              "size": 1234, "digest": "sha256:abcd"}]
    assert fake.seen["auth"] == "Bearer jeton-test"
    assert "releases/latest" in fake.seen["url"]


def test_update_not_needed_or_offline():
    fake = FakeUrlopen(json.dumps({"tag_name": "v3.3"}).encode())
    with mock.patch.object(updates, "_token", return_value="x"), \
            mock.patch.object(updates.urllib.request, "urlopen", fake):
        assert updates.check_for_update(current="3.3") is None
    offline = FakeUrlopen(exc=OSError("hors ligne"))
    with mock.patch.object(updates, "_token", return_value=""), \
            mock.patch.object(updates.urllib.request, "urlopen", offline):
        assert updates.latest_release() is None
        assert updates.check_for_update("3.3") is None


def test_installer_asset_picks_the_release_setup():
    rel = {"version": "3.7", "assets": [
        {"name": "notes.txt", "url": "u0"},
        {"name": "BordereauxVentes-Setup-3.6.exe", "url": "u1"},
        {"name": "BordereauxVentes-Setup-3.7.exe", "url": "u2"},
    ]}
    assert updates.installer_asset(rel)["url"] == "u2"
    assert updates.installer_asset({"version": "9", "assets": [{"name": "Autre-Setup.exe"}]})
    assert updates.installer_asset({"version": "9", "assets": [{"name": "notes.txt"}]}) is None
    assert updates.installer_asset({}) is None


class FakeDownloadResp:
    def __init__(self, data, total=None):
        self.data = data
        self.pos = 0
        self.headers = {"Content-Length": str(len(data) if total is None else total)}

    def read(self, size=-1):
        if size is None or size < 0:
            chunk, self.pos = self.data[self.pos:], len(self.data)
        else:
            chunk = self.data[self.pos:self.pos + size]
            self.pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    def __init__(self, resp):
        self.resp = resp
        self.seen = {}

    def open(self, req, timeout=None):
        self.seen = {"url": req.full_url, "headers": dict(req.header_items()), "timeout": timeout}
        return self.resp


def _release(body):
    return {"version": "3.7", "assets": [{
        "name": "BordereauxVentes-Setup-3.7.exe", "size": len(body),
        "url": "https://api.github.test/assets/7",
        "digest": "sha256:" + hashlib.sha256(body).hexdigest()}]}


def test_download_update_streams_verifies_and_renames(tmp_path):
    body = b"installeur" * 20000
    opener = FakeOpener(FakeDownloadResp(body))
    calls = []
    with mock.patch.object(updates, "_token", return_value="jeton-test"), \
            mock.patch.object(updates.urllib.request, "build_opener", return_value=opener):
        path = updates.download_update(_release(body), dest_dir=str(tmp_path),
                                       progress=lambda done, total: calls.append((done, total)))
    assert path == str(tmp_path / "BordereauxVentes-Setup-3.7.exe")
    assert (tmp_path / "BordereauxVentes-Setup-3.7.exe").read_bytes() == body
    assert not list(tmp_path.glob("*.part"))
    assert calls and calls[-1] == (len(body), len(body)) and len(calls) > 1
    assert opener.seen["url"] == "https://api.github.test/assets/7"
    assert opener.seen["headers"]["Authorization"] == "Bearer jeton-test"
    assert opener.seen["headers"]["Accept"] == "application/octet-stream"


def test_download_update_rejects_bad_digest_and_removes_partial(tmp_path):
    body = b"contenu"
    rel = _release(body)
    rel["assets"][0]["digest"] = "sha256:" + "0" * 64
    opener = FakeOpener(FakeDownloadResp(body))
    with mock.patch.object(updates, "_token", return_value=""), \
            mock.patch.object(updates.urllib.request, "build_opener", return_value=opener):
        try:
            updates.download_update(rel, dest_dir=str(tmp_path))
            raise AssertionError("empreinte différente acceptée")
        except updates.UpdateError as exc:
            assert "corrompu" in str(exc)
    assert not list(tmp_path.iterdir())
    assert "Authorization" not in opener.seen["headers"]


def test_download_update_rejects_truncated_or_missing_asset(tmp_path):
    body = b"installeur tronque"
    opener = FakeOpener(FakeDownloadResp(body, total=len(body) + 50))
    with mock.patch.object(updates, "_token", return_value="x"), \
            mock.patch.object(updates.urllib.request, "build_opener", return_value=opener):
        try:
            updates.download_update(_release(body), dest_dir=str(tmp_path))
            raise AssertionError("téléchargement tronqué accepté")
        except updates.UpdateError as exc:
            assert "incomplet" in str(exc)
    assert not list(tmp_path.iterdir())
    try:
        updates.download_update({"version": "3.7", "assets": []}, dest_dir=str(tmp_path))
        raise AssertionError("release sans installeur acceptée")
    except updates.UpdateError as exc:
        assert "installeur" in str(exc).lower()


def test_redirect_drops_auth_only_when_host_changes():
    handler = updates._RedirectHandler()
    req = urllib.request.Request("https://api.github.com/assets/1",
                                 headers={"Authorization": "Bearer secret",
                                          "Accept": "application/octet-stream"})
    same = handler.redirect_request(
        req, None, 302, "Found", {}, "https://api.github.com/assets/2")
    assert same.get_header("Authorization") == "Bearer secret"
    other = handler.redirect_request(
        req, None, 302, "Found", {}, "https://objects.githubusercontent.com/signed")
    assert other.get_header("Authorization") is None
    assert "secret" not in str(other.header_items())
    assert other.get_header("Accept") == "application/octet-stream"
    assert other.full_url == "https://objects.githubusercontent.com/signed"


def test_launch_installer_silent_and_missing_file(tmp_path):
    exe = tmp_path / "BordereauxVentes-Setup-3.7.exe"
    exe.write_bytes(b"stub")
    with mock.patch.object(updates.subprocess, "Popen") as popen:
        popen.return_value.pid = 4321
        ok, message = updates.launch_installer(str(exe))
    assert ok and "4321" in message
    args = popen.call_args[0][0]
    assert args[0] == str(exe)
    assert "/SILENT" in args and "/CLOSEAPPLICATIONS" in args and "/NORESTART" in args
    assert popen.call_args[1]["stdin"] is updates.subprocess.DEVNULL
    ok, message = updates.launch_installer(str(tmp_path / "absent.exe"))
    assert not ok and "introuvable" in message


def test_app_version_matches_installer():
    from pathlib import Path

    from vinted import APP_VERSION

    root = Path(__file__).resolve().parents[1]
    iss = (root / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert f'#define AppVersion "{APP_VERSION}"' in iss
