"""Page « Ventes & bénéfices » en natif : coûts éditables, indicateurs, graphique, CSV.

Remplace `static/ventes.html` (Chart.js) : le graphique est dessiné avec QPainter, donc
aucune dépendance supplémentaire.
"""
import csv
import io
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from vinted import sales
from vinted.storage import db_load, db_save
from vinted.ui import theme

COST_FIELDS = ("cost_purchase", "cost_shipping", "cost_other")


class RevenueChart(QWidget):
    """Histogramme simple du chiffre d'affaires confirmé, par mois (6 derniers)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self.colors = theme.palette()
        self.points = []  # [(label, montant)]

    def set_points(self, points):
        self.points = points or []
        self.update()

    def paintEvent(self, _event):
        c = self.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(c["card"]))

        if not self.points:
            p.setPen(QPen(QColor(c["muted"])))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Pas encore de ventes confirmées.")
            return

        margin_l, margin_b, margin_t = 44, 26, 16
        width = self.width() - margin_l - 12
        height = self.height() - margin_b - margin_t
        peak = max(v for _, v in self.points) or 1

        bar_w = max(10, int(width / (len(self.points) * 1.8)))
        gap = (width - bar_w * len(self.points)) / max(1, len(self.points))
        p.setFont(self.font())
        for i, (label, value) in enumerate(self.points):
            h = 0 if peak == 0 else int(height * value / peak)
            x = margin_l + int(i * (bar_w + gap))
            y = margin_t + height - h
            p.setBrush(QColor(c["accent"]))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(x, y, bar_w, max(2, h)), 4, 4)
            p.setPen(QPen(QColor(c["muted"])))
            p.drawText(QRectF(x - 10, self.height() - margin_b + 4, bar_w + 20, 18),
                       Qt.AlignmentFlag.AlignHCenter, label)
            p.drawText(QRectF(x - 14, y - 18, bar_w + 28, 16),
                       Qt.AlignmentFlag.AlignHCenter, f"{value:.0f} €")
        p.end()


class SalesPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = theme.palette()
        self._loading = False
        self.rows = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        kpis = QHBoxLayout()
        kpis.setSpacing(10)
        self.kpi_ca = self._kpi("Chiffre d'affaires confirmé")
        self.kpi_profit = self._kpi("Bénéfice")
        self.kpi_count = self._kpi("Ventes")
        self.kpi_margin = self._kpi("Marge")
        for w in (self.kpi_ca, self.kpi_profit, self.kpi_count, self.kpi_margin):
            kpis.addWidget(w)
        lay.addLayout(kpis)

        self.chart = RevenueChart()
        lay.addWidget(self.chart)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Article", "Vendue le", "Prix", "Achat", "Livraison", "Autres", "Bénéfice", "Statut"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 8):
            self.table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(1, 96)
        self.table.setColumnWidth(7, 92)
        self.table.itemChanged.connect(self._on_edit)
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        self.info = QLabel("")
        self.info.setObjectName("muted")
        foot.addWidget(self.info, 1)
        export = QPushButton("Exporter en CSV")
        export.clicked.connect(self.export_csv)
        reload_btn = QPushButton("Rafraîchir")
        reload_btn.clicked.connect(self.reload)
        foot.addWidget(reload_btn)
        foot.addWidget(export)
        lay.addLayout(foot)

        self.reload()

    # ---------- construction ----------
    def _kpi(self, title):
        box = QFrame()
        box.setObjectName("card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("muted")
        v = QLabel("—")
        v.setStyleSheet("font-size: 18px; font-weight: 600;")
        lay.addWidget(t)
        lay.addWidget(v)
        box.value_label = v
        return box

    # ---------- données ----------
    def reload(self):
        db = db_load()
        statuses = sales.sale_statuses(db)
        statut_fr = {"confirmee": "Confirmée", "attente": "En attente", "annulee": "Annulée"}
        self.rows = []
        for sid, s in db["sales"].items():
            st = statuses.get(sid, {})
            self.rows.append({
                "id": sid,
                "article": s.get("article") or "",
                "sold_at": (s.get("sold_at") or "")[:10],
                "price": float(s.get("price") or 0),
                # None = coût non saisi (affiché vide) ; 0 = coût explicitement nul
                "costs": [None if s.get(k) is None else float(s.get(k)) for k in COST_FIELDS],
                "status": st.get("status", "attente"),
                "status_label": statut_fr.get(st.get("status"), "En attente"),
            })
        self.rows.sort(key=lambda r: r["sold_at"], reverse=True)
        self._fill()
        self._kpis(statuses)
        self._chart()

    def _fill(self):
        self._loading = True
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            cells = [r["article"], r["sold_at"], f"{r['price']:.2f} €",
                     *["" if c is None else f"{c:.2f}" for c in r["costs"]],
                     "", r["status_label"]]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col in (2, 3, 4, 5, 6):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if col in (3, 4, 5):
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i, col, item)
            self._profit_cell(i)
        self._loading = False

    def _profit_cell(self, i):
        r = self.rows[i]
        profit = r["price"] - sum(c or 0.0 for c in r["costs"])
        item = self.table.item(i, 6)
        if item is None:
            item = QTableWidgetItem()
            self.table.setItem(i, 6, item)
        item.setText(f"{profit:.2f} €")
        item.setForeground(QColor(self.colors["ok"] if profit >= 0 else self.colors["bad"]))

    def _on_edit(self, item):
        if self._loading or item.column() not in (3, 4, 5):
            return
        r = self.rows[item.row()]
        col = item.column() - 3
        raw = (item.text() or "").replace(",", ".").replace("€", "").strip()
        if raw == "":
            value = None  # case vidée = coût non saisi (comme l'ancienne interface web)
        else:
            try:
                value = round(float(raw), 2)
                if value < 0 or value > 100000:
                    raise ValueError("hors limites")
            except ValueError:
                self.info.setText("Valeur invalide : saisis un montant positif (ou laisse vide).")
                self._loading = True
                prev = r["costs"][col]
                item.setText("" if prev is None else f"{prev:.2f}")
                self._loading = False
                return
        r["costs"][col] = value
        self._loading = True
        item.setText("" if value is None else f"{value:.2f}")
        self._loading = False
        self._profit_cell(item.row())
        self._save_costs(r)
        self._kpis(sales.sale_statuses(db_load()))

    @staticmethod
    def _save_costs(row):
        db = db_load()
        s = db["sales"].get(row["id"])
        if not s:
            return
        for k, v in zip(COST_FIELDS, row["costs"]):
            s[k] = v  # None = non saisi, conservé tel quel
        db_save(db)

    # ---------- indicateurs ----------
    def _kpis(self, statuses):
        ca = profit = 0.0
        confirmed = 0
        costs_total = 0.0
        for r in self.rows:
            if r["status"] != sales.STATUS_CONFIRMED:
                continue
            confirmed += 1
            ca += r["price"]
            c = sum(v or 0.0 for v in r["costs"])
            costs_total += c
            profit += r["price"] - c
        marge = (profit / ca * 100) if ca else 0
        self.kpi_ca.value_label.setText(f"{ca:.2f} €")
        self.kpi_profit.value_label.setText(f"{profit:.2f} €")
        self.kpi_count.value_label.setText(str(confirmed))
        self.kpi_margin.value_label.setText(f"{marge:.1f} %")
        total = len(self.rows)
        self.info.setText(f"{confirmed} vente(s) confirmée(s) sur {total} · "
                          f"coûts saisis : {costs_total:.2f} €")

    def _chart(self):
        buckets = {}
        for r in self.rows:
            if r["status"] != sales.STATUS_CONFIRMED or not r["sold_at"]:
                continue
            key = r["sold_at"][:7]  # AAAA-MM
            buckets[key] = buckets.get(key, 0.0) + r["price"]
        points = []
        for key in sorted(buckets)[-6:]:
            try:
                label = datetime.strptime(key, "%Y-%m").strftime("%m/%y")
            except ValueError:
                label = key
            points.append((label, buckets[key]))
        self.chart.set_points(points)

    # ---------- export ----------
    def export_csv(self):
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        writer.writerow(["Article", "Vendue le", "Prix", "Achat", "Livraison", "Autres",
                         "Bénéfice", "Statut", "Note"])
        db = db_load()
        for r in self.rows:
            s = db["sales"].get(r["id"]) or {}
            profit = r["price"] - sum(v or 0.0 for v in r["costs"])
            f = lambda v: "" if v is None else f"{v:.2f}".replace(".", ",")  # noqa: E731
            writer.writerow([r["article"], r["sold_at"], f(r["price"]), f(r["costs"][0]),
                             f(r["costs"][1]), f(r["costs"][2]), f(profit),
                             r["status_label"], s.get("note") or ""])
        out = Path(tempfile.gettempdir()) / "ventes-vinted.csv"
        out.write_bytes(("\ufeff" + buf.getvalue()).encode("utf-8"))  # BOM : Excel FR
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))
        self.info.setText(f"Export CSV : {out}")
