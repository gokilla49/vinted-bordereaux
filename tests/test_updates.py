"""Tests de la vérification de mise à jour (comparaison de versions + API simulée)."""
import json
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
                          "name": "Bordereaux & Ventes 3.4"}).encode()
    fake = FakeUrlopen(payload)
    with mock.patch.object(updates, "_token", return_value="jeton-test"), \
            mock.patch.object(updates.urllib.request, "urlopen", fake):
        rel = updates.check_for_update(current="3.3")
    assert rel and rel["version"] == "3.4" and rel["url"] == "https://example.test/release"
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
