"""Tests du client API Vinted (lecture seule) et du stockage du jeton."""
import io
import json
import os
import time
import urllib.error
from unittest import mock

import pytest

from vinted import storage, vinted_api


class _FakeResp:
    """Réponse urlopen minimale (avec gestion de contexte et .read())."""

    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._data


def _fake_urlopen(payload):
    return mock.MagicMock(return_value=_FakeResp(payload))


def _http_error(code, headers=None, body=b"{}"):
    return urllib.error.HTTPError("https://www.vinted.fr/api/v2/users/current", code,
                                  "erreur", headers or {}, io.BytesIO(body))


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    """Les tests n'attendent pas l'écart anti-robot entre requêtes."""
    monkeypatch.setenv("VINTED_API_MIN_INTERVAL", "0")


# ---------- stockage du jeton ----------
def test_token_roundtrip_and_clear():
    assert not vinted_api.has_token()
    vinted_api.token_set("  mon.jeton.vinted  ")
    assert vinted_api.token_get() == "mon.jeton.vinted"
    assert vinted_api.has_token()
    raw = (storage.DATA / "vinted_api" / "secret").read_text(encoding="utf-8")
    if os.name == "nt":
        assert raw.startswith("dpapi:") and "mon.jeton" not in raw
    vinted_api.token_set("")
    assert not vinted_api.has_token() and vinted_api.token_get() == ""


def test_fetch_current_user_requires_token():
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="")
    assert exc.value.kind == "missing"


# ---------- normalisation ----------
def test_normalize_user_full_and_partial():
    full = {
        "user": {
            "id": 12345,
            "login": "alice",
            "country": {"title": "France", "iso_code": "FR"},
            "city": "Lyon",
            "feedback_reputation": 0.96,
            "feedback_count": 12,
            "followers_count": 34,
            "items_count": 5,
            "photo": {"url": "https://images.vinted.net/a.jpg"},
            "verified": {"phone": True, "email": True},
            "is_professional": False,
        }
    }
    u = vinted_api.normalize_user(full)
    assert u["login"] == "alice" and u["id"] == 12345
    assert u["rating"] == 4.8 and u["feedback_count"] == 12
    assert u["followers"] == 34 and u["items"] == 5
    assert u["country"] == "France" and u["city"] == "Lyon"
    assert u["avatar_url"].endswith("a.jpg")
    assert u["verified"] is True and u["professional"] is False

    # profil direct (sans clé « user ») et champs manquants
    u2 = vinted_api.normalize_user({"id": 1, "login": "bob"})
    assert u2["login"] == "bob" and u2["rating"] is None
    assert vinted_api.normalize_user("pas un dict") == {}
    assert vinted_api.normalize_user({"nope": 1})["login"] == ""


def test_account_summary():
    u = vinted_api.normalize_user({
        "user": {"login": "alice", "name": "Alice B", "feedback_reputation": 0.9,
                 "feedback_count": 10, "followers_count": 20, "items_count": 3,
                 "city": "Lyon", "country": {"title": "France"},
                 "verified": {"email": True}}})
    s = vinted_api.account_summary(u)
    assert s["title"] == "Alice B" and s["login"] == "alice"
    assert "note 4,5/5" in s["details"] and "10 avis" in s["details"]
    assert "20 abonnés" in s["details"] and "3 articles" in s["details"]
    assert s["location"] == "Lyon · France"
    assert "compte vérifié" in s["badges"]
    assert vinted_api.account_summary({}) is None


# ---------- appel API ----------
def test_fetch_current_user_success_with_cookie(monkeypatch):
    payload = {"user": {"id": 7, "login": "alice", "feedback_reputation": 0.9}}
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen", _fake_urlopen(payload))
    u = vinted_api.fetch_current_user(token="jeton-abc")
    assert u["login"] == "alice" and u["id"] == 7
    req = vinted_api.urllib.request.urlopen.call_args.args[0]
    assert req.full_url.endswith("/users/current")
    assert req.headers.get("Cookie") == "access_token_web=jeton-abc"


def test_fetch_current_user_falls_back_to_bearer(monkeypatch):
    payload = {"user": {"id": 8, "login": "bob"}}

    def fake_open(req, **kwargs):
        if req.headers.get("Authorization") == "Bearer jetons":
            return _FakeResp(payload)
        raise _http_error(401)

    monkeypatch.setattr(vinted_api.urllib.request, "urlopen", fake_open)
    u = vinted_api.fetch_current_user(token="jetons")
    assert u["login"] == "bob"


def test_fetch_current_user_auth_error(monkeypatch):
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen",
                        mock.MagicMock(side_effect=_http_error(401)))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="mauvais")
    assert exc.value.kind == "auth"


def test_fetch_current_user_forbidden_and_network(monkeypatch):
    # 403 avec une réponse JSON : jeton refusé, pas de pause anti-blocage
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen",
                        mock.MagicMock(side_effect=_http_error(403)))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "auth"
    assert vinted_api.cooldown_remaining() == 0

    monkeypatch.setattr(vinted_api.urllib.request, "urlopen",
                        mock.MagicMock(side_effect=urllib.error.URLError("hors ligne")))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "network"


def test_fetch_current_user_429_sets_persistent_cooldown(monkeypatch):
    urlopen = mock.MagicMock(side_effect=_http_error(429))
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen", urlopen)
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "blocked"
    assert vinted_api.cooldown_remaining() > 0
    state = json.loads((storage.DATA / "vinted_api" / "state.json").read_text(encoding="utf-8"))
    assert state.get("blocked_until", 0) > 0 and "jeton" not in json.dumps(state)

    # pendant la pause : refus immédiat, AUCUNE requête réseau (pas de retry)
    calls = urlopen.call_count
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "cooldown"
    assert urlopen.call_count == calls


def test_fetch_current_user_html_403_sets_cooldown(monkeypatch):
    html = _http_error(403, {"Content-Type": "text/html"}, b"<html>datadome challenge</html>")
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen",
                        mock.MagicMock(side_effect=html))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "blocked"
    assert vinted_api.cooldown_remaining() > 0


def test_min_interval_paces_requests(monkeypatch):
    monkeypatch.setenv("VINTED_API_MIN_INTERVAL", "0.4")
    payload = {"user": {"id": 3, "login": "carole"}}
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen", _fake_urlopen(payload))
    vinted_api.fetch_current_user(token="jeton")
    start = time.time()
    vinted_api.fetch_current_user(token="jeton")
    assert time.time() - start >= 0.3, "la deuxième requête doit être temporisée"


def test_token_is_redacted_from_errors(monkeypatch):
    secret = "SUPER-SECRET-JETON"
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen",
                        mock.MagicMock(side_effect=urllib.error.URLError(f"échec {secret}")))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token=secret)
    assert secret not in str(exc.value) and "***" in str(exc.value)


def test_fetch_current_user_unexpected_payload(monkeypatch):
    monkeypatch.setattr(vinted_api.urllib.request, "urlopen", _fake_urlopen({"rien": 1}))
    # réponse JSON valide mais sans profil : normalisée en dict vide, pas d'exception
    assert vinted_api.fetch_current_user(token="jeton")["login"] == ""
