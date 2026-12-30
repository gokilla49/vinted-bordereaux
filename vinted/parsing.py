"""Lecture des mails Vinted : fonctions pures, sans état ni accès aux fichiers.

Extraites de app.py (Phase 0 du plan) : le code est déplacé tel quel, pas réécrit.
"""
import hashlib
import html
import re
import unicodedata
from datetime import datetime
from email.utils import parsedate_to_datetime


USER_FIELDS = ("cost_purchase", "cost_shipping", "cost_other", "listed_at", "note")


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


def parse_label(msg):
    """Retourne (infos, pdf_bytes) ou None si ce n'est pas un bordereau Vinted."""
    subject = str(msg.get("Subject", ""))
    subj = subject.lower()

    # Un bordereau Vinted est signalé par le sujet (« bordereau », « shipping label »)
    # ou, à défaut, par le nom du PDF joint (« Bordereau-Vinted-….pdf »…).
    # Le PDF est requis : les mails « transaction finalisée » ou « transfert » n'en ont pas.
    label_hints = ("bordereau", "shipping label")
    pdf = pdf_name = None
    for part in msg.iter_attachments():
        if part.get_content_type() == "application/pdf" or (part.get_filename() or "").lower().endswith(".pdf"):
            pdf = part.get_payload(decode=True)
            pdf_name = part.get_filename()
            break
    if pdf is None:
        return None
    pdfn = (pdf_name or "").lower()
    if not any(h in subj for h in label_hints) and not any(h in pdfn for h in label_hints):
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
