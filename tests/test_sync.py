"""Synchronisation IMAP : réponses inhabituelles (iCloud) et état des boîtes."""
from vinted import accounts, storage
from vinted.ui import sync as sync_mod


def _account():
    db = storage.db_load()
    accounts.upsert_account(db, {"label": "iCloud", "host": "imap.mail.me.com", "port": 993,
                                 "user": "alice@icloud.com", "password": "secret",
                                 "folder": "INBOX", "days": 90, "active": True})
    storage.db_save(db)
    return accounts.list_accounts(db)[0]["id"]


class _EmptyIMAP:
    """Réponse iCloud réelle quand aucun mail ne correspond : (OK, [None])."""

    def __init__(self):
        self.fetch_calls = []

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
            return "OK", [None]
        self.fetch_calls.append(cmd)
        return "OK", [None]


def test_search_uids_tolerates_none_and_empty(monkeypatch):
    assert sync_mod._search_uids([None]) == []
    assert sync_mod._search_uids(None) == []
    assert sync_mod._search_uids([b""]) == []
    assert sync_mod._search_uids([b"12 34"]) == [b"12", b"34"]
    assert sync_mod._search_uids(["7 8"]) == [b"7", b"8"]

    _account()
    fake = _EmptyIMAP()
    monkeypatch.setattr(sync_mod, "imap_connect", lambda cfg, **k: fake)
    res = sync_mod.sync_all(with_tracking=False)
    assert res["ok"] is True
    assert res["labels"] == 0 and res["sales"] == 0
    assert "NoneType" not in res["message"]
    assert not [r for r in res["accounts"].values() if r.get("error")]
    assert not fake.fetch_calls
    acc = accounts.list_accounts(storage.db_load())[0]
    assert not acc.get("last_error")
    assert acc.get("last_sync")


def test_sync_all_ignores_fetch_entries_without_body(monkeypatch):
    aid = _account()

    class FakeIMAP(_EmptyIMAP):
        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"5 6"]
            if args[0] == b"5":
                return "OK", [None]
            return "OK", [(b"6 (BODY[]", None), (b"6 (BODY[] {5}", b"From: x")]

    monkeypatch.setattr(sync_mod, "imap_connect", lambda cfg, **k: FakeIMAP())
    res = sync_mod.sync_all(with_tracking=False)
    # l'UID sans corps est ignoré (il sera retenté plus tard), l'autre est marqué vu
    assert res["ok"] is True
    assert not [r for r in res["accounts"].values() if r.get("error")]
    acc = accounts.get_account(storage.db_load(), aid)
    assert acc["seen_uids"] == ["6"]


def test_search_criteria_has_no_since_and_includes_subjects():
    crit = sync_mod.search_criteria()
    # iCloud renvoie 0 résultat dès qu'un SUBJECT est combiné à un SINCE : on n'en met plus.
    assert "SINCE" not in crit
    assert 'FROM "vinted"' in crit
    for s in ("Bordereau", "shipping label", "vendu", "transaction"):
        assert f'SUBJECT "{s}"' in crit


def test_sync_skips_mails_older_than_days_window(monkeypatch):
    aid = _account()

    class FakeIMAP(_EmptyIMAP):
        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"9"]
            raw = (b"From: Vinted <no-reply@vinted.fr>\r\n"
                   b"Subject: Ton article s'est vendu !\r\n"
                   b"Date: Mon, 01 Jan 2020 00:00:00 +0000\r\n"
                   b"Content-Type: text/html; charset=utf-8\r\n"
                   b"\r\n"
                   b"<html><body>a achet&eacute;</body></html>")
            return "OK", [(b"9", raw)]

    monkeypatch.setattr(sync_mod, "imap_connect", lambda cfg, **k: FakeIMAP())
    res = sync_mod.sync_all(with_tracking=False)
    assert res["ok"] is True
    # trop vieux pour la fenêtre : pas ingéré, mais marqué vu (relu si la fenêtre s'élargit)
    assert res["sales"] == 0 and res["labels"] == 0
    acc = accounts.get_account(storage.db_load(), aid)
    assert acc["seen_uids"] == ["9"]
    assert acc["seen_days"] == 90


def test_sync_reprocesses_when_days_widened(monkeypatch):
    from datetime import datetime, timedelta

    aid = _account()
    # état précédent : l'UID 9 a été marqué vu sous une fenêtre de 90 jours, sans être ingéré
    db = storage.db_load()
    acc = accounts.get_account(db, aid)
    acc["seen_uids"] = ["9"]
    acc["seen_days"] = 90
    storage.db_save(db)

    recent = (datetime.now() - timedelta(days=200)).strftime("%a, %d %b %Y %H:%M:%S +0000")

    class FakeIMAP(_EmptyIMAP):
        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"9"]
            raw = (b"From: no-reply@vinted.fr\r\n"
                   b"Subject: Ton article s'est vendu !\r\n"
                   + f"Date: {recent}\r\n".encode()
                   + b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
                   + "PULL a acheté ton article\r\nPULL\r\n10,00 €\r\n".encode("utf-8"))
            return "OK", [(b"9", raw)]

    monkeypatch.setattr(sync_mod, "imap_connect", lambda cfg, **k: FakeIMAP())
    # la fenêtre passe de 90 à 365 jours : le mail déjà vu est relu et ingéré
    res = sync_mod.sync_all(days=365, with_tracking=False)
    assert res["sales"] == 1
    acc = accounts.get_account(storage.db_load(), aid)
    assert acc["seen_days"] == 365
