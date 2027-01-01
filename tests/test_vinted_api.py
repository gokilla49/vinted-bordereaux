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
    vinted_api.fetch_current_user(token="jeton", use_cache=False)
    start = time.time()
    vinted_api.fetch_current_user(token="jeton", force=True)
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


# ---------- cache local du profil ----------
def test_cache_reused_without_network(monkeypatch):
    get = _ok({"user": {"id": 7, "login": "alice"}})
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    first = vinted_api.fetch_current_user(token="jeton-cache")
    second = vinted_api.fetch_current_user(token="jeton-cache")
    assert first == second and second["login"] == "alice"
    assert get.call_count == 1, "le second appel doit venir du cache, sans réseau"
    cache = json.loads((storage.DATA / "vinted_api" / "cache.json").read_text(encoding="utf-8"))
    assert cache["user"]["login"] == "alice"
    assert "jeton-cache" not in json.dumps(cache), "le jeton ne doit jamais être dans le cache"
    assert vinted_api.cache_get("jeton-cache")["login"] == "alice"
    assert vinted_api.cache_get("autre-jeton") is None


def test_cache_expires_and_can_be_forced(monkeypatch):
    get = _ok({"user": {"id": 1, "login": "bob"}})
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    vinted_api.fetch_current_user(token="t")
    assert get.call_count == 1
    vinted_api.fetch_current_user(token="t", force=True)
    assert get.call_count == 2
    monkeypatch.setenv("VINTED_API_CACHE_TTL", "0")
    time.sleep(0.01)
    vinted_api.fetch_current_user(token="t")
    assert get.call_count == 3


def test_forgetting_token_clears_cache():
    vinted_api.token_set("un-jeton")
    vinted_api.cache_save({"login": "alice"}, "un-jeton")
    assert vinted_api.cache_get("un-jeton") is not None
    vinted_api.token_set("")
    assert vinted_api.cache_get("un-jeton") is None
    assert not (storage.DATA / "vinted_api" / "cache.json").exists()


# ---------- bordereau d'envoi (action « Obtenir le bordereau d'envoi ») ----------
def test_fetch_transaction_extracts_shipment(monkeypatch):
    payload = {"transaction": {"id": 42, "status": 100, "status_title": "À expédier",
                               "user_side": "seller", "title": "PULL",
                               "shipment": {"id": 801, "status": 100, "tracking_code": "ABC123",
                                            "label_type": "label"}}}
    get = _ok(payload)
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    tr = vinted_api.fetch_transaction("42", token="t")
    assert tr["id"] == "42" and tr["shipment_id"] == "801"
    assert tr["tracking"] == "ABC123" and tr["user_side"] == "seller"
    assert get.call_args.args[0].endswith("/api/v2/transactions/42")


def _label_options(drop_offs=None):
    return {"label_options": {
        "carrier": {"name": "Mondial Relay"},
        "drop_offs": drop_offs or [{"type": "point", "options": [
            {"type": "parcel_shop", "label_types": ["printable"],
             "requires_pickup_date": False, "requires_pickup_time": False,
             "free_reusable_packaging_available": False},
            {"type": "locker", "label_types": ["printable"]}]}],
        "sender": {"phone_number": "+33600000000", "phone_number_requirement": "mandatory"},
    }}


def _transaction(shipment, tracking="", title=""):
    sh = dict({"id": 801}, **shipment)
    if tracking:
        sh["tracking_code"] = tracking
    return {"transaction": {"id": 42, "status": 100, "user_side": "seller",
                            "shipment": sh,
                            **({"status_title": title} if title else {})}}


def test_request_shipping_label_posts_order_then_reads_url(monkeypatch):
    """Le bouton Vinted = POST .../shipment/order (corps vide 200), pas GET label_url."""
    get = mock.MagicMock(side_effect=[
        _FakeResp(200, payload=_transaction({"status": 1})),
        _FakeResp(200, payload=_label_options()),
        _FakeResp(200, payload={"label_url": "https://www.vinted.fr/shipments/801/label.pdf",
                                "code": 0}),
        _FakeResp(200, payload=_transaction({"status": 230, "status_title":
                                             "Bordereau envoyé au vendeur"}, tracking="ABC")),
    ])
    post = mock.MagicMock(return_value=_FakeResp(200, text=""))
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    monkeypatch.setattr(vinted_api.curl_requests, "post", post)
    res = vinted_api.request_shipping_label("42", token="t")
    assert res["shipment_id"] == "801"
    assert res["label_url"].endswith("label.pdf")
    assert res["status"] == 230 and res["tracking"] == "ABC"
    assert "Bordereau envoyé" in res["shipment_status_title"]
    args, kwargs = post.call_args
    assert args[0] == ("https://api.vinted.fr/escrow-order-fulfilment/app/v1/"
                       "escrow_orders/42/shipment/order")
    assert kwargs["json"] == {"drop_off_type": None, "label_type": "printable"}
    assert kwargs["impersonate"] == "chrome"
    assert kwargs["headers"]["Authorization"] == "Bearer t"
    urls = [c.args[0] for c in get.call_args_list]
    assert urls[0].endswith("/api/v2/transactions/42")
    assert urls[1].endswith("/api/v2/shipments/801/label_options")
    assert urls[2].endswith("/api/v2/shipments/801/label_url")
    assert urls[3].endswith("/api/v2/transactions/42")


def test_label_order_payload_mirrors_vinted_choices():
    single = _label_options()["label_options"]
    # un seul mode de dépôt (Mondial Relay) : le site envoie drop_off_type null
    assert vinted_api._label_order_payload(single) == {
        "drop_off_type": None, "label_type": "printable"}
    multi = {"drop_offs": [
        {"type": "home", "options": [{"type": "home", "label_types": ["printable"]}]},
        {"type": "point", "options": [{"type": "parcel_shop",
                                       "label_types": ["printable"]}]}]}
    assert vinted_api._label_order_payload(multi)["drop_off_type"] == "point"
    reusable = {"drop_offs": [{"type": "point", "options": [
        {"type": "parcel_shop", "label_types": ["printable"],
         "free_reusable_packaging_available": True}]}]}
    assert vinted_api._label_order_payload(reusable)["reusable_package_selected"] is False


def test_label_order_payload_refuses_unsupported_cases():
    digital = {"drop_offs": [{"type": "point", "options": [
        {"type": "parcel_shop", "label_types": ["digital"]}]}]}
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api._label_order_payload(digital)
    assert exc.value.kind == "no_label"
    pickup = {"drop_offs": [{"type": "home", "options": [
        {"type": "home", "label_types": ["printable"], "requires_pickup_date": True}]}]}
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api._label_order_payload(pickup)
    assert exc.value.kind == "needs_choice"


def test_request_shipping_label_post_error(monkeypatch):
    get = mock.MagicMock(side_effect=[
        _FakeResp(200, payload=_transaction({"status": 1})),
        _FakeResp(200, payload=_label_options()),
    ])
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    monkeypatch.setattr(vinted_api.curl_requests, "post", _err(429))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.request_shipping_label("42", token="t")
    assert exc.value.kind == "blocked" and vinted_api.cooldown_remaining() > 0


def test_request_shipping_label_without_shipment(monkeypatch):
    monkeypatch.setattr(vinted_api.curl_requests, "get", _ok({"transaction": {"id": 5}}))
    with pytest.raises(vinted_api.VintedApiError) as exc:
        vinted_api.request_shipping_label("5", token="t")
    assert exc.value.kind == "no_label"


def test_find_orders_to_ship_reads_messaging(monkeypatch):
    inbox = {"conversations": [{"id": "uuid-1", "conversation_type": "order"},
                               {"id": "uuid-2", "conversation_type": "order"}]}
    detail1 = {"data": {"order_id": "111", "escrow_order_id": "111"}}
    detail2 = {"data": {"order_id": "222"}}
    get = mock.MagicMock(side_effect=[_FakeResp(200, payload=inbox),
                                      _FakeResp(200, payload=detail1),
                                      _FakeResp(200, payload=detail2)])
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    assert vinted_api.find_orders_to_ship(token="t") == ["111", "222"]
    inbox_url = get.call_args_list[0].args[0]
    assert "messaging/main/inbox?filter=orders_todo" in inbox_url


def test_request_pending_labels_requests_once(monkeypatch):
    inbox = {"conversations": [{"id": "uuid-1", "conversation_type": "order"}]}
    detail = {"data": {"order_id": "111"}}
    tr_payload = {"transaction": {"id": 111, "status": 100, "user_side": "seller",
                                   "shipment": {"id": 801}}}
    tr_after = {"transaction": {"id": 111, "status": 100, "user_side": "seller",
                                 "shipment": {"id": 801, "status": 230}}}
    label_payload = {"label_url": "https://www.vinted.fr/shipments/801/label.pdf", "code": 0}
    get = mock.MagicMock(side_effect=[_FakeResp(200, payload=inbox),
                                      _FakeResp(200, payload=detail),
                                      _FakeResp(200, payload=tr_payload),
                                      _FakeResp(200, payload=_label_options()),
                                      _FakeResp(200, payload=label_payload),
                                      _FakeResp(200, payload=tr_after)])
    post = mock.MagicMock(return_value=_FakeResp(200, text=""))
    monkeypatch.setattr(vinted_api.curl_requests, "get", get)
    monkeypatch.setattr(vinted_api.curl_requests, "post", post)
    secret_token = "JETON-SECRET-UNIQUE-XYZ"
    res = vinted_api.request_pending_labels(token=secret_token)
    assert res["requested"] == 1 and res["failed"] == 0
    assert get.call_count == 6 and post.call_count == 1
    state = json.loads((storage.DATA / "vinted_api" / "label_requests.json").read_text(encoding="utf-8"))
    assert "111" in state["requests"]
    assert secret_token not in json.dumps(state), "le jeton ne doit jamais être dans l'état"

    # 2e passage : la demande n'est pas redoublée (uniquement inbox + détail lus)
    get2 = mock.MagicMock(side_effect=[_FakeResp(200, payload=inbox),
                                       _FakeResp(200, payload=detail)])
    monkeypatch.setattr(vinted_api.curl_requests, "get", get2)
    res2 = vinted_api.request_pending_labels(token=secret_token)
    assert res2["requested"] == 0 and res2["skipped"] == 1
    assert get2.call_count == 2 and post.call_count == 1


def test_request_pending_labels_stops_on_block(monkeypatch):
    monkeypatch.setattr(vinted_api.curl_requests, "get", _err(429))
    res = vinted_api.request_pending_labels(token="t")
    assert res["ok"] is False and res["requested"] == 0
    assert res.get("kind") == "blocked"


def test_sync_all_requests_vinted_label_on_new_sale(monkeypatch):
    from datetime import datetime, timedelta

    from vinted import accounts
    from vinted.ui import sync as sync_mod

    db = storage.db_load()
    accounts.upsert_account(db, {"label": "Boîte A", "host": "imap.example.fr", "port": 993,
                                 "user": "a@b.fr", "password": "secret", "folder": "INBOX",
                                 "days": 90, "active": True})
    storage.db_save(db)

    # date récente (relative) : le filtre de fenêtre côté client rejette les mails trop vieux
    recent = (datetime.now() - timedelta(days=1)).strftime("%a, %d %b %Y %H:%M:%S +0000")
    raw = (b"From: no-reply@vinted.fr\r\nTo: a@b.fr\r\n"
           b"Subject: Ton article s'est vendu !\r\n"
           + f"Date: {recent}\r\n".encode()
           + b"Message-ID: <sale@example.fr>\r\n"
           b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
           + "PULL ROUGE a acheté ton article\r\nPULL ROUGE\r\n10,00 €\r\n".encode("utf-8"))

    class FakeIMAP:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, *args):
            return "OK", [b""]

        def select(self, *args, **kwargs):
            return "OK", [b"1"]

        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"1"]
            if cmd == "fetch":
                return "OK", [(b"1 (BODY[]", raw)]
            return "OK", [b""]

    monkeypatch.setattr(sync_mod, "imap_connect", lambda cfg, **k: FakeIMAP())
    monkeypatch.setattr(sync_mod.vinted_api, "has_token", lambda: True)
    called = []
    monkeypatch.setattr(sync_mod.vinted_api, "request_pending_labels",
                        lambda *a, **k: called.append(1) or {
                            "requested": 1, "skipped": 0, "failed": 0,
                            "message": "1 bordereau(x) demandé(s) à Vinted (ils arrivent par e-mail)"})
    res = sync_mod.sync_all(with_tracking=False)
    assert res["sales"] == 1
    assert called, "la demande de bordereau doit être déclenchée par une nouvelle vente"
    assert "bordereau(x) demandé(s)" in res["message"]
