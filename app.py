#!/usr/bin/env python3
"""Vinted bordereaux + ventes : lit les mails Vinted de ta boîte (IMAP, lecture seule) ou des .eml déposés.

- mails « Bordereau d'envoi Vinted »  -> PDF + article, regroupement et fusion
- mails « Ton article s'est vendu ! » -> prix, date, photo ; tu saisis tes coûts, l'appli calcule bénéfices et stats
- mails « La transaction est finalisée » -> confirment la vente (n° de transaction + montant) : seule une vente
  confirmée entre dans le CA ; sans confirmation après 14 jours, la vente est comptée « annulée »
- suivi de colis : le transporteur est déduit du n° de suivi (Colissimo, Chronopost, Mondial Relay, Vinted Go)
  et son service public est interrogé (sans compte ni clé) pour savoir si le colis est parti ; un bordereau
  peut aussi être marqué « envoyé » à la main. Les deux font passer la commande en « envoyés ».
- la boîte mail se configure depuis l'appli (page Réglages) : adresse, mot de passe, serveur, dossier,
  test de connexion ; les réglages s'appliquent immédiatement, sans redémarrer.
- un bouton « Redémarrer l'application » relance le serveur depuis l'interface.

Tout reste en local (127.0.0.1). Aucune connexion à Vinted.
"""
import argparse
import base64
import csv
import email
import hashlib
import html
import imaplib
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
from pypdf import PdfReader, PdfWriter
from werkzeug.serving import make_server

BASE = Path(__file__).parent
DATA = BASE / "data"
PDFS = DATA / "pdfs"
DB = DATA / "labels.json"
SETTINGS_FILE = DATA / "settings.json"
LOG_FILE = DATA / "app.log"
PDFS.mkdir(parents=True, exist_ok=True)

APP_VERSION = "2.2"
SERVER_PORT = 5173
SERVER = None  # rempli par main() : sert au redémarrage depuis l'interface
STARTED_AT = datetime.now()
_restart_lock = threading.Lock()
_restarting = [False]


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


def _env_int(name, default):
    try:
        return int(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default


# Valeurs de départ : .env (facultatif) ou défauts raisonnables.
# Elles servent de base ; ce qui est enregistré depuis l'appli (data/settings.json) prend le dessus.
ENV_DEFAULTS = {
    "host": os.environ.get("IMAP_HOST", "mail.infomaniak.com").strip(),
    "port": _env_int("IMAP_PORT", 993),
    "user": os.environ.get("IMAP_USER", "").strip(),
    "password": os.environ.get("IMAP_PASSWORD", ""),
    "folder": os.environ.get("IMAP_FOLDER", "INBOX").strip() or "INBOX",
    "days": _env_int("SYNC_SINCE_DAYS", 90),
}

# Délai (jours après la vente) au-delà duquel l'absence de mail « La transaction est finalisée »
# fait considérer la vente comme annulée. Surchargeable par la variable d'environnement.
CONFIRM_DELAY_DAYS = _env_int("CONFIRM_DELAY_DAYS", 14)

app = Flask(__name__, static_folder=str(BASE / "static"))


# ---------- stockage ----------
def db_load():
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


# ---------- réglages de la boîte mail ----------
def settings_load():
    """Réglages effectifs : data/settings.json s'il existe, sinon les valeurs de .env."""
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
    """Enregistre les réglages : pris en compte tout de suite, sans redémarrer."""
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


# ---------- outils de parsing ----------
def norm_key(title: str) -> str:
    """Clé de regroupement : minuscules, sans accents, ponctuation normalisée."""
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def html_to_lines(h: str):
    h = re.sub(r"(?is)<(script|style).*?</\1>", "", h)
    txt = re.sub(r"<[^>]+>", "\n", h)
    txt = html.unescape(txt).replace("\xa0", " ").replace(" ", " ").replace("​", "")
    return [re.sub(r"\s+", " ", l).strip() for l in txt.splitlines() if l.strip()]


def body_lines(msg):
    body = msg.get_body(preferencelist=("html", "plain"))
    if body is None:
        return [], ""
    content = body.get_content()
    if "<" in content:
        return html_to_lines(content), content
    return [l.strip() for l in content.splitlines() if l.strip()], content


def parse_deadline(s: str):
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})\s+(\d{1,2})\s*h\s*(\d{2})", s or "")
    if not m:
        return None
    d, mo, y, h, mi = map(int, m.groups())
    return datetime(y, mo, d, h, mi).isoformat()


def parse_price(s: str):
    """'10,00 €' -> 10.0 ; '1 234,50 €' -> 1234.5 ; sinon None."""
    s = s.strip()
    m = re.match(r"^(\d[\d ]*(?:[.,]\d{1,2})?)\s*€$", s)
    if not m:
        return None
    num = m.group(1).replace(" ", "")
    if "," in num:
        num = num.replace(".", "").replace(",", ".")
    return float(num)


def msg_dt(msg):
    """Date du mail, en heure locale de ton PC, sans fuseau (ISO)."""
    try:
        dt = parsedate_to_datetime(str(msg.get("Date")))
        return dt.astimezone().replace(tzinfo=None).isoformat(timespec="minutes")
    except Exception:
        return None


# ---------- mail « bordereau » ----------
def parse_label(msg):
    """Retourne (infos, pdf_bytes) ou None si ce n'est pas un bordereau Vinted."""
    subject = str(msg.get("Subject", ""))
    if "bordereau" not in subject.lower() or "vinted" not in subject.lower():
        return None

    lines, _ = body_lines(msg)
    fields = {}
    for i, line in enumerate(lines):
        if line.endswith(":") and i + 1 < len(lines):
            fields[line.rstrip(":").strip().lower()] = lines[i + 1]

    def pick(*names):
        for n in names:
            for k, v in fields.items():
                if n in k:
                    return v
        return ""

    article = pick("article")
    if not article:
        m = re.search(r"pour (.+)$", re.sub(r"\s+", " ", subject))
        article = m.group(1).strip() if m else "(article inconnu)"

    pdf = pdf_name = None
    for part in msg.iter_attachments():
        if part.get_content_type() == "application/pdf" or (part.get_filename() or "").lower().endswith(".pdf"):
            pdf = part.get_payload(decode=True)
            pdf_name = part.get_filename()
            break
    if pdf is None:
        return None

    txn = pick("transaction")
    if not txn and pdf_name:
        m = re.search(r"(\d{6,})", pdf_name)
        txn = m.group(1) if m else ""
    tracking = pick("suivi")
    if not txn:
        txn = tracking or hashlib.sha1(subject.encode()).hexdigest()[:10]

    deadline_raw = pick("envoyer avant")
    info = {
        "id": txn,
        "article": article,
        "group": norm_key(article),
        "weight": pick("format du colis"),
        "tracking": tracking,
        "deadline": parse_deadline(deadline_raw),
        "deadline_raw": deadline_raw,
        "transaction": txn,
        "mail_date": str(msg.get("Date", "")),
        "pdf": f"{txn}.pdf",
    }
    return info, pdf


def store_label(info, pdf, db):
    (PDFS / info["pdf"]).write_bytes(pdf)
    new = info["id"] not in db["labels"]
    db["labels"][info["id"]] = info
    return new


# ---------- mail « article vendu » ----------
USER_FIELDS = ("cost_purchase", "cost_shipping", "cost_other", "listed_at", "note")


def parse_sales(msg):
    """Retourne une liste de ventes (un mail peut en contenir plusieurs)."""
    subject = str(msg.get("Subject", "")).lower()
    lines, raw = body_lines(msg)
    start = next((i for i, l in enumerate(lines) if re.search(r"\b(a|ont) achet", l)), None)
    if start is None:
        return []
    if "vendu" not in subject and "achet" not in subject and "commande" not in subject:
        return []

    # photos : <img src="...vinted.net..." alt="Titre">
    photos = {}
    for tag in re.findall(r"<img\b[^>]*>", raw, flags=re.I):
        src = re.search(r'src="([^"]+)"', tag)
        alt = re.search(r'alt="([^"]*)"', tag)
        if src and alt and "vinted.net" in src.group(1):
            photos[html.unescape(alt.group(1)).strip()] = html.unescape(src.group(1))

    items = []
    for i in range(start + 1, len(lines)):
        l = lines[i]
        if l.lower().startswith(("nous transf", "expédie", "expedie")):
            break
        p = parse_price(l)
        if p is not None and i - 1 > start and parse_price(lines[i - 1]) is None:
            items.append((lines[i - 1], p))

    base = hashlib.sha1(str(msg.get("Message-ID", subject + str(msg.get("Date")))).encode()).hexdigest()[:10]
    sold_at = msg_dt(msg)
    sales = []
    for idx, (title, price) in enumerate(items):
        sales.append({
            "id": f"s{base}{idx}",
            "article": title,
            "group": norm_key(title),
            "price": price,
            "sold_at": sold_at,
            "photo": photos.get(title),
            **{k: None for k in USER_FIELDS},
        })
    return sales


def store_sale(s, db):
    old = db["sales"].get(s["id"])
    if old:  # une re-synchro ne doit jamais écraser tes coûts
        for k in USER_FIELDS:
            s[k] = old.get(k)
    db["sales"][s["id"]] = s
    return old is None


# ---------- mail « La transaction est finalisée » ----------
def parse_completed(msg):
    """Retourne {id, article, amount, date…} si c'est un mail de transaction finalisée, sinon None.

    Ce mail est la seule preuve que l'acheteur a reçu et accepté la commande : il contient le
    n° de transaction (le même que sur le bordereau), l'article, le montant et la date.
    """
    subject = str(msg.get("Subject", ""))
    subj = unicodedata.normalize("NFKD", subject).encode("ascii", "ignore").decode().lower()
    if "transaction" not in subj or "finalis" not in subj:
        return None

    lines, _ = body_lines(msg)
    text = "\n".join(lines)

    m = re.search(r"transaction\s*:\s*#?\s*(\d{6,})", text, re.I)
    if not m:
        m = re.search(r"#\s*(\d{8,})", text)
    txn = m.group(1) if m else ""
    if not txn:  # sans numéro, impossible de rapprocher la vente : on ignore ce mail
        return None

    a = re.search(r"La vente de\s+(.+?)\s+a\s+été\s+réalisée", text)
    article = a.group(1).strip() if a else ""

    p = re.search(r"Montant de la commande[\s:]*([\d\s.,]+?)\s*€", text)
    amount = parse_price(p.group(1).strip() + " €") if p else None

    d = re.search(r"Date\s*:\s*(\d{2}/\d{2}/\d{4}\s+\d{1,2}\s*h\s*\d{2})", text)
    date = parse_deadline(d.group(1)) if d else None

    return {
        "id": txn,
        "article": article,
        "group": norm_key(article),
        "amount": amount,
        "date": date,
        "mail_date": str(msg.get("Date", "")),
    }


def store_completed(c, db):
    new = c["id"] not in db["completed"]
    db["completed"][c["id"]] = c
    return new


def ingest(msg, db):
    """Traite un mail (bordereau, vente ou finalisation).

    Retourne (bordereaux_nouveaux, ventes_nouvelles, finalisations_nouvelles, reconnu)."""
    lab = parse_label(msg)
    if lab:
        return (1 if store_label(*lab, db) else 0), 0, 0, True
    done = parse_completed(msg)
    if done:
        return 0, 0, (1 if store_completed(done, db) else 0), True
    sales = parse_sales(msg)
    if sales:
        return 0, sum(1 for s in sales if store_sale(s, db)), 0, True
    return 0, 0, 0, False


# ---------- liaison vente <-> bordereau ----------
def label_dt(l):
    try:
        return parsedate_to_datetime(l["mail_date"]).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def sale_label_links(db):
    """Associe vente et bordereau du même article, dans l'ordre chronologique."""
    gs, gl, links = {}, {}, {}
    for s in db["sales"].values():
        gs.setdefault(s["group"], []).append(s)
    for l in db["labels"].values():
        gl.setdefault(l["group"], []).append(l)
    for g, ss in gs.items():
        ss = sorted(ss, key=lambda s: s["sold_at"] or "")
        free = list(ss)
        for l in sorted(gl.get(g, []), key=lambda l: label_dt(l) or datetime.max):
            ldt = label_dt(l)
            # le bordereau est demandé après la vente : on prend la plus ancienne vente encore sans bordereau
            cand = next((s for s in free if not (ldt and s["sold_at"]) or
                         datetime.fromisoformat(s["sold_at"]) <= ldt), None)
            if cand:
                free.remove(cand)
                links[cand["id"]] = l
    return links


# ---------- statut des ventes : finalisée / en attente / annulée ----------
STATUS_CONFIRMED = "confirmee"
STATUS_PENDING = "attente"
STATUS_CANCELLED = "annulee"


# ---------- catégorie des bordereaux : à envoyer / envoyés / terminés ----------
LAB_TO_SEND = "A_ENVOYER"
LAB_SENT = "ENVOYE"
LAB_FINISHED = "TERMINE"
LAB_CANCELLED = "ANNULE"

# ordre d'affichage : le travail à faire d'abord, puis les commandes terminées
LAB_CATEGORIES = (
    (LAB_TO_SEND, "À envoyer", "Pas encore d'envoi confirmé : dépose le colis, ou marque-le envoyé à la main."),
    (LAB_SENT, "Envoyés — commande en cours", "Colis parti (suivi du transporteur ou marquage manuel), transaction pas encore finalisée : Vinted attend la réception par l'acheteur."),
    (LAB_FINISHED, "Commandes terminées", "La transaction est finalisée : colis reçu et accepté par l'acheteur."),
    (LAB_CANCELLED, "Commandes annulées", f"Pas de finalisation dans le délai ({CONFIRM_DELAY_DAYS} j) : la vente est considérée annulée."),
)
LAB_TITLES = {key: title for key, title, _ in LAB_CATEGORIES}


# ---------- suivi de colis ----------
# Vinted n'envoie aucun mail « colis déposé ». Deux sources suffisent à classer un bordereau
# en « envoyé » sans intervention : le marquage manuel (bouton) et le suivi du transporteur.
# Les n° de suivi de boutiques Vinted France sont de forme connue (Colissimo, Chronopost,
# Mondial Relay, Vinted Go) : on déduit le transporteur du numéro, puis on interroge son
# service public de suivi. Mondial Relay n'expose aucun service public sans compte : pour lui,
# on garde un lien direct et le marquage manuel.
CARRIERS = {
    "colissimo": {"label": "Colissimo / La Poste",
                  "url": "https://www.laposte.fr/outils/suivre-vos-envois?code={n}"},
    "chronopost": {"label": "Chronopost",
                   "url": "https://www.chronopost.fr/tracking-no-cms/suivi-page?listeNumeros={n}&langue=fr"},
    "mondial_relay": {"label": "Mondial Relay",
                      "url": "https://www.mondialrelay.fr/suivi-de-colis?numeroExpedition={n}"},
    "vinted_go": {"label": "Vinted Go",
                  "url": "https://www.vintedgo.com/fr/tracking?trackingNumber={n}"},
    "gls": {"label": "GLS", "url": "https://gls-group.eu/FR/fr/suivi-de-colis?match={n}"},
    "dpd": {"label": "DPD", "url": "https://www.dpd.fr/trace/{n}"},
    "ups": {"label": "UPS", "url": "https://www.ups.com/track?loc=fr_FR&tracknum={n}"},
    "relais_colis": {"label": "Relais Colis", "url": "https://www.relaiscolis.com/suivi?numExpedition={n}"},
    "colis_prive": {"label": "Colis Privé",
                    "url": "https://www.colisprive.fr/moncolis/pages/detailColis.aspx?numColis={n}"},
    "inconnu": {"label": "Transporteur inconnu", "url": ""},
}

# Formes reconnues, de la plus sûre à la plus floue (calibrées sur les bordereaux réels) :
#   Vinted Go    1789990388033737 (16 chiffres commençant par 17/18)
#   Chronopost   XW574972599TS, ZU000088475JF (2 lettres + 9 chiffres + TS/JF/JB)
#   Colissimo    8B00157729977, 8E00019876153 (chiffre + lettre + 11 chiffres)
#   Mondial Relay 74713732 (8 chiffres)
CARRIER_PATTERNS = (
    ("ups", r"^1Z[0-9A-Z]{16}$"),
    ("vinted_go", r"^1[78]\d{14}$"),
    ("chronopost", r"^(?:XW|XU|XR|XT|XY|PZ)\d{9}[A-Z]{2}$"),
    ("chronopost", r"^[A-Z]{2}\d{9}(?:TS|JF|JB)$"),
    ("colissimo", r"^\d[A-Z]\d{11}$"),
    ("colissimo", r"^(?!(?:XW|XU|XR|XT|XY|PZ))[A-Z]{2}\d{9}FR$"),
    ("mondial_relay", r"^\d{8}$"),
    ("dpd", r"^\d{14}$"),
    ("gls", r"^\d{11,12}$"),
)

TRACKING_CREATED = "etiquette"
TRACKING_SHIPPED = "pris_en_charge"
TRACKING_TRANSIT = "en_transit"
TRACKING_DELIVERY = "en_livraison"
TRACKING_PICKUP = "en_point"
TRACKING_DELIVERED = "livre"
TRACKING_UNVERIFIABLE = "non_verifiable"
TRACKING_UNKNOWN = "inconnu"
TRACKING_ERROR = "erreur"

# états qui prouvent que le colis est parti : la commande passe en « envoyé »
TRACKING_SHIPPED_STATES = {TRACKING_SHIPPED, TRACKING_TRANSIT, TRACKING_DELIVERY,
                           TRACKING_PICKUP, TRACKING_DELIVERED}
TRACKING_STATE_LABELS = {
    TRACKING_CREATED: "étiquette créée",
    TRACKING_SHIPPED: "pris en charge",
    TRACKING_TRANSIT: "en transit",
    TRACKING_DELIVERY: "en cours de livraison",
    TRACKING_PICKUP: "en point de retrait",
    TRACKING_DELIVERED: "livré",
    TRACKING_UNVERIFIABLE: "suivi non vérifiable",
    TRACKING_UNKNOWN: "suivi introuvable",
    TRACKING_ERROR: "suivi indisponible",
}

TRACKING_TIMEOUT = 8
LAPOSTE_API = "https://www.laposte.fr/ssu/sun/back/suivi-unifie/{n}?lang=fr"
VINTEDGO_API = "https://carrier.vintedgo.com/public/v3/tracking_events/{n}"
TRACKING_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")


def norm_tracking(value) -> str:
    """N° de suivi normalisé : majuscules, sans espaces ni tirets."""
    return re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()


def carrier_detect(tracking) -> str:
    """Transporteur déduit du seul numéro de suivi (jamais None : 'inconnu' à défaut)."""
    num = norm_tracking(tracking)
    if not num:
        return "inconnu"
    for code, pattern in CARRIER_PATTERNS:
        if re.match(pattern, num):
            return code
    return "inconnu"


def label_carrier(lab) -> str:
    """Transporteur effectif : celui choisi à la main s'il y en a un, sinon la détection."""
    chosen = str(lab.get("carrier") or "").strip()
    if chosen in CARRIERS:
        return chosen
    return carrier_detect(lab.get("tracking"))


def tracking_url(carrier, tracking) -> str:
    num = norm_tracking(tracking)
    tpl = CARRIERS.get(carrier, {}).get("url") or ""
    return tpl.format(n=urllib.parse.quote(num)) if tpl and num else ""


def tracking_shipped(state) -> bool:
    """Vrai si l'état du suivi prouve que le colis est parti."""
    return bool(state) and state.get("state") in TRACKING_SHIPPED_STATES


def _tracking_get(url, timeout=TRACKING_TIMEOUT):
    """GET minimal pour les services de suivi publics.

    laposte.fr présente une chaîne de certificats que Python refuse (OpenSSL) alors que les
    navigateurs l'acceptent : on retente sans vérification pour ces pages publiques
    (aucune donnée personnelle, aucun identifiant transmis).
    """
    req = urllib.request.Request(url, headers={
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": url.split("?", 1)[0],
        "User-Agent": TRACKING_UA,
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.URLError as e:
        if "certificate" not in str(e).lower():
            raise
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return json.loads(r.read().decode("utf-8", "replace"))


def _state_from_fr(text) -> str:
    """Traduit un libellé de suivi français en état normalisé."""
    t = norm_key(text)
    if "livraison effectuee" in t or re.search(r"\blivre\b", t) or "remis au destinataire" in t:
        return TRACKING_DELIVERED
    if "point de retrait" in t or "disponible" in t or "mis a disposition" in t:
        return TRACKING_PICKUP
    if "en cours de livraison" in t:
        return TRACKING_DELIVERY
    if "en traitement" in t or re.search(r"\btri\b", t) or "transit" in t or "achemin" in t:
        return TRACKING_TRANSIT
    if "pris en charge" in t or "depose" in t:
        return TRACKING_SHIPPED
    if "prepar" in t or "bientot" in t or "etiquette" in t:
        return TRACKING_CREATED
    return TRACKING_UNKNOWN


def _result(state, label, date, provider, product="", events=None, final=False):
    return {"state": state, "label": label or "", "date": date, "provider": provider,
            "product": product, "events": events or [], "final": bool(final)}


def laposte_tracking(tracking):
    """Suivi La Poste (Colissimo et Chronopost) : flux public sans clé utilisé par laposte.fr."""
    num = norm_tracking(tracking)
    data = _tracking_get(LAPOSTE_API.format(n=urllib.parse.quote(num)))
    if not isinstance(data, list) or not data:
        return _result(TRACKING_UNKNOWN, "", None, "laposte")
    entry = next((x for x in data if isinstance(x, dict)
                  and norm_tracking((x.get("shipment") or {}).get("idShip")) == num), None)
    if not entry:
        entry = data[0] if isinstance(data[0], dict) else None
    if not entry:
        return _result(TRACKING_UNKNOWN, "", None, "laposte")
    ship = entry.get("shipment") or {}
    events = [e for e in (ship.get("event") or []) if isinstance(e, dict)]
    if not events:
        return _result(TRACKING_CREATED, "Étiquette créée", ship.get("entryDate"), "laposte",
                       product=ship.get("product", ""), final=bool(ship.get("isFinal")))
    # les événements arrivent du plus récent au plus ancien
    latest = events[0]
    label = str(latest.get("label") or "").strip()
    state = _state_from_fr(label)
    if state == TRACKING_UNKNOWN and ship.get("isFinal"):
        state = TRACKING_DELIVERED
    return _result(state, label, latest.get("date"), "laposte",
                   product=ship.get("product", ""),
                   events=[{"date": e.get("date"), "label": e.get("label")} for e in events[:8]],
                   final=bool(ship.get("isFinal")))


VINTEDGO_STATES = {
    "created": TRACKING_CREATED,
    "shipped": TRACKING_SHIPPED,
    "in_transit": TRACKING_TRANSIT,
    "ready_for_pickup": TRACKING_PICKUP,
    "delivered": TRACKING_DELIVERED,
}


def vintedgo_tracking(tracking):
    """Suivi Vinted Go : flux public appelé par vintedgo.com/tracking."""
    num = norm_tracking(tracking)
    data = _tracking_get(VINTEDGO_API.format(n=urllib.parse.quote(num)))
    events = [e for e in ((data or {}).get("tracking_events") or []) if isinstance(e, dict)]
    if not events:
        return _result(TRACKING_UNKNOWN, "", None, "vintedgo")
    latest = events[0]  # du plus récent au plus ancien
    state = VINTEDGO_STATES.get(str(latest.get("group") or "").lower(), TRACKING_UNKNOWN)
    return _result(state, str(latest.get("message") or ""), latest.get("timestamp"), "vintedgo",
                   events=[{"date": e.get("timestamp"), "label": e.get("message")} for e in events[:8]],
                   final=state == TRACKING_DELIVERED)


# seuls ces transporteurs ont un flux public exploitable sans compte
TRACKING_PROVIDERS = {
    "colissimo": laposte_tracking,
    "chronopost": laposte_tracking,
    "colis_prive": laposte_tracking,
    "vinted_go": vintedgo_tracking,
}


def tracking_check(lab, now=None):
    """Interroge le transporteur pour un bordereau et mémorise le résultat dans le bordereau."""
    now = now or datetime.now()
    num = norm_tracking(lab.get("tracking"))
    carrier = label_carrier(lab)
    checked_at = now.isoformat(timespec="minutes")
    if not num:
        result = _result(TRACKING_UNVERIFIABLE, "Aucun n° de suivi", None, "")
    elif carrier not in TRACKING_PROVIDERS:
        result = _result(TRACKING_UNVERIFIABLE,
                         f"{CARRIERS[carrier]['label']} : pas de suivi public sans compte", None, "")
    else:
        try:
            result = TRACKING_PROVIDERS[carrier](num)
        except urllib.error.HTTPError as e:
            unknown = e.code in (400, 404)
            result = _result(TRACKING_UNKNOWN if unknown else TRACKING_ERROR,
                             "Numéro inconnu du transporteur" if unknown else str(e)[:160], None, carrier)
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            result = _result(TRACKING_ERROR, str(e)[:160], None, carrier)
    result["carrier"] = carrier
    result["checked_at"] = checked_at
    lab["tracking_state"] = result
    lab["tracking_at"] = checked_at
    return result


def tracking_age_hours(lab, now=None):
    """Heures depuis la dernière vérification du suivi (None si jamais vérifié)."""
    now = now or datetime.now()
    raw = lab.get("tracking_at")
    if not raw:
        return None
    try:
        return (now - datetime.fromisoformat(raw)).total_seconds() / 3600
    except ValueError:
        return None


def tracking_refresh(db, ids=None, limit=40, now=None, min_age_hours=1, since=None):
    """Vérifie le suivi des bordereaux qui ont un n° et ne sont pas encore terminés.

    Sans `ids` (vérification globale), on ne réinterroge pas ce qui a été vérifié il y a moins
    d'une heure, ni les colis déjà livrés : on commence par les bordereaux jamais vérifiés,
    puis par les plus anciennes vérifications.

    `since` (chaîne « AAAA-MM-JJ HH:MM ») : fenêtre de détection du passage automatique. Un
    changement survenu peut alors être signalé même si le passage précédent vient d'écrire
    l'état (le premier passage après démarrage remonte toute la fenêtre).
    """
    now = now or datetime.now()
    since_dt = None
    if since:
        try:
            since_dt = datetime.fromisoformat(since)
        except ValueError:
            since_dt = None
    wanted = set(ids) if ids else None
    done_txns = set(db["completed"])
    todo = []
    for lid, lab in db["labels"].items():
        if wanted is not None and lid not in wanted:
            continue
        if not norm_tracking(lab.get("tracking")):
            continue
        if (lab.get("transaction") or lid) in done_txns:
            continue  # déjà finalisé : le suivi n'apporte plus rien
        state = (lab.get("tracking_state") or {}).get("state")
        if wanted is None:
            if state == TRACKING_DELIVERED:
                continue
            age = tracking_age_hours(lab, now)
            if age is not None and age < min_age_hours:
                continue
        todo.append((tracking_age_hours(lab, now), lab))
    # les jamais vérifiés d'abord, puis les vérifications les plus anciennes
    todo.sort(key=lambda item: (item[0] is not None, item[0] or 0))
    todo = [lab for _, lab in todo][:max(1, limit)]
    if not todo:
        return {"checked": 0, "shipped": 0, "errors": [], "results": [], "moved": [], "moved_states": []}

    results, errors, moved, moved_states = [], [], [], []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for lab, res in zip(todo, pool.map(lambda l: tracking_check(l, now), todo)):
            old = (lab.get("tracking_state") or {}).get("state")
            new = res.get("state")
            was_shipped = tracking_shipped({"state": old})
            is_shipped = tracking_shipped(res)
            results.append({"id": lab["id"], "state": new, "label": res.get("label"),
                            "date": res.get("date"), "carrier": res.get("carrier")})
            if is_shipped and not was_shipped:
                moved.append(lab["id"])  # le colis vient de partir : la commande change de catégorie
            elif old != new and new not in (TRACKING_ERROR, TRACKING_UNKNOWN):
                moved_states.append({"id": lab["id"], "from": old, "to": new})
            elif since_dt is not None and is_shipped:
                # état déjà écrit par un passage très récent : on sait quand le colis est parti
                when = res.get("date") or lab.get("tracking_at")
                if when:
                    moved.append(lab["id"])  # le colis est parti : c'est ce qu'on annonce
            if new in (TRACKING_ERROR, TRACKING_UNKNOWN):
                errors.append({"id": lab["id"], "error": res.get("label")})
    return {"checked": len(results), "shipped": sum(1 for r in results if tracking_shipped(r)),
            "errors": errors, "results": results, "moved": moved, "moved_states": moved_states}


def label_categories(db, now=None):
    """Range chaque bordereau dans une et une seule catégorie (source de /api/labels).

    Un bordereau n'a pas de statut à lui : la preuve d'achèvement est le mail « La transaction est
    finalisée », qui porte le même n° de transaction que le bordereau. D'où, dans l'ordre :

    1. ce n° est arrivé -> « commande terminée » (date de finalisation) ;
    2. tu as marqué le colis comme envoyé (bouton) -> « envoyé — commande en cours » ;
    3. le suivi du transporteur prouve le départ (déposé, en transit, livré) -> « envoyé » ;
    4. la vente rattachée est annulée (aucune finalisation après CONFIRM_DELAY_DAYS) -> « annulée » ;
    5. la date limite d'envoi n'est pas passée -> « à envoyer » ;
    6. la date limite est passée sans finalisation -> « envoyé — commande en cours ».

    Le marquage manuel et le suivi passent avant « annulée » : un colis réellement parti ne doit pas
    disparaître dans les annulées parce que l'acheteur n'a jamais finalisé. Vinted n'envoie aucun
    mail « colis déposé » : sans ces deux signaux, la date limite est le seul indice côté envoi.
    """
    now = now or datetime.now()
    links = sale_label_links(db)
    statuses = sale_statuses(db, now)
    status_by_sale = {}
    for sid, st in statuses.items():
        status_by_sale[sid] = st
    sale_by_txn = {lab["id"]: sid for sid, lab in links.items() if lab}
    rows = []
    for lid, lab in db["labels"].items():
        sid = sale_by_txn.get(lid)
        st = status_by_sale.get(sid) or {}
        track = lab.get("tracking_state") or {}
        # 1. finalisation : le n° du bordereau, ou celui qu'a retenu la vente rattachée
        done = db["completed"].get(lab.get("transaction") or lid)
        if not done and st.get("source") == "transaction":
            done = db["completed"].get(st.get("txn"))
        if done:
            cat, since, source = LAB_FINISHED, (done.get("date") or done.get("mail_date")), "finalisation"
        elif lab.get("manual_sent_at"):
            cat, since, source = LAB_SENT, lab["manual_sent_at"], "manuel"
        elif tracking_shipped(track):
            cat, since, source = LAB_SENT, (track.get("date") or lab.get("tracking_at")), "suivi"
        elif st.get("status") == STATUS_CANCELLED:
            cat, since, source = LAB_CANCELLED, None, None
        else:
            try:
                limit = datetime.fromisoformat(lab["deadline"]) if lab.get("deadline") else None
            except ValueError:
                limit = None
            if limit is None or limit > now:
                cat, since, source = LAB_TO_SEND, None, None
            else:
                # ISO 8601 : un datetime serait sérialisé en HTTP-date (« Mon, 02 Mar… ») par Flask
                cat, since, source = LAB_SENT, limit.isoformat(timespec="minutes"), "delai"
        rows.append((cat, lab, since, source))
    rank = {key: n for n, (key, _, _) in enumerate(LAB_CATEGORIES)}
    out = []
    for cat, lab, since, source in rows:
        carrier = label_carrier(lab)
        track = lab.get("tracking_state") or {}
        row = dict(lab)
        row.update({
            "category": cat,
            "category_label": LAB_TITLES[cat],
            "category_index": rank[cat],
            "since": since,
            "sent_source": source,
            "sent_at": since if cat == LAB_SENT else None,
            "manual_sent_at": lab.get("manual_sent_at"),
            "carrier": carrier,
            "carrier_label": CARRIERS[carrier]["label"],
            "tracking_url": tracking_url(carrier, lab.get("tracking")),
            "tracking_state_label": TRACKING_STATE_LABELS.get(track.get("state"), ""),
            "tracking_state": {
                "state": track.get("state"),
                "label": track.get("label"),
                "date": track.get("date"),
                "checked_at": track.get("checked_at") or lab.get("tracking_at"),
                "carrier": track.get("carrier") or carrier,
                "final": bool(track.get("final")),
                "events": (track.get("events") or [])[:5],
            } if track else None,
        })
        out.append(row)
    out.sort(key=lambda r: (r["category_index"], r.get("deadline") or "9999"))
    return out


def sale_statuses(db, now=None):
    """Statut de chaque vente, d'après les mails « La transaction est finalisée ».

    1. chaîne fiable : vente -> bordereau -> n° de transaction -> mail de finalisation ;
    2. rapprochement de secours (bordereau absent de la boîte) : même montant, finalisation
       postérieure à la vente, et un seul candidat possible ;
    3. sinon « en attente » tant que CONFIRM_DELAY_DAYS n'est pas dépassé, « annulée » ensuite.
    """
    now = now or datetime.now()
    links = sale_label_links(db)
    completed = db["completed"]
    used, out = set(), {}

    for s in db["sales"].values():
        lab = links.get(s["id"]) or {}
        txn = lab.get("transaction") or lab.get("id") or ""
        c = completed.get(txn) if txn else None
        if c:
            used.add(txn)
            out[s["id"]] = {"status": STATUS_CONFIRMED, "source": "transaction",
                            "completed_at": c.get("date") or c.get("mail_date"), "txn": txn}

    for s in db["sales"].values():
        if s["id"] in out or s["id"] in links or not s.get("sold_at") or s.get("price") is None:
            # une vente avec bordereau a un n° de transaction : seul ce n° peut la confirmer
            continue
        try:
            sold = datetime.fromisoformat(s["sold_at"])
        except ValueError:
            continue
        cands = []
        for k, c in completed.items():
            if k in used or c.get("amount") is None or c.get("date") is None:
                continue
            if abs(c["amount"] - s["price"]) > 0.001:
                continue
            try:
                dt = datetime.fromisoformat(c["date"])
            except ValueError:
                continue
            if 0 <= (dt - sold).total_seconds() <= CONFIRM_DELAY_DAYS * 86400:
                cands.append((dt, k, c))
        if len(cands) == 1:  # un seul candidat : pas de risque de confondre deux ventes
            dt, k, c = cands[0]
            used.add(k)
            out[s["id"]] = {"status": STATUS_CONFIRMED, "source": "montant",
                            "completed_at": c["date"], "txn": k}

    for s in db["sales"].values():
        if s["id"] in out:
            continue
        days = None
        if s.get("sold_at"):
            try:
                days = (now - datetime.fromisoformat(s["sold_at"])).total_seconds() / 86400
            except ValueError:
                days = None
        status = STATUS_CANCELLED if days is not None and days > CONFIRM_DELAY_DAYS else STATUS_PENDING
        out[s["id"]] = {"status": status, "source": None, "completed_at": None, "txn": None}

    for sid, st in out.items():
        sold = db["sales"][sid].get("sold_at")
        try:
            st["days_since"] = round((now - datetime.fromisoformat(sold)).total_seconds() / 86400, 1) if sold else None
        except ValueError:
            st["days_since"] = None
    return out


# ---------- routes ----------
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/ventes")
def ventes_page():
    return send_from_directory(app.static_folder, "ventes.html")


@app.get("/api/labels")
def api_labels():
    db = db_load()
    labels = label_categories(db)  # déjà triés : catégorie, puis date limite
    photo_by_group = {s["group"]: s["photo"] for s in db["sales"].values() if s.get("photo")}
    groups = {}
    for l in labels:
        g = groups.setdefault(l["group"], {"key": l["group"], "article": l["article"], "labels": [],
                                           "photo": photo_by_group.get(l["group"])})
        g["labels"].append(l)
        l["photo"] = g["photo"]
    # une entrée par catégorie, même vide : la page affiche toujours les quatre sections
    buckets = {key: {"key": key, "title": title, "hint": hint, "labels": []}
               for key, title, hint in LAB_CATEGORIES}
    for l in labels:
        buckets[l["category"]]["labels"].append(l)
    return jsonify({
        "groups": sorted(groups.values(), key=lambda g: (-len(g["labels"]), g["article"].lower())),
        "categories": list(buckets.values()),
        "counts": {key: len(b["labels"]) for key, b in buckets.items()},
        "now": datetime.now().isoformat(),
        "imap_configured": imap_configured(),
        "carriers": [{"key": k, "label": v["label"]} for k, v in CARRIERS.items()],
        "tracking_states": TRACKING_STATE_LABELS,
    })


@app.get("/api/sales")
def api_sales():
    db = db_load()
    links = sale_label_links(db)
    statuses = sale_statuses(db)
    out = []
    for s in db["sales"].values():
        row = dict(s)
        lab = links.get(s["id"])
        row["label_id"] = lab["id"] if lab else None
        row["ship_hours"] = None
        if lab and s["sold_at"]:
            ldt = label_dt(lab)
            if ldt:
                h = (ldt - datetime.fromisoformat(s["sold_at"])).total_seconds() / 3600
                row["ship_hours"] = round(h, 1) if h >= 0 else None
        st = statuses.get(s["id"]) or {}
        row["status"] = st.get("status", STATUS_PENDING)
        row["completed_at"] = st.get("completed_at")
        row["days_since"] = st.get("days_since")
        out.append(row)
    out.sort(key=lambda r: r["sold_at"] or "", reverse=True)
    return jsonify({"sales": out, "imap_configured": imap_configured(),
                    "confirm_delay_days": CONFIRM_DELAY_DAYS,
                    "completed_count": len(db["completed"]),
                    "now": datetime.now().isoformat(timespec="minutes")})


def num_or_none(v):
    if v is None or v == "":
        return None
    x = float(str(v).replace(",", ".").replace("€", "").strip())
    if x < 0 or x > 100000:
        raise ValueError("hors limites")
    return round(x, 2)


@app.patch("/api/sales/<sid>")
def patch_sale(sid):
    db = db_load()
    s = db["sales"].get(sid)
    if not s:
        abort(404)
    body = request.get_json(silent=True) or {}
    try:
        for k in ("cost_purchase", "cost_shipping", "cost_other"):
            if k in body:
                s[k] = num_or_none(body[k])
        if "listed_at" in body:
            v = body["listed_at"] or None
            if v:
                datetime.strptime(v, "%Y-%m-%d")
            s["listed_at"] = v
        if "note" in body:
            s["note"] = str(body["note"] or "")[:200]
    except ValueError:
        return jsonify({"error": "Valeur invalide"}), 400
    db_save(db)
    return jsonify(s)


@app.delete("/api/sales/<sid>")
def delete_sale(sid):
    db = db_load()
    if db["sales"].pop(sid, None) is not None:
        db_save(db)
    return jsonify({"ok": True})


@app.get("/api/export.csv")
def export_csv():
    db = db_load()
    links = sale_label_links(db)
    statuses = sale_statuses(db)
    labels_fr = {STATUS_CONFIRMED: "Finalisée", STATUS_PENDING: "En attente", STATUS_CANCELLED: "Annulée"}
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Date de vente", "Article", "Prix", "Coût d'achat", "Livraison", "Autres frais",
                "Bénéfice", "Mise en vente", "Bordereau récupéré", "Statut", "Finalisée le", "Note"])
    fmt = lambda x: "" if x is None else f"{x:.2f}".replace(".", ",")
    for s in sorted(db["sales"].values(), key=lambda s: s["sold_at"] or ""):
        costs = sum(s.get(k) or 0 for k in ("cost_purchase", "cost_shipping", "cost_other"))
        st = statuses.get(s["id"]) or {}
        w.writerow([(s["sold_at"] or "")[:16].replace("T", " "), s["article"], fmt(s["price"]),
                    fmt(s["cost_purchase"]), fmt(s["cost_shipping"]), fmt(s["cost_other"]),
                    fmt(s["price"] - costs), s["listed_at"] or "", "oui" if s["id"] in links else "non",
                    labels_fr.get(st.get("status"), ""), (st.get("completed_at") or "")[:16].replace("T", " "),
                    s.get("note") or ""])
    return Response(("﻿" + buf.getvalue()).encode("utf-8"), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=ventes-vinted.csv"})


@app.post("/api/upload")
def api_upload():
    """Dépose manuelle de fichiers .eml (alternative à IMAP)."""
    db = db_load()
    labels = sales = completed = skipped = 0
    for f in request.files.getlist("files"):
        msg = email.message_from_bytes(f.read(), policy=policy.default)
        nl, ns, nc, ok = ingest(msg, db)
        labels, sales, completed = labels + nl, sales + ns, completed + nc
        skipped += 0 if ok else 1
    db_save(db)
    return jsonify({"labels": labels, "sales": sales, "completed": completed, "skipped": skipped})


@app.post("/api/sync")
def api_sync():
    cfg = settings_load()
    if not (cfg["user"] and cfg["password"]):
        return jsonify({"error": "Boîte mail non configurée : ouvre les réglages pour saisir ton adresse et ton mot de passe.",
                        "needs_setup": True}), 400
    try:
        days = max(1, min(3650, int(request.args.get("days", cfg["days"]))))
    except (TypeError, ValueError):
        days = cfg["days"]
    db = db_load()
    seen = set(db["seen_uids"])
    labels = sales = completed = 0
    try:
        with imap_connect(cfg) as M:
            M.login(cfg["user"], cfg["password"])
            typ, _ = M.select(mailbox_arg(cfg["folder"]), readonly=True)  # lecture seule : ne marque rien comme lu
            if typ != "OK":
                return jsonify({"error": f"Dossier « {cfg['folder']} » introuvable sur le serveur : choisis-en un autre dans les réglages.",
                                "needs_setup": True}), 400
            since = datetime.fromordinal(datetime.now().toordinal() - days).strftime("%d-%b-%Y")
            crit = (f'(FROM "vinted" SINCE {since} (OR SUBJECT "Bordereau" '
                    f'(OR SUBJECT "vendu" SUBJECT "transaction")))')
            typ, data = M.uid("search", None, crit)
            for uid in (data[0] if data else b"").split():
                u = uid.decode()
                if u in seen:
                    continue
                typ, md = M.uid("fetch", uid, "(BODY.PEEK[])")
                if typ != "OK" or not md or not md[0]:
                    continue
                msg = email.message_from_bytes(md[0][1], policy=policy.default)
                nl, ns, nc, _ = ingest(msg, db)
                labels, sales, completed = labels + nl, sales + ns, completed + nc
                seen.add(u)
    except (imaplib.IMAP4.error, OSError, UnicodeError) as e:
        return jsonify({"error": f"Connexion à la boîte mail impossible : {imap_hint(e)}",
                        "needs_setup": True}), 400
    db["seen_uids"] = sorted(seen)
    # après la boîte mail, on rafraîchit le suivi : un colis déposé fait basculer le bordereau en « envoyé »
    tracking = {"checked": 0, "shipped": 0, "errors": []}
    if request.args.get("tracking", "1") != "0":
        try:
            tracking = tracking_refresh(db, limit=20)
        except Exception as e:  # le suivi ne doit jamais faire échouer la synchro des mails
            tracking = {"checked": 0, "shipped": 0, "errors": [{"id": None, "error": str(e)[:160]}]}
    db_save(db)
    return jsonify({"labels": labels, "sales": sales, "completed": completed, "tracking": tracking})


@app.get("/pdf/<lid>")
def get_pdf(lid):
    p = PDFS / f"{re.sub(r'[^0-9A-Za-z_-]', '', lid)}.pdf"
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="application/pdf")


@app.get("/merge")
def merge():
    ids = [i for i in request.args.get("ids", "").split(",") if i]
    db = db_load()
    w = PdfWriter()
    n = 0
    for i in ids:
        l = db["labels"].get(i)
        if not l:
            continue
        for page in PdfReader(PDFS / l["pdf"]).pages:
            w.add_page(page)
        n += 1
    if not n:
        abort(404)
    buf = io.BytesIO()
    w.write(buf)
    buf.seek(0)
    return send_file(buf, mimetype="application/pdf", download_name="bordereaux-fusionnes.pdf")


@app.delete("/api/labels/<lid>")
def delete_label(lid):
    db = db_load()
    l = db["labels"].pop(lid, None)
    if l:
        (PDFS / l["pdf"]).unlink(missing_ok=True)
        db_save(db)
    return jsonify({"ok": True})


# ---------- suivi de colis : marquage manuel et vérification ----------
def label_public(lab, db=None):
    """Vue d'un bordereau pour le navigateur (mêmes champs que /api/labels)."""
    db = db or db_load()
    row = next((r for r in label_categories(db) if r["id"] == lab["id"]), None)
    return row or dict(lab)


@app.post("/api/labels/<lid>/sent")
def mark_label_sent(lid):
    """Marque à la main un bordereau comme envoyé (en attendant ou sans suivi)."""
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    body = request.get_json(silent=True) or {}
    when = str(body.get("sent_at") or "").strip() or datetime.now().isoformat(timespec="minutes")
    try:
        datetime.fromisoformat(when)
    except ValueError:
        return jsonify({"error": "Date d'envoi invalide."}), 400
    lab["manual_sent_at"] = when
    db_save(db)
    return jsonify({"ok": True, "label": label_public(lab, db)})


@app.delete("/api/labels/<lid>/sent")
def unmark_label_sent(lid):
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    lab.pop("manual_sent_at", None)
    db_save(db)
    return jsonify({"ok": True, "label": label_public(lab, db)})


@app.patch("/api/labels/<lid>")
def patch_label(lid):
    """Modifie le n° de suivi ou force le transporteur (bordereau incomplet)."""
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    body = request.get_json(silent=True) or {}
    if "tracking" in body:
        num = norm_tracking(body.get("tracking"))
        if num != norm_tracking(lab.get("tracking")):
            lab["tracking"] = num
            for k in ("tracking_state", "tracking_at"):
                lab.pop(k, None)
    if "carrier" in body:
        carrier = str(body.get("carrier") or "").strip()
        if carrier and carrier not in CARRIERS:
            return jsonify({"error": "Transporteur inconnu."}), 400
        lab["carrier"] = carrier
        for k in ("tracking_state", "tracking_at"):
            lab.pop(k, None)
    db_save(db)
    return jsonify({"ok": True, "label": label_public(lab, db),
                    "carrier_detected": carrier_detect(lab.get("tracking"))})


@app.post("/api/labels/<lid>/tracking")
def check_label_tracking(lid):
    """Interroge le transporteur pour un seul bordereau."""
    db = db_load()
    lab = db["labels"].get(lid)
    if not lab:
        abort(404)
    result = tracking_check(lab)
    db_save(db)
    return jsonify({"ok": result.get("state") not in (TRACKING_ERROR, TRACKING_UNKNOWN),
                    "tracking": result, "shipped": tracking_shipped(result),
                    "label": label_public(lab, db)})


@app.post("/api/tracking/check")
def api_tracking_check():
    """Vérifie le suivi de tous les bordereaux utiles (ou d'une sélection)."""
    body = request.get_json(silent=True) or {}
    ids = body.get("ids") or None
    if ids is not None and not isinstance(ids, list):
        return jsonify({"error": "Liste de bordereaux invalide."}), 400
    try:
        limit = max(1, min(200, int(body.get("limit") or 60)))
    except (TypeError, ValueError):
        limit = 60
    db = db_load()
    summary = tracking_refresh(db, ids=ids, limit=limit, min_age_hours=0)
    db_save(db)
    rows = label_categories(db)
    summary["counts"] = {key: sum(1 for r in rows if r["category"] == key) for key, _, _ in LAB_CATEGORIES}
    return jsonify(summary)


# ---------- API réglages / état / redémarrage ----------
@app.get("/api/settings")
def api_settings():
    return jsonify(settings_public())


@app.post("/api/settings")
def api_settings_save():
    body = request.get_json(silent=True)
    if body is None:
        if request.content_length:
            return jsonify({"error": "Requête illisible (JSON invalide)."}), 400
        body = {}
    try:
        cfg = settings_save(body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(settings_public(cfg))


@app.delete("/api/settings")
def api_settings_clear():
    """Oublie la configuration enregistrée dans l'appli (retour aux valeurs de .env, s'il existe)."""
    SETTINGS_FILE.unlink(missing_ok=True)
    return jsonify(settings_public())


@app.post("/api/settings/test")
def api_settings_test():
    """Teste la connexion sans forcément enregistrer (les champs saisis priment)."""
    body = request.get_json(silent=True)
    if body is None:
        if request.content_length:
            return jsonify({"ok": False, "error": "Requête illisible (JSON invalide)."}), 400
        body = {}
    cfg = settings_load()
    for k in ("host", "user", "folder"):
        if str(body.get(k) or "").strip():
            cfg[k] = str(body[k]).strip()
    if str(body.get("password") or ""):
        cfg["password"] = str(body["password"])
    if str(body.get("port") or "").strip():
        try:
            cfg["port"] = max(1, min(65535, int(body["port"])))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Port invalide."}), 400
    if not cfg["user"] or not cfg["password"]:
        return jsonify({"ok": False, "error": "Renseigne ton adresse e-mail et ton mot de passe."}), 400
    try:
        with imap_connect(cfg, timeout=20) as M:
            M.login(cfg["user"], cfg["password"])
            folders = imap_folders(M)
    except (imaplib.IMAP4.error, OSError, UnicodeError) as e:
        return jsonify({"ok": False, "error": imap_hint(e)}), 400
    return jsonify({
        "ok": True,
        "folders": folders,
        "folder": cfg["folder"],
        "folder_exists": cfg["folder"].upper() == "INBOX" or cfg["folder"] in folders,
        "user": cfg["user"],
        "host": cfg["host"],
    })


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


@app.get("/api/health")
def api_health():
    return jsonify({
        "ok": True,
        "version": APP_VERSION,
        "pid": os.getpid(),
        "port": SERVER_PORT,
        "started_at": STARTED_AT.isoformat(timespec="seconds"),
        "uptime_s": int((datetime.now() - STARTED_AT).total_seconds()),
        "can_restart": SERVER is not None,
        "auto_tracking": {
            "enabled": AUTO_TRACKING["enabled"],
            "interval_min": AUTO_TRACKING["interval_min"],
            "last_check": AUTO_TRACKING["last_check"],
            "last_error": AUTO_TRACKING["last_error"],
            "changes": tracking_changes(AUTO_TRACKING["last_result"]),
        },
    })


def _port_free(host, port, timeout=30.0):
    """Attend que plus personne n'écoute sur le port (l'ancien processus doit être parti)."""
    end = time.time() + timeout
    while time.time() < end:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.4)
        try:
            if s.connect_ex((host, port)) != 0:
                return True
        finally:
            s.close()
        time.sleep(0.25)
    return False


def _graceful_exit(delay=0.0):
    """Ferme le serveur proprement puis quitte, pour laisser la place au nouveau processus."""
    if delay:
        time.sleep(delay)
    try:
        SERVER.shutdown()
    except Exception:
        pass
    os._exit(0)


@app.post("/api/restart")
def api_restart():
    """Relance l'appli depuis l'interface (utile après une mise à jour du code)."""
    if SERVER is None:
        return jsonify({"error": "Redémarrage disponible seulement quand l'appli est lancée par « python app.py »."}), 400
    with _restart_lock:
        if _restarting[0]:
            return jsonify({"error": "Redémarrage déjà en cours."}), 409
        _restarting[0] = True
    env = dict(os.environ, VINTED_RESTART_CHILD="1", PORT=str(SERVER_PORT), PYTHONUNBUFFERED="1")
    kwargs = dict(cwd=str(BASE), env=env, stdin=subprocess.DEVNULL, close_fds=True)
    try:
        log = open(LOG_FILE, "ab", buffering=0)
        kwargs.update(stdout=log, stderr=log)
        if os.name == "nt":
            kwargs["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0)
                                       | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve())], **kwargs)
    except OSError as e:
        _restarting[0] = False
        return jsonify({"error": f"Lancement du nouveau processus impossible : {e}"}), 500
    threading.Thread(target=_graceful_exit, args=(0.4,), daemon=True).start()
    return jsonify({"ok": True, "pid": proc.pid, "port": SERVER_PORT})


def main(argv=None):
    global SERVER, SERVER_PORT
    parser = argparse.ArgumentParser(description="Vinted : bordereaux + ventes")
    parser.add_argument("--port", type=int, default=_env_int("PORT", 5173),
                        help="port d'écoute (défaut : 5173)")
    args = parser.parse_args(argv)
    SERVER_PORT = max(1, min(65535, args.port))
    os.environ["PORT"] = str(SERVER_PORT)
    host = "127.0.0.1"
    if os.environ.get("VINTED_RESTART_CHILD") == "1" and not _port_free(host, SERVER_PORT):
        print(f"Redémarrage annulé : le port {SERVER_PORT} est toujours occupé.", file=sys.stderr)
        return 1
    SERVER = make_server(host, SERVER_PORT, app, threaded=True)
    print(f"Vinted prêt : http://{host}:{SERVER_PORT}  (Ctrl+C pour arrêter)")
    print(f"Réglages et journal : {DATA}")
    # suivi des colis sans navigateur : un passage au démarrage, puis toutes les « interval_min »
    auto_tracking_config_load()
    auto_tracking_state_load()
    auto_tracking_start()
    threading.Thread(target=ensure_tracking_fresh, daemon=True).start()
    try:
        SERVER.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
