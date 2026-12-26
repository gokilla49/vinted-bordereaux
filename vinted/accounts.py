"""Comptes de messagerie : plusieurs boîtes Vinted dans la même application.

Chaque boîte a son identifiant stable, son serveur IMAP, son dossier de travail et son
propre curseur de lecture. Les mots de passe ne sont **pas** dans la base : chaque compte a
son fichier `data/mail/<compte>/secret`, chiffré avec DPAPI (compte Windows courant) sur
Windows ; les anciens secrets en clair sont convertis automatiquement au démarrage.

Migration : au premier démarrage, l'ancien réglage unique de `data/settings.json` devient le
compte `default`, et les bordereaux/ventes existants lui sont rattachés. Rien à ressaisir.
"""
import hashlib
import re

from vinted import secrets
from vinted.storage import ENV_DEFAULTS, SETTINGS_FILE, data_dir

DEFAULT_ID = "default"
ACCOUNT_FIELDS = ("id", "label", "host", "port", "user", "folder", "days", "active", "last_sync", "last_error")


# ---------- identifiants ----------
def account_id(host, user):
    """Identifiant stable : même adresse + même serveur = même compte."""
    raw = f"{(host or '').strip().lower()}|{(user or '').strip().lower()}"
    return "a" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def _mail_dir():
    path = data_dir() / "mail"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _secret_file(account):
    """Un sous-dossier par boîte : `data/mail/<compte>/secret`.

    Un fichier directement dans `data/mail/` peut rester verrouillé sur un partage SMB
    (entrée fantôme après une erreur) ; le sous-dossier évite ce cas.
    """
    folder = _mail_dir() / account
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "secret"


def secret_get(account):
    """Mot de passe du compte en clair (chaîne vide s'il n'y en a pas ou s'il est illisible)."""
    try:
        raw = _secret_file(account).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return secrets.unprotect(raw)


def secret_set(account, password):
    """Enregistre le mot de passe dans un fichier dédié, sous data/mail/.

    Le contenu est chiffré avec DPAPI (compte Windows courant) quand c'est possible ; sinon
    (autre système, échec DPAPI) il reste en clair comme avant. Pas de modification d'ACL :
    sur un partage réseau (SMB) `icacls` casse les droits et le fichier devient illisible.
    """
    path = _secret_file(account)
    if not password:
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.write_text(secrets.protect(password), encoding="utf-8")


def migrate_secrets():
    """Chiffre les mots de passe encore en clair dans `data/mail/<compte>/secret`.

    Appelé au démarrage : sans effet sur les secrets déjà chiffrés ou si DPAPI est indisponible.
    Renvoie le nombre de fichiers convertis.
    """
    if not secrets.encryption_enabled():
        return 0
    converted = 0
    for path in _mail_dir().glob("*/secret"):
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not raw or secrets.is_encrypted(raw):
            continue
        protected = secrets.protect(raw)
        if protected == raw:
            continue  # DPAPI indisponible : on laisse en clair
        try:
            path.write_text(protected, encoding="utf-8")
            converted += 1
        except OSError:
            pass
    return converted


# ---------- stockage ----------
def _accounts(db):
    return db.setdefault("accounts", {})


def list_accounts(db):
    """Comptes triés : actifs d'abord, puis par libellé."""
    items = list(_accounts(db).values())
    items.sort(key=lambda a: (not a.get("active", True), a.get("label") or a.get("user") or ""))
    return items


def get_account(db, account):
    return _accounts(db).get(account)


def public_account(a):
    """Ce qu'on peut envoyer à l'interface : jamais le mot de passe."""
    return {
        "id": a["id"],
        "label": a.get("label") or a.get("user") or a["id"],
        "host": a.get("host", ""),
        "port": a.get("port", 993),
        "user": a.get("user", ""),
        "folder": a.get("folder", "INBOX"),
        "days": a.get("days", 90),
        "active": bool(a.get("active", True)),
        "has_password": bool(secret_get(a["id"])),
        "last_sync": a.get("last_sync"),
        "last_error": a.get("last_error"),
    }


def upsert_account(db, patch, account=None):
    """Crée ou met à jour une boîte. `patch` : label, host, port, user, password, folder, days, active.

    Renvoie le compte enregistré (dictionnaire), sans le mot de passe.
    """
    host = str(patch.get("host") or "").strip()
    user = str(patch.get("user") or "").strip()
    if not account:
        if not host or not user:
            raise ValueError("Indique le serveur IMAP et l'adresse e-mail.")
        account = account_id(host, user)
        if account in _accounts(db):
            raise ValueError("Cette boîte mail est déjà ajoutée.")
    current = _accounts(db).get(account, {"id": account, "port": 993, "folder": "INBOX",
                                         "days": 90, "active": True, "last_sync": None,
                                         "last_error": None})
    for k in ("host", "user", "folder"):
        if k in patch and patch[k] is not None:
            current[k] = str(patch[k] or "").strip()
    if "label" in patch:
        current["label"] = str(patch.get("label") or "").strip()
    for k, lo, hi in (("port", 1, 65535), ("days", 1, 3650)):
        if patch.get(k) not in (None, ""):
            try:
                current[k] = max(lo, min(hi, int(patch[k])))
            except (TypeError, ValueError):
                raise ValueError("Port ou historique invalide.")
    if "active" in patch:
        current["active"] = bool(patch["active"])
    if not current.get("host"):
        raise ValueError("Indique le serveur IMAP.")
    if not current.get("user"):
        raise ValueError("Indique l'adresse e-mail.")
    current["folder"] = current.get("folder") or "INBOX"
    current["label"] = current.get("label") or current["user"]
    if str(patch.get("password") or ""):
        secret_set(account, str(patch["password"]))
    _accounts(db)[account] = current
    return current


def remove_account(db, account):
    """Supprime la boîte (configuration + mot de passe). Les bordereaux restent, avec leur boîte d'origine."""
    _accounts(db).pop(account, None)
    try:
        _secret_file(account).unlink()
    except OSError:
        pass
    try:
        (_mail_dir() / account).rmdir()
    except OSError:
        pass


def account_cfg(db, account):
    """Réglages effectifs d'une boîte, au format attendu par le module IMAP."""
    a = _accounts(db).get(account)
    if not a:
        raise KeyError(account)
    return {
        "id": a["id"],
        "host": a.get("host", ""),
        "port": int(a.get("port", 993)),
        "user": a.get("user", ""),
        "password": secret_get(a["id"]),
        "folder": a.get("folder") or "INBOX",
        "days": int(a.get("days", 90)),
    }


def active_accounts(db):
    return [a for a in list_accounts(db) if a.get("active", True)]


# ---------- migration de l'ancienne configuration unique ----------
def _legacy_settings():
    """Ancien réglage (settings.json), complété par les valeurs du .env."""
    cfg = dict(ENV_DEFAULTS)
    try:
        import json
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        saved = {}
    if isinstance(saved, dict):
        for k in ("host", "user", "password", "folder"):
            if isinstance(saved.get(k), str):
                cfg[k] = saved[k]
        for k in ("port", "days"):
            try:
                if saved.get(k) not in (None, ""):
                    cfg[k] = int(saved[k])
            except (TypeError, ValueError):
                pass
    return cfg


def ensure_default_account(db):
    """Crée le compte `default` depuis l'ancienne configuration, une seule fois.

    Répare aussi un compte `default` dont le mot de passe n'a pas pu être écrit lors d'un
    premier essai. Renvoie True si la base a été modifiée. Aucun doublon si des comptes existent.
    """
    accounts = _accounts(db)
    cfg = _legacy_settings()
    if accounts:
        default = accounts.get(DEFAULT_ID)
        if default and not secret_get(DEFAULT_ID) and cfg.get("user") == default.get("user") \
                and cfg.get("password"):
            secret_set(DEFAULT_ID, cfg["password"])
            return True
        return False
    if not (cfg.get("user") and cfg.get("password")):
        return False
    account = dict(id=DEFAULT_ID, label=cfg.get("user", ""), host=cfg["host"],
                   port=int(cfg["port"]), user=cfg["user"], folder=cfg["folder"],
                   days=int(cfg["days"]), active=True, last_sync=None, last_error=None)
    accounts[DEFAULT_ID] = account
    secret_set(DEFAULT_ID, cfg["password"])
    # Les bordereaux et ventes déjà en base appartiennent à cette boîte.
    for collection in ("labels", "sales", "completed"):
        for item in (db.get(collection) or {}).values():
            if isinstance(item, dict):
                item.setdefault("account", DEFAULT_ID)
    return True


def label_for(db, account):
    """Nom lisible d'une boîte (pour l'affichage)."""
    a = _accounts(db).get(account)
    if not a:
        return account or ""
    return a.get("label") or a.get("user") or a["id"]
