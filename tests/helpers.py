"""Petites fabriques de données pour les tests (labels, ventes, finalisations, comptes)."""
from datetime import datetime, timedelta

from vinted.parsing import norm_key


def rfc(dt):
    """Date au format RFC 2822 utilisé par les en-têtes Date des mails."""
    return dt.strftime("%a, %d %b %Y %H:%M:%S +0000")


def add_account(db, account="default", **extra):
    db.setdefault("accounts", {})[account] = {
        "id": account, "label": "Vinted A" if account == "default" else account,
        "host": "mail.infomaniak.com", "user": f"{account}@example.fr", "folder": "INBOX",
        "days": 90, "active": True, **extra,
    }
    return db["accounts"][account]


def make_label(lid, *, article="PULL ROUGE", group=None, account="default", transaction=None,
               mail_date=None, deadline=None, deadline_raw="31/12/2099", tracking="", **extra):
    now = datetime.now()
    if deadline is None:
        deadline = now + timedelta(days=5)
    deadline_iso = deadline.isoformat(timespec="minutes") if isinstance(deadline, datetime) else deadline
    data = {
        "id": lid, "group": group or norm_key(article), "article": article, "account": account,
        "transaction": transaction or lid, "mail_date": rfc(mail_date or now),
        "deadline": deadline_iso, "deadline_raw": deadline_raw, "pdf": f"{lid}.pdf",
        "tracking": tracking, "weight": "500 g",
    }
    data.update(extra)
    return data


def make_sale(sid, *, article="PULL ROUGE", group=None, account="default", price=20.0,
              sold_at=None, **extra):
    now = datetime.now()
    if sold_at is None:
        sold_at = now - timedelta(days=1)
    sold_iso = sold_at.isoformat(timespec="seconds") if isinstance(sold_at, datetime) else sold_at
    data = {
        "id": sid, "article": article, "group": group or norm_key(article), "account": account,
        "price": price, "sold_at": sold_iso, "cost_purchase": None, "cost_shipping": None,
        "cost_other": None, "photo": None,
    }
    data.update(extra)
    return data


def make_completed(db, txn, amount, when=None, **extra):
    now = datetime.now()
    when = when or now
    db.setdefault("completed", {})[txn] = {
        "transaction": txn, "amount": amount,
        "date": when.isoformat(timespec="minutes") if isinstance(when, datetime) else when,
        "mail_date": rfc(now), **extra,
    }
    return db["completed"][txn]
