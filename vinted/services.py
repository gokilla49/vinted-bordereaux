"""Couche de service partagée entre l'interface native et l'ancienne interface web.

Fonctions sans Flask ni Qt : elles préparent les données d'affichage (bordereaux avec photo,
ventes enrichies), l'export CSV et la lecture des montants. Une seule source de vérité pour
les deux interfaces le temps de la migration (phases 1 → 6 de PLAN_NATIF.md).
"""
import csv
import io
from datetime import datetime

from vinted import sales
from vinted.storage import db_load

STATUS_FR = {
    sales.STATUS_CONFIRMED: "Finalisée",
    sales.STATUS_PENDING: "En attente",
    sales.STATUS_CANCELLED: "Annulée",
}
COST_FIELDS = ("cost_purchase", "cost_shipping", "cost_other")
CSV_HEADER = ["Date de vente", "Article", "Prix", "Coût d'achat", "Livraison", "Autres frais",
              "Bénéfice", "Mise en vente", "Bordereau récupéré", "Statut", "Finalisée le", "Note"]


def parse_amount(value):
    """Lit un montant saisi (« 12,5 », « 12.5 € », vide) ; renvoie un float ou None.

    Lève ValueError si la valeur n'est pas un nombre ou sort de 0…100000 €.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        x = float(value)
    else:
        raw = str(value).replace(",", ".").replace("€", "").strip()
        if raw == "":
            return None
        x = float(raw)
    if x < 0 or x > 100000:
        raise ValueError("hors limites")
    return round(x, 2)


def label_rows(db=None):
    """Bordereaux classés par catégorie, avec la photo de l'article (source de /api/labels)."""
    db = db or db_load()
    rows = sales.label_categories(db)
    photo_by_group = {s["group"]: s["photo"] for s in db["sales"].values() if s.get("photo")}
    for row in rows:
        row["photo"] = photo_by_group.get(row.get("group"))
    return rows


def sale_rows(db=None):
    """Ventes enrichies : statut, bordereau lié, délai vente → bordereau (source de /api/sales)."""
    db = db or db_load()
    links = sales.sale_label_links(db)
    statuses = sales.sale_statuses(db)
    out = []
    for sid, s in db["sales"].items():
        row = dict(s)
        row.setdefault("id", sid)
        lab = links.get(sid)
        row["label_id"] = lab["id"] if lab else None
        row["ship_hours"] = None
        sold_at = s.get("sold_at")
        if lab and sold_at:
            ldt = sales.label_dt(lab)
            if ldt:
                try:
                    sold = datetime.fromisoformat(sold_at)
                except ValueError:
                    sold = None
                if sold is not None:
                    h = (ldt - sold).total_seconds() / 3600
                    row["ship_hours"] = round(h, 1) if h >= 0 else None
        st = statuses.get(sid) or {}
        row["status"] = st.get("status", sales.STATUS_PENDING)
        row["completed_at"] = st.get("completed_at")
        row["days_since"] = st.get("days_since")
        out.append(row)
    out.sort(key=lambda r: r.get("sold_at") or "", reverse=True)
    return out


def sales_csv(db=None):
    """Export CSV de toutes les ventes (séparateur « ; », façon Excel FR), sans BOM."""
    db = db or db_load()
    links = sales.sale_label_links(db)
    statuses = sales.sale_statuses(db)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(CSV_HEADER)
    fmt = lambda x: "" if x is None else f"{x:.2f}".replace(".", ",")  # noqa: E731
    for s in sorted(db["sales"].values(), key=lambda s: s.get("sold_at") or ""):
        costs = sum(s.get(k) or 0 for k in COST_FIELDS)
        st = statuses.get(s["id"]) or {}
        w.writerow([(s.get("sold_at") or "")[:16].replace("T", " "), s.get("article") or "",
                    fmt(s.get("price")), fmt(s.get("cost_purchase")), fmt(s.get("cost_shipping")),
                    fmt(s.get("cost_other")), fmt((s.get("price") or 0) - costs),
                    s.get("listed_at") or "", "oui" if s["id"] in links else "non",
                    STATUS_FR.get(st.get("status"), ""),
                    (st.get("completed_at") or "")[:16].replace("T", " "), s.get("note") or ""])
    return buf.getvalue()
