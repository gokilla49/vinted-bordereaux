"""Ventes : enregistrement des bordereaux/ventes, statuts et catégories.

Deux notions distinctes :
- le *statut* d'une vente (finalisée / en attente / annulée) vient du mail « La transaction est
  finalisée » ; sans confirmation après CONFIRM_DELAY_DAYS, la vente est comptée annulée ;
- la *catégorie* d'un bordereau (à envoyer / envoyé / terminé / annulé) croise ce statut avec
  les preuves d'envoi : marquage manuel, suivi du transporteur, échéance dépassée.
"""
import json
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from vinted.accounts import DEFAULT_ID, label_for
from vinted.parsing import (USER_FIELDS, parse_completed, parse_label, parse_sales)
from vinted.storage import CONFIRM_DELAY_DAYS, PDFS
from vinted.tracking import (CARRIERS, TRACKING_DELIVERED, TRACKING_STATE_LABELS, label_carrier, tracking_shipped, tracking_url)


# ---------- mails « bordereau » ----------


def store_label(info, pdf, db, account=DEFAULT_ID):
    (PDFS / info["pdf"]).write_bytes(pdf)
    info.setdefault("account", account)
    new = info["id"] not in db["labels"]
    db["labels"][info["id"]] = info
    return new


def store_sale(s, db, account=DEFAULT_ID):
    old = db["sales"].get(s["id"])
    if old:  # une re-synchro ne doit jamais écraser tes coûts
        for k in USER_FIELDS:
            s[k] = old.get(k)
    s.setdefault("account", account)
    db["sales"][s["id"]] = s
    return old is None


# ---------- mail « La transaction est finalisée » ----------


def store_completed(c, db, account=DEFAULT_ID):
    c.setdefault("account", account)
    new = c["id"] not in db["completed"]
    db["completed"][c["id"]] = c
    return new


def ingest(msg, db, account=DEFAULT_ID):
    """Traite un mail (bordereau, vente ou finalisation) reçu dans la boîte `account`.

    Retourne (bordereaux_nouveaux, ventes_nouvelles, finalisations_nouvelles, reconnu)."""
    lab = parse_label(msg)
    if lab:
        return (1 if store_label(*lab, db, account) else 0), 0, 0, True
    done = parse_completed(msg)
    if done:
        return 0, 0, (1 if store_completed(done, db, account) else 0), True
    sales = parse_sales(msg)
    if sales:
        return 0, sum(1 for s in sales if store_sale(s, db, account)), 0, True
    return 0, 0, 0, False


# ---------- liaison vente <-> bordereau ----------
def label_dt(l):
    try:
        return parsedate_to_datetime(l["mail_date"]).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def sale_label_links(db):
    """Associe vente et bordereau du même article, dans l'ordre chronologique.

    Le rapprochement se fait **à l'intérieur d'une même boîte mail** : un article vendu sur la
    boîte A ne doit jamais être rapproché d'un bordereau de la boîte B.

    Pour un même article vendu plusieurs fois, le montant du mail « La transaction est
    finalisée » sert d'indice : le bordereau est relié en priorité à la vente du même prix
    parmi celles antérieures au bordereau (si elle est unique ou la plus ancienne de ce prix).
    Sans cet indice (pas de finalisation, montant absent), on rattache le bordereau à la
    vente antérieure la plus proche dans le temps : Vinted envoie le bordereau juste après la
    vente, et cette règle résiste aux pauses (une nouvelle vente après une longue interruption
    se rattache à sa propre vente, pas à une vieille vente orpheline).
    """
    completed = db.get("completed") or {}
    gs, gl, links = {}, {}, {}
    for s in db["sales"].values():
        gs.setdefault((s.get("account"), s.get("group")), []).append(s)
    for l in db["labels"].values():
        gl.setdefault((l.get("account"), l.get("group")), []).append(l)
    for g, ss in gs.items():
        ss = sorted(ss, key=lambda s: s.get("sold_at") or "")
        free = list(ss)
        for l in sorted(gl.get(g, []), key=lambda l: label_dt(l) or datetime.max):
            ldt = label_dt(l)
            # le bordereau est demandé après la vente : ventes encore libres et antérieures
            eligible = [s for s in free if not (ldt and s.get("sold_at")) or
                        (s.get("sold_at") and datetime.fromisoformat(s["sold_at"]) <= ldt)]
            if not eligible:
                continue
            done = completed.get(l.get("transaction") or l.get("id") or "") or {}
            expected = done.get("amount")
            cand = None
            if expected is not None:
                same_price = [s for s in eligible if s.get("price") is not None
                              and abs(float(s["price"]) - float(expected)) < 0.001]
                if same_price:
                    cand = same_price[0]
            if cand is None:
                cand = eligible[-1]  # la vente antérieure la plus proche dans le temps
            free.remove(cand)
            links[cand["id"]] = l
    return links


# ---------- statut des ventes : finalisée / en attente / annulée ----------
STATUS_CONFIRMED = "confirmee"
STATUS_PENDING = "attente"
STATUS_CANCELLED = "annulee"


# ---------- catégorie des bordereaux ----------
LAB_URGENT = "A_ENVOYER_URGENT"
LAB_TO_SEND = "A_ENVOYER"
LAB_TRANSIT = "EN_TRANSIT"
LAB_DELIVERED = "LIVRE"
LAB_FINISHED = "TERMINE"
LAB_CANCELLED = "ANNULE"

# Délai à partir duquel un colis à envoyer devient « urgent » (heures).
URGENT_HOURS = 48

# ordre d'affichage : le travail à faire d'abord, puis les commandes terminées
LAB_CATEGORIES = (
    (LAB_URGENT, "À envoyer — urgent", f"Échéance dans moins de {URGENT_HOURS} h : à déposer en priorité."),
    (LAB_TO_SEND, "À envoyer", "Pas encore d'envoi confirmé : dépose le colis, ou marque-le envoyé à la main."),
    (LAB_TRANSIT, "En transit", "Colis parti (transporteur ou marquage manuel), pas encore livré."),
    (LAB_DELIVERED, "Livré — à finaliser", "Colis livré : la transaction n'est pas encore finalisée par l'acheteur."),
    (LAB_FINISHED, "Commandes terminées", "La transaction est finalisée : colis reçu et accepté par l'acheteur."),
    (LAB_CANCELLED, "Commandes annulées", f"Pas de finalisation dans le délai ({CONFIRM_DELAY_DAYS} j) : la vente est considérée annulée."),
)
LAB_TITLES = {key: title for key, title, _ in LAB_CATEGORIES}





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
        elif lab.get("manual_sent_at") or tracking_shipped(track):
            # colis parti : livré (en attente de finalisation) ou encore en transit
            if lab.get("manual_sent_at"):
                since, source = lab["manual_sent_at"], "manuel"
            else:
                since, source = (track.get("date") or lab.get("tracking_at")), "suivi"
            delivered = (track.get("state") == TRACKING_DELIVERED) or bool(track.get("final"))
            cat = LAB_DELIVERED if delivered else LAB_TRANSIT
        elif st.get("status") == STATUS_CANCELLED:
            cat, since, source = LAB_CANCELLED, None, None
        else:
            try:
                limit = datetime.fromisoformat(lab["deadline"]) if lab.get("deadline") else None
            except ValueError:
                limit = None
            if limit is not None and limit <= now:
                # ISO 8601 (format stable, indépendant de la locale)
                cat, since, source = LAB_TRANSIT, limit.isoformat(timespec="minutes"), "delai"
            elif limit is not None and (limit - now).total_seconds() <= URGENT_HOURS * 3600:
                cat, since, source = LAB_URGENT, None, None
            else:
                cat, since, source = LAB_TO_SEND, None, None
        rows.append((cat, lab, since, source))
    rank = {key: n for n, (key, _, _) in enumerate(LAB_CATEGORIES)}
    out = []
    for cat, lab, since, source in rows:
        carrier = label_carrier(lab)
        track = lab.get("tracking_state") or {}
        row = dict(lab)
        row.update({
            "account": lab.get("account") or DEFAULT_ID,
            "account_label": label_for(db, lab.get("account") or DEFAULT_ID),
            "category": cat,
            "category_label": LAB_TITLES[cat],
            "category_index": rank[cat],
            "since": since,
            "sent_source": source,
            "sent_at": since if cat in (LAB_TRANSIT, LAB_DELIVERED) else None,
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
