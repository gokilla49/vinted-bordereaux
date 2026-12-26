"""Synchronisation automatique des boîtes mail : réglage et état du dernier passage.

Réglage dans `data/settings.json` (`"mail_sync": {"auto": true, "interval_min": 60}`) ; état
dans `data/auto_sync.json`. Le cycle lui-même (thread IMAP) est piloté par la fenêtre
(`MainWindow._maybe_auto_sync`) pour rester hors du fil d'interface.
"""
import json
from datetime import datetime

from vinted.storage import DATA, SETTINGS_FILE

AUTO_SYNC = {
    "enabled": False,
    "interval_min": 60,
    "last_check": None,
    "last_result": None,
    "last_error": None,
}
AUTO_SYNC_FILE = DATA / "auto_sync.json"
MIN_INTERVAL = 15
MAX_INTERVAL = 1440
DEFAULT_INTERVAL = 60


def _read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _clamp(value, default=DEFAULT_INTERVAL):
    try:
        return max(MIN_INTERVAL, min(MAX_INTERVAL, int(value)))
    except (TypeError, ValueError):
        return default


def auto_sync_config_load():
    """Lit `mail_sync.auto` et `mail_sync.interval_min` depuis data/settings.json."""
    saved = _read_json(SETTINGS_FILE)
    conf = saved.get("mail_sync") if isinstance(saved.get("mail_sync"), dict) else {}
    if isinstance(conf.get("auto"), bool):
        AUTO_SYNC["enabled"] = conf["auto"]
    if conf.get("interval_min") not in (None, ""):
        AUTO_SYNC["interval_min"] = _clamp(conf.get("interval_min"))


def auto_sync_config_set(enabled, interval_min):
    """Enregistre le réglage (sans toucher au reste de settings.json)."""
    saved = _read_json(SETTINGS_FILE)
    conf = saved.get("mail_sync") if isinstance(saved.get("mail_sync"), dict) else {}
    conf["auto"] = bool(enabled)
    conf["interval_min"] = _clamp(interval_min)
    saved["mail_sync"] = conf
    AUTO_SYNC["enabled"] = conf["auto"]
    AUTO_SYNC["interval_min"] = conf["interval_min"]
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        return False
    return True


def auto_sync_state_load():
    saved = _read_json(AUTO_SYNC_FILE)
    for k in ("last_check", "last_result", "last_error"):
        if saved.get(k) is not None:
            AUTO_SYNC[k] = saved[k]


def auto_sync_state_save():
    try:
        AUTO_SYNC_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUTO_SYNC_FILE.write_text(json.dumps(AUTO_SYNC, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def auto_sync_due(now=None):
    """Vrai si la synchro automatique est activée et que son intervalle est écoulé."""
    if not AUTO_SYNC["enabled"]:
        return False
    raw = AUTO_SYNC.get("last_check")
    if not raw:
        return True
    try:
        last = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return True
    now = now or datetime.now()
    return (now - last).total_seconds() >= int(AUTO_SYNC["interval_min"]) * 60
