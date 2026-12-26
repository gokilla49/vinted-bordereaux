"""Tests du chiffrement des mots de passe (DPAPI Windows) et de la migration."""
import base64
import os

import pytest

from vinted import accounts, secrets, storage


def test_unprotect_plain_and_garbage():
    assert secrets.unprotect("ancien-clair") == "ancien-clair"
    assert secrets.unprotect("") == ""
    assert secrets.unprotect("dpapi:!!!") == ""
    assert secrets.unprotect("dpapi:" + base64.b64encode(b"pas un blob").decode()) == ""


@pytest.mark.skipif(os.name != "nt", reason="DPAPI = Windows uniquement")
def test_dpapi_roundtrip_and_secret_files():
    protected = secrets.protect("mot de passe é@✓")
    assert protected.startswith("dpapi:") and "mot de passe" not in protected
    assert secrets.unprotect(protected) == "mot de passe é@✓"

    accounts.secret_set("compte-test", "secretA")
    raw = (storage.DATA / "mail" / "compte-test" / "secret").read_text(encoding="utf-8")
    assert raw.startswith("dpapi:") and "secretA" not in raw
    assert accounts.secret_get("compte-test") == "secretA"

    legacy = storage.DATA / "mail" / "legacy" / "secret"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text("vieux-mot-de-passe", encoding="utf-8")
    assert accounts.migrate_secrets() == 1
    assert legacy.read_text(encoding="utf-8").startswith("dpapi:")
    assert accounts.secret_get("legacy") == "vieux-mot-de-passe"
    assert accounts.migrate_secrets() == 0


def test_forced_plain_env(monkeypatch):
    monkeypatch.setenv("VINTED_PLAIN_SECRETS", "1")
    assert secrets.protect("clair") == "clair"
    assert not secrets.encryption_enabled()
    assert accounts.migrate_secrets() == 0
