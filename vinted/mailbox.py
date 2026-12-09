"""Boîte mail : réglages effectifs, connexion IMAP (lecture seule) et dossiers.

Les réglages viennent de data/settings.json (saisis dans l'appli) et, à défaut, des valeurs
de .env. Aucune écriture sur le serveur mail : uniquement de la lecture.
"""
import base64
import imaplib
import json
import re

from vinted.storage import ENV_DEFAULTS, SETTINGS_FILE, db_load, db_save


# ---------- réglages de la boîte mail ----------
def _first_account(db=None):
    """Premier compte enregistré (ou None) : compatibilité avec l'écran de réglages historique."""
    from vinted import accounts  # import tardif : évite un cycle storage -> mailbox -> accounts

    db = db if db is not None else db_load()
    items = accounts.list_accounts(db)
    return items[0]["id"] if items else None


def settings_load():
    """Réglages effectifs : première boîte mail enregistrée, sinon data/settings.json, sinon .env."""
    from vinted import accounts

    db = db_load()
    aid = _first_account(db)
    if aid:
        return accounts.account_cfg(db, aid)
    cfg = dict(ENV_DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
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


def settings_public(cfg=None):
    """Ce qu'on peut renvoyer au navigateur : jamais le mot de passe."""
    cfg = cfg or settings_load()
    return {
        "host": cfg["host"],
        "port": cfg["port"],
        "user": cfg["user"],
        "folder": cfg["folder"],
        "days": cfg["days"],
        "has_password": bool(cfg["password"]),
        "configured": bool(cfg["user"] and cfg["password"]),
    }


def imap_configured(cfg=None):
    cfg = cfg or settings_load()
    return bool(cfg["user"] and cfg["password"])


def settings_save(patch):
    """Enregistre les réglages de la première boîte (créée au besoin) : sans redémarrer."""
    from vinted import accounts

    db = db_load()
    aid = _first_account(db)
    if aid:
        try:
            accounts.upsert_account(db, patch, account=aid)
        except ValueError as e:
            raise ValueError(str(e))
        db_save(db)
        return accounts.account_cfg(db, aid)

    old = settings_load()
    cfg = dict(old)
    for k in ("host", "user", "folder"):
        if k in patch:
            cfg[k] = str(patch[k] or "").strip()
    if str(patch.get("password") or ""):
        cfg["password"] = str(patch["password"])
    for k, lo, hi in (("port", 1, 65535), ("days", 1, 3650)):
        if patch.get(k) not in (None, ""):
            try:
                cfg[k] = max(lo, min(hi, int(patch[k])))
            except (TypeError, ValueError):
                raise ValueError("Port ou historique invalide.")
    if not cfg["host"]:
        raise ValueError("Indique le serveur IMAP.")
    if not cfg["user"]:
        raise ValueError("Indique ton adresse e-mail.")
    cfg["folder"] = cfg["folder"] or "INBOX"
    SETTINGS_FILE.write_text(
        json.dumps({k: cfg[k] for k in ENV_DEFAULTS}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Autre compte ou autre dossier : on repart de zéro pour ne rien manquer.
    if (old["user"], old["host"], old["folder"]) != (cfg["user"], cfg["host"], cfg["folder"]):
        db = db_load()
        if db.get("seen_uids"):
            db["seen_uids"] = []
            db_save(db)
    return cfg


def imap_utf7_decode(s: str) -> str:
    """Décode les noms de dossiers IMAP (UTF-7 modifié)."""

    def repl(m):
        chunk = m.group(1)
        if not chunk:
            return "&"
        chunk = chunk.replace(",", "/")
        chunk += "=" * (-len(chunk) % 4)
        try:
            return base64.b64decode(chunk).decode("utf-16-be")
        except Exception:
            return m.group(0)

    return re.sub(r"&([^-]*)-", repl, s)


def imap_utf7_encode(s: str) -> str:
    """Encode un nom de dossier en UTF-7 modifié (ce qu'attend le serveur)."""
    out, buf = [], []

    def flush():
        if buf:
            raw = "".join(buf).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode().rstrip("=").replace("/", ",") + "-")
            buf.clear()

    for ch in s:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def mailbox_arg(name: str) -> str:
    """Argument SELECT/EXAMINE : INBOX tel quel, le reste entre guillemets."""
    name = (name or "INBOX").strip() or "INBOX"
    if name.upper() == "INBOX":
        return "INBOX"
    return '"' + imap_utf7_encode(name).replace("\\", "\\\\").replace('"', '\\"') + '"'


def imap_connect(cfg, timeout=60):
    return imaplib.IMAP4_SSL(cfg["host"], int(cfg["port"]), timeout=timeout)


def imap_error(e) -> str:
    """Message lisible : imaplib renvoie parfois b'...'."""
    msg = str(e).strip()
    m = re.fullmatch(r"b'(.*)'", msg, flags=re.S)
    if m:
        msg = m.group(1)
    return msg or "erreur inconnue"


def auth_problem(e) -> bool:
    """Vrai si l'erreur vient des identifiants (plutôt que du réseau)."""
    t = imap_error(e).lower()
    return any(w in t for w in ("auth", "login", "identif", "credential", "password", "authentifi"))


def imap_hint(e) -> str:
    """Traduit les erreurs IMAP/socket en message utile."""
    raw = imap_error(e)
    low = raw.lower()
    if "getaddrinfo" in low or "name or service not known" in low or "nodename nor servname" in low:
        return "Serveur introuvable : vérifie le nom du serveur (ex. mail.infomaniak.com)."
    if "10061" in raw or "refused" in low or "refus" in low:
        return "Connexion refusée : vérifie le serveur, le port (993 en général) et que l'IMAP est activé chez ton hébergeur."
    if "timed out" in low or "timeout" in low or "délai" in low:
        return "Le serveur ne répond pas (délai dépassé) : vérifie ta connexion Internet."
    if "certificate" in low or "certificat" in low:
        return "Le certificat SSL du serveur n'est pas valide."
    if auth_problem(e):
        return "Identifiants refusés : vérifie l'adresse et le mot de passe (souvent un mot de passe d'application)."
    return raw


def imap_folders(M):
    """Liste des dossiers sélectionnables (INBOX en premier)."""
    try:
        typ, data = M.list()
    except imaplib.IMAP4.error:
        return []
    if typ != "OK":
        return []
    names = []
    for raw in data or []:
        if not raw:
            continue
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        m = re.match(r'\((?P<flags>[^)]*)\)\s+(?P<delim>NIL|"[^"]*")\s+(?P<name>.+)$', line)
        if not m:
            continue
        if "\\noselect" in m.group("flags").lower():
            continue
        name = m.group("name").strip()
        if len(name) >= 2 and name[0] == name[-1] == '"':
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        names.append(imap_utf7_decode(name))
    names.sort(key=lambda n: (n.upper() != "INBOX", n.casefold()))
    return names[:300]
