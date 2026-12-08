"""Stockage local : chemins des données, fichier .env et base JSON.

Seul module qui connaît les chemins et le format de `data/`. Le reste de l'application
passe par l'API en bas de ce fichier, ce qui permettra de remplacer les JSON par SQLite
(Phase 4 du plan) sans toucher aux routes ni au suivi.
"""
import json
import os
import sys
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
# VINTED_DATA permet de partager une même base entre plusieurs installations, par exemple
# pour une version installée qui doit utiliser les données du partage réseau :
#   setx VINTED_DATA "\\TRUENAS\projet-documents\vinted-bordereaux\data"
DATA = Path(os.environ["VINTED_DATA"]).expanduser() if os.environ.get("VINTED_DATA") else BASE / "data"
PDFS = DATA / "pdfs"
DB = DATA / "labels.json"
SETTINGS_FILE = DATA / "settings.json"
LOG_FILE = DATA / "app.log"
PDFS.mkdir(parents=True, exist_ok=True)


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


def db_load():
    """Charge la base ; crée les sections manquantes au passage."""
    db = json.loads(DB.read_text(encoding="utf-8")) if DB.exists() else {}
    db.setdefault("labels", {})
    db.setdefault("sales", {})
    if "completed" not in db:
        # 1re ouverture après l'ajout du suivi des transactions finalisées : on relit la boîte
        # une fois, sinon les mails déjà marqués « vus » ne seraient jamais analysés.
        db["completed"] = {}
        db["seen_uids"] = []
    db.setdefault("seen_uids", [])
    return db


def db_save(db):
    DB.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- API enregistrement par enregistrement (prête pour SQLite) ----------
# Le code appelant ne manipule jamais db["labels"] / db["sales"] directement : quand la
# base passera en SQLite (Phase 4), seules ces fonctions changeront.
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
