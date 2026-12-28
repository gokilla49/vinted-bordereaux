"""Tests du client API Vinted (lecture seule) et du stockage du jeton."""
import json
import os
import time
from unittest import mock

import pytest

from vinted import storage, vinted_api


class _FakeResp:
    """Réponse curl_cffi minimale (status_code, headers, text)."""

    def __init__(self, status_code=200, payload=None, text=None, headers=None):
        self.status_code = status_code
        self.text = text if text is not None else json.dumps(payload if payload is not None else {})
        self.headers = headers if headers is not None else {"Content-Type": "application/json"}


def _ok(payload):
    return mock.MagicMock(return_value=_FakeResp(200, payload=payload))


def _err(code, text="{}", headers=None):
    return mock.MagicMock(return_value=_FakeResp(code, text=text, headers=headers))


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


# ---------- appel API (curl_cffi, empreinte Chrome) ----------
def test_fetch_current_user_success_uses_bearer(monkeypatch):
    payload = {"user": {"id": 7, "login": "alice", "feedback_reputation": 0.9}}
    get = _ok(payload)
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    u = vinted_api.fetch_current_user(token="jeton-abc")
    assert u["login"] == "alice" and u["id"] == 7
    kwargs = get.call_args.kwargs
    assert kwargs["impersonate"] == "chrome"
    assert kwargs["headers"]["Authorization"] == "Bearer jeton-abc"
    assert "Cookie" not in kwargs["headers"]
    assert get.call_args.args[0].endswith("/users/current")


def test_fetch_current_user_auth_error(monkeypatch):
    monkeypatch.setattr(vinted_api.curl_requests, "get", _err(401))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="mauvais")
    assert exc.value.kind == "auth"


def test_fetch_current_user_forbidden_and_network(monkeypatch):
    # 403 avec une réponse JSON : jeton refusé, pas de pause anti-blocage
    monkeypatch.setattr(vinted_api.curl_requests, "get", _err(403))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "auth"
    assert vinted_api.cooldown_remaining() == 0

    monkeypatch.setattr(vinted_api.curl_requests, "get",
                        mock.MagicMock(side_effect=OSError("hors ligne")))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "network"


def test_fetch_current_user_429_sets_persistent_cooldown(monkeypatch):
    get = _err(429)
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "blocked"
    assert vinted_api.cooldown_remaining() > 0
    state = json.loads((storage.DATA / "vinted_api" / "state.json").read_text(encoding="utf-8"))
    assert state.get("blocked_until", 0) > 0 and "jeton" not in json.dumps(state)

    # pendant la pause : refus immédiat, AUCUNE requête réseau (pas de retry)
    calls = get.call_count
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "cooldown"
    assert get.call_count == calls


def test_fetch_current_user_html_403_sets_cooldown(monkeypatch):
    html = _FakeResp(403, text="<html>datadome challenge</html>",
                     headers={"Content-Type": "text/html"})
    monkeypatch.setattr(vinted_api.curl_requests, "get", mock.MagicMock(return_value=html))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "blocked"
    assert vinted_api.cooldown_remaining() > 0


def test_min_interval_paces_requests(monkeypatch):
    monkeypatch.setenv("VINTED_API_MIN_INTERVAL", "0.4")
    monkeypatch.setattr(vinted_api.curl_requests, "get",
                        _ok({"user": {"id": 3, "login": "carole"}}))
    vinted_api.fetch_current_user(token="jeton")
    start = time.time()
    vinted_api.fetch_current_user(token="jeton")
    assert time.time() - start >= 0.3, "la deuxième requête doit être temporisée"


def test_token_is_redacted_from_errors(monkeypatch):
    secret = "SUPER-SECRET-JETON"
    monkeypatch.setattr(vinted_api.curl_requests, "get",
                        mock.MagicMock(side_effect=OSError(f"échec {secret}")))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token=secret)
    assert secret not in str(exc.value) and "***" in str(exc.value)


def test_fetch_current_user_unexpected_payload(monkeypatch):
    monkeypatch.setattr(vinted_api.curl_requests, "get", _ok({"rien": 1}))
    # réponse JSON valide mais sans profil : normalisée en dict vide, pas d'exception
    assert vinted_api.fetch_current_user(token="jeton")["login"] == ""


def test_fetch_current_user_unreadable_payload(monkeypatch):
    resp = _FakeResp(200, text="<html>pas du json</html>", headers={"Content-Type": "text/html"})
    monkeypatch.setattr(vinted_api.curl_requests, "get", mock.MagicMock(return_value=resp))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.fetch_current_user(token="jeton")
    assert exc.value.kind == "unexpected"
