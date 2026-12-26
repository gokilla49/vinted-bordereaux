"""Vérification automatique des suivis, sans navigateur ouvert.

Au démarrage de l'application puis toutes les `interval_min` minutes, un fil de fond relit la
base avant chaque passage (pour ne jamais écraser ce qu'une requête HTTP vient d'écrire).
L'état du dernier passage est persisté dans data/auto_tracking.json et exposé par /api/health.
"""
import json
import threading
import time
from datetime import datetime, timedelta

from vinted.storage import DATA, SETTINGS_FILE, db_load, db_save
from vinted.tracking import tracking_refresh


# ---------- vérification automatique des suivis ----------
# Sans navigateur ouvert, l'appli vérifie elle-même les suivis : au démarrage puis toutes les
# `interval_min` minutes, dans un fil de fond qui relit la base avant chaque passage (pour ne
# jamais écraser ce qu'une requête HTTP vient d'écrire).
AUTO_TRACKING = {
    "enabled": True,
    "interval_min": 60,
    "last_check": None,
    "last_result": None,
    "last_error": None,
}
AUTO_TRACKING_FILE = DATA / "auto_tracking.json"
_auto_thread_lock = threading.Lock()
_auto_thread_started = [False]


def auto_tracking_config_load():
    """Réglage optionnel depuis data/settings.json (`tracking.auto`, `tracking.interval_min`)."""
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return
    if not isinstance(saved, dict):
        return
    trk = saved.get("tracking")
    if not isinstance(trk, dict):
        return
    if isinstance(trk.get("auto"), bool):
        AUTO_TRACKING["enabled"] = trk["auto"]
    try:
        if trk.get("interval_min") not in (None, ""):
            AUTO_TRACKING["interval_min"] = max(10, min(1440, int(trk["interval_min"])))
    except (TypeError, ValueError):
        pass


def auto_tracking_config_set(enabled, interval_min):
    """Enregistre le réglage du suivi auto dans data/settings.json (sans toucher au reste)."""
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    trk = saved.get("tracking")
    if not isinstance(trk, dict):
        trk = {}
    trk["auto"] = bool(enabled)
    try:
        trk["interval_min"] = max(10, min(1440, int(interval_min)))
    except (TypeError, ValueError):
        trk["interval_min"] = 60
    saved["tracking"] = trk
    AUTO_TRACKING["enabled"] = trk["auto"]
    AUTO_TRACKING["interval_min"] = trk["interval_min"]
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        return False
    return True


def tracking_changes(result):
    """Ce qui a bougé au dernier passage : colis nouvellement partis, et autres changements d'état."""
    if not result:
        return {"shipped": [], "states": []}
    shipped = list(result.get("moved") or [])
    states = [c for c in (result.get("moved_states") or []) if c.get("id") not in shipped]
    return {"shipped": shipped, "states": states}


def auto_tracking_state_load():
    try:
        saved = json.loads(AUTO_TRACKING_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return
    if not isinstance(saved, dict):
        return
    for k in ("last_check", "last_result", "last_error"):
        if saved.get(k) is not None:
            AUTO_TRACKING[k] = saved[k]
    # un état d'il y a longtemps ne concerne plus l'utilisateur : on le réinitialise si la
    # dernière vérification est plus ancienne que l'intervalle, le passage de démarrage l'écrasera
    try:
        age_s = (datetime.now() - datetime.fromisoformat(AUTO_TRACKING["last_check"])).total_seconds()
    except (TypeError, ValueError):
        return
    if age_s > max(600, int(AUTO_TRACKING["interval_min"]) * 60):
        AUTO_TRACKING["last_check"] = None
        AUTO_TRACKING["last_result"] = None
        AUTO_TRACKING["last_error"] = None


def auto_tracking_state_save():
    try:
        AUTO_TRACKING_FILE.write_text(json.dumps(AUTO_TRACKING, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def auto_tracking_cycle():
    """Un passage : relit la base, vérifie les suivis dus, enregistre. Ne lève jamais."""
    now = datetime.now()
    # fenêtre de détection : depuis l'avant-dernier passage, pour ne rien manquer même si un
    # passage vient d'écrire l'état (le 1er passage après démarrage compare la fenêtre de base)
    try:
        since = (now - timedelta(seconds=max(600, 2 * int(AUTO_TRACKING["interval_min"]) * 60))).isoformat(" ")
    except (TypeError, ValueError):
        since = (now - timedelta(hours=2)).isoformat(" ")
    try:
        db = db_load()
        result = tracking_refresh(db, limit=20, now=now, since=since)
        if result["checked"]:
            db_save(db)
        AUTO_TRACKING["last_check"] = now.isoformat(timespec="minutes")
        AUTO_TRACKING["last_result"] = result
        AUTO_TRACKING["last_error"] = None
    except Exception as e:  # un suivi indisponible ne doit pas arrêter la vérification
        AUTO_TRACKING["last_check"] = now.isoformat(timespec="minutes")
        AUTO_TRACKING["last_error"] = str(e)[:200]
    auto_tracking_state_save()
    return AUTO_TRACKING


def ensure_tracking_fresh(max_age_min=30):
    """Vérifie les suivis maintenant si le dernier passage a plus de `max_age_min` minutes."""
    raw = AUTO_TRACKING.get("last_check")
    try:
        if raw and (datetime.now() - datetime.fromisoformat(raw)).total_seconds() < max_age_min * 60:
            return None
    except ValueError:
        pass
    return auto_tracking_cycle()


def auto_tracking_start():
    """Démarre le fil de fond (une seule fois par processus)."""
    if not AUTO_TRACKING["enabled"]:
        return
    with _auto_thread_lock:
        if _auto_thread_started[0]:
            return
        _auto_thread_started[0] = True

    def loop():
        while True:
            time.sleep(max(60, int(AUTO_TRACKING["interval_min"]) * 60))
            if AUTO_TRACKING["enabled"]:
                auto_tracking_cycle()

    threading.Thread(target=loop, name="suivi-automatique", daemon=True).start()
