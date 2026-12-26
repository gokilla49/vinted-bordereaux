"""Tests de la synchronisation automatique des boîtes mail (réglage, état, échéance)."""
import json
from datetime import datetime, timedelta

from vinted import autosync, storage


def test_config_preserves_other_settings():
    storage.SETTINGS_FILE.write_text(
        json.dumps({"autre": 1, "tracking": {"auto": True, "interval_min": 60}}), encoding="utf-8")
    assert autosync.auto_sync_config_set(True, 30)
    conf = json.loads(storage.SETTINGS_FILE.read_text(encoding="utf-8"))
    assert conf["autre"] == 1 and conf["tracking"]["interval_min"] == 60
    assert conf["mail_sync"] == {"auto": True, "interval_min": 30}
    autosync.AUTO_SYNC.update({"enabled": False, "interval_min": 60})
    autosync.auto_sync_config_load()
    assert autosync.AUTO_SYNC["enabled"] is True and autosync.AUTO_SYNC["interval_min"] == 30


def test_interval_clamped_and_due():
    assert autosync.auto_sync_config_set(True, 5)
    assert autosync.AUTO_SYNC["interval_min"] == autosync.MIN_INTERVAL
    assert autosync.auto_sync_config_set(True, 99999)
    assert autosync.AUTO_SYNC["interval_min"] == autosync.MAX_INTERVAL
    assert autosync.auto_sync_config_set(True, 30)

    autosync.AUTO_SYNC["last_check"] = None
    assert autosync.auto_sync_due() is True
    autosync.AUTO_SYNC["last_check"] = datetime.now().isoformat(timespec="minutes")
    assert autosync.auto_sync_due() is False
    autosync.AUTO_SYNC["last_check"] = (datetime.now() - timedelta(minutes=31)).isoformat(timespec="minutes")
    assert autosync.auto_sync_due() is True
    autosync.AUTO_SYNC["enabled"] = False
    assert autosync.auto_sync_due() is False


def test_state_roundtrip():
    autosync.AUTO_SYNC["last_check"] = "2026-12-26T18:00"
    autosync.AUTO_SYNC["last_result"] = {"labels": 2, "sales": 1}
    autosync.auto_sync_state_save()
    autosync.AUTO_SYNC.update({"last_check": None, "last_result": None})
    autosync.auto_sync_state_load()
    assert autosync.AUTO_SYNC["last_check"] == "2026-12-26T18:00"
    assert autosync.AUTO_SYNC["last_result"]["sales"] == 1
