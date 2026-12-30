"""Stockage local : chemins des données, fichier .env et base SQLite.

Seul module qui connaît les chemins et le format de `data/`. Le reste de l'application
manipule un simple dictionnaire (`db["labels"]`, `db["sales"]`…) : le format de stockage
est donc invisible pour les routes et le suivi.

Base : `data/vinted.db` (SQLite), une ligne par enregistrement — une modification n'écrit
que ce qui a changé, contrairement à l'ancien `labels.json` réécrit en entier.

Migration : au premier démarrage après mise à jour, un `labels.json` existant est importé
automatiquement (copie de sauvegarde `labels.json.avant-sqlite-<date>`), puis laissé en
place, intact. Retour arrière possible en supprimant `vinted.db` : l'ancien JSON est réutilisé.

`settings.json` reste un JSON : il est minuscule, relu au démarrage et modifié à la main.
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

_FROZEN = bool(getattr(sys, "frozen", False))

# Deux racines distinctes :
# - ASSETS : ressources embarquées, en lecture seule (static/, icônes). Dans l'exécutable
#   empaqueté (Phase 2), PyInstaller les extrait dans sys._MEIPASS.
# - BASE : données et configuration, en écriture. À côté de l'exécutable pour une version
#   installée, à côté du code en développement.
ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
STATIC = ASSETS / "static"
BASE = Path(sys.executable).parent if _FROZEN else Path(__file__).resolve().parent.parent


def _fallback_data_dir():
    """Dossier de données de secours : un emplacement local, toujours accessible en écriture."""
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(root) / "Bordereaux & Ventes" / "data"


def _make_data_dir(candidate):
    """Crée `candidate` (et `candidate/pdfs`) ; bascule sur un dossier local si l'écriture échoue.

    Le dossier de données peut être indisponible au démarrage (partage réseau pas encore monté,
    emplacement en lecture seule, dossier temporaire restreint…) : plutôt que de faire tomber
    l'application avec une trace, on repart sur un dossier local toujours accessible.
    """
    try:
        (candidate / "pdfs").mkdir(parents=True, exist_ok=True)
        return candidate
    except OSError:
        fb = _fallback_data_dir()
        (fb / "pdfs").mkdir(parents=True, exist_ok=True)
        return fb


# VINTED_DATA permet de partager une même base entre plusieurs installations, par exemple
# pour une version installée qui doit utiliser les données du partage réseau :
#   setx VINTED_DATA "\\TRUENAS\projet-documents\vinted-bordereaux\data"
DATA = _make_data_dir(
    Path(os.environ["VINTED_DATA"]).expanduser() if os.environ.get("VINTED_DATA") else BASE / "data"
)
PDFS = DATA / "pdfs"
DB_FILE = DATA / "vinted.db"
LEGACY_JSON = DATA / "labels.json"   # ancienne base, uniquement lue pour la migration
SETTINGS_FILE = DATA / "settings.json"
LOG_FILE = DATA / "app.log"

COLLECTIONS = ("labels", "sales", "completed", "accounts")


def data_dir():
    """Dossier de données effectif (même valeur que DATA), pour les modules qui le demandent."""
    return DATA


def load_env():
    """Charge un fichier .env simple (CLE=valeur) s'il existe."""
    env = BASE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()


def env_int(name, default):
    """Entier depuis l'environnement, ou la valeur par défaut si absent/invalide."""
    try:
        return int(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default


# Valeurs de départ : .env (facultatif) ou défauts raisonnables.
# Elles servent de base ; ce qui est enregistré depuis l'appli (data/settings.json) prend le dessus.
ENV_DEFAULTS = {
    "host": os.environ.get("IMAP_HOST", "mail.infomaniak.com").strip(),
    "port": env_int("IMAP_PORT", 993),
    "user": os.environ.get("IMAP_USER", "").strip(),
    "password": os.environ.get("IMAP_PASSWORD", ""),
    "folder": os.environ.get("IMAP_FOLDER", "INBOX").strip() or "INBOX",
    "days": env_int("SYNC_SINCE_DAYS", 90),
}

# Délai (jours après la vente) au-delà duquel l'absence de mail « La transaction est finalisée »
# fait considérer la vente comme annulée. Surchargeable par la variable d'environnement.
CONFIRM_DELAY_DAYS = env_int("CONFIRM_DELAY_DAYS", 14)


# ---------- connexion et schéma ----------
def _connect():
    """Connexion SQLite ; journal classique (WAL déconseillé sur un partage réseau)."""
    conn = sqlite3.connect(str(DB_FILE), timeout=20)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=FULL")
    except sqlite3.Error:
        pass
    return conn


def _init(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS records (
            collection TEXT NOT NULL,
            key        TEXT NOT NULL,
            body       TEXT NOT NULL,
            PRIMARY KEY (collection, key)
        );
        CREATE TABLE IF NOT EXISTS meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )


def _empty_db():
    return {"labels": {}, "sales": {}, "completed": {}, "accounts": {}, "seen_uids": []}


def _migrate_from_json(db):
    """Importe l'ancien labels.json dans SQLite (une seule fois), en gardant une sauvegarde."""
    try:
        old = json.loads(LEGACY_JSON.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return db
    if not isinstance(old, dict):
        return db

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = LEGACY_JSON.with_name(f"labels.json.avant-sqlite-{stamp}")
    try:
        shutil.copy2(LEGACY_JSON, backup)
    except OSError:
        pass

    for coll in COLLECTIONS:
        for key, value in (old.get(coll) or {}).items():
            db[coll][key] = value
    db["seen_uids"] = list(old.get("seen_uids") or [])
    db_save(db)
    with closing(_connect()) as conn:
        with conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES('json_migrated', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (stamp,),
            )
    return db


def db_load():
    """Charge la base ; crée le schéma et importe l'ancien JSON au premier démarrage."""
    db = _empty_db()
    with closing(_connect()) as conn:
        _init(conn)
        for collection, key, body in conn.execute(
                "SELECT collection, key, body FROM records"):
            if collection in db:
                try:
                    db[collection][key] = json.loads(body)
                except ValueError:
                    continue
        row = conn.execute("SELECT value FROM meta WHERE key = 'seen_uids'").fetchone()
        if row:
            try:
                db["seen_uids"] = json.loads(row[0])
            except ValueError:
                db["seen_uids"] = []
        migrated = conn.execute(
            "SELECT value FROM meta WHERE key = 'json_migrated'").fetchone()

    if not migrated and LEGACY_JSON.exists():
        db = _migrate_from_json(db)
    return db


def db_save(db):
    """Enregistre uniquement les différences : seules les lignes modifiées sont écrites."""
    wanted = {}
    for collection in COLLECTIONS:
        for key, value in (db.get(collection) or {}).items():
            wanted[(collection, str(key))] = json.dumps(value, ensure_ascii=False)

    with closing(_connect()) as conn:
        _init(conn)
        existing = {
            (collection, key): body
            for collection, key, body in conn.execute(
                "SELECT collection, key, body FROM records")
        }
        with conn:
            for (collection, key), body in wanted.items():
                if existing.get((collection, key)) != body:
                    conn.execute(
                        "INSERT INTO records(collection, key, body) VALUES(?, ?, ?) "
                        "ON CONFLICT(collection, key) DO UPDATE SET body = excluded.body",
                        (collection, key, body),
                    )
            for (collection, key) in existing:
                if (collection, key) not in wanted:
                    conn.execute(
                        "DELETE FROM records WHERE collection = ? AND key = ?",
                        (collection, key),
                    )
            conn.execute(
                "INSERT INTO meta(key, value) VALUES('seen_uids', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(db.get("seen_uids") or []),),
            )


# ---------- API enregistrement par enregistrement ----------
# Le code appelant ne manipule jamais db["labels"] / db["sales"] directement : quand la
# base évoluera encore, seules ces fonctions changeront.
def labels(db):
    return db["labels"]


def get_label(db, label_id):
    return db["labels"].get(label_id)


def put_label(db, label_id, item):
    db["labels"][label_id] = item
    return item


def del_label(db, label_id):
    return db["labels"].pop(label_id, None)


def sales(db):
    return db["sales"]


def get_sale(db, sale_id):
    return db["sales"].get(sale_id)


def put_sale(db, sale_id, item):
    db["sales"][sale_id] = item
    return item


def del_sale(db, sale_id):
    return db["sales"].pop(sale_id, None)


def completed(db):
    return db.setdefault("completed", {})
