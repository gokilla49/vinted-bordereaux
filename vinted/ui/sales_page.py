"""Page « Ventes & bénéfices » en natif : parité complète avec l'ancienne page web.

KPI, période et granularité, 5 graphiques QPainter, « À savoir », meilleurs articles,
tableau éditable (coûts, date de mise en vente), filtres, suppression et export CSV.
Le chiffre d'affaires ne compte que les ventes confirmées (« La transaction est finalisée »).
"""
import calendar
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from vinted import sales, services
from vinted.storage import CONFIRM_DELAY_DAYS, db_load, db_save
from vinted.ui import actions, theme
from vinted.ui.charts import BarChart, DonutChart, LineChart
from vinted.ui.flow_layout import FlowLayout
from vinted.ui.photos import photo_cache, rounded_pixmap

COST_FIELDS = services.COST_FIELDS
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
WEEKDAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
STATUS_COLORS = {sales.STATUS_CONFIRMED: "ok", sales.STATUS_PENDING: "warn", sales.STATUS_CANCELLED: "bad"}

NBSP = "\u00a0"
NNBSP = "\u202f"


# ---------- formats français ----------
def eur(v):
    try:
        x = float(v or 0)
    except (TypeError, ValueError):
        x = 0.0
    return f"{x:,.2f}".replace(",", NNBSP).replace(".", ",") + NBSP + "€"


def eur_tick(v):
    """Montant court pour l'axe Y (« 1,5 k€ », « 250 € »)."""
    x = float(v or 0)
    if abs(x) >= 1000:
        s = f"{x / 1000:.1f}".replace(".", ",").rstrip("0").rstrip(",")
        return f"{s}{NBSP}k€"
    return (f"{x:.0f}" if abs(x - round(x)) < 0.05 else f"{x:.1f}".replace(".", ",")) + NBSP + "€"


def count_tick(v):
    """Axe Y d'un comptage : entiers seulement (les demi-graduations restent muettes)."""
    x = float(v or 0)
    if abs(x - round(x)) > 0.001:
        return ""
    return f"{int(round(x))}"


def pct(f):
    return f"{f * 100:.0f}{NBSP}%"


def num1(n):
    s = f"{n:.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    return s.replace(".", ",")


def dur(h):
    if h is None:
        return "—"
    if h < 1:
        return "moins d'1 h"
    if h < 48:
        return f"{round(h)} h"
    d = int(h // 24)
    r = round(h - d * 24)
    return f"{d} j" + (f" {r} h" if r else "")


def day_fr(value):
    """Date ISO → « jj/mm/aaaa » (complet ou texte brut)."""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.strftime("%d/%m/%Y")
    except ValueError:
        return str(value)[:10]


def parse_dt(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def _cost(r):
    return sum(v or 0.0 for v in r["costs"])


def _profit(r):
    return r["price"] - _cost(r)


def _seg_buttons(parent, items, on_pick, current):
    """Petit groupe de boutons segmentés (un seul coché à la fois)."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    group = QButtonGroup(parent)
    group.setExclusive(True)
    buttons = {}
    for text, value in items:
        b = QPushButton(text)
        b.setCheckable(True)
        b.setProperty("seg", True)
        b.setChecked(value == current)
        b.clicked.connect(lambda _=False, v=value: on_pick(v))
        group.addButton(b)
        row.addWidget(b)
        buttons[value] = b
    return row, buttons, group


class _FieldDelegate(QStyledItemDelegate):
    """Cellules éditables dessinées comme de vrais champs (bordure + fond carte).

    Le style global ``QTableWidget::item:selected`` repeint la ligne sélectionnée : sans ce
    délégué, les cases de coût/date vides disparaissaient dans le bandeau de sélection.
    """

    def __init__(self, parent=None, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                 placeholder=""):
        super().__init__(parent)
        self.align = align
        self.placeholder = placeholder
        self.colors = theme.palette()

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        c = self.colors
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        field = QRectF(option.rect.adjusted(5, 7, -5, -7))
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.setBrush(QColor(c["card"]))
        painter.setPen(QPen(QColor(c["accent"] if hovered else c["line"]), 1))
        painter.drawRoundedRect(field.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        painter.setFont(option.font)
        if text:
            painter.setPen(QColor(c["text"]))
            shown = text
        else:
            painter.setPen(QColor(c["muted"]))
            shown = self.placeholder
        if shown:
            painter.drawText(field.adjusted(8, 0, -8, 0), int(self.align), shown)
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(max(size.width(), 64), size.height())


class SalesPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = theme.palette()
        self._loading = False
        self.rows = []
        self._visible = []
        self.now = datetime.now()
        self.period = "all"
        self.gran = "auto"
        self.only_todo = False
        self.only_cancel = False
        self._bp = None  # paliers responsive courants (kpi / charts / insights / low / table_narrow)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(self.scroll)

        content = QWidget()
        self.scroll.setWidget(content)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 10, 8)
        lay.setSpacing(12)

        # ----- outils : période, granularité (flux repliable), export -----
        c = self.colors
        tools = QHBoxLayout()
        tools.setSpacing(8)
        tools_host = QWidget()
        tools_flow = FlowLayout(tools_host, margin=0, h_spacing=10, v_spacing=8)
        row_p, self.period_btns, self._period_group = _seg_buttons(
            self, [("30 jours", "30"), ("90 jours", "90"), ("12 mois", "365"), ("Tout", "all")],
            self._set_period, self.period)
        self.period_host = QWidget()
        self.period_host.setLayout(row_p)
        tools_flow.addWidget(self.period_host)
        row_g, self.gran_btns, self._gran_group = _seg_buttons(
            self, [("Auto", "auto"), ("Jour", "day"), ("Semaine", "week"), ("Mois", "month")],
            self._set_gran, self.gran)
        self.gran_host = QWidget()
        self.gran_host.setLayout(row_g)
        tools_flow.addWidget(self.gran_host)
        tools.addWidget(tools_host, 1)
        export = QPushButton("Exporter en CSV")
        export.setIcon(theme.icon("external", c["text"], 15))
        export.clicked.connect(self.export_csv)
        tools.addWidget(export, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(tools)

        # ----- bandeau « ventes sans coût d'achat » -----
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self.banner.setStyleSheet("QFrame#banner { background: %s; border: 1px solid %s; border-radius: 12px; }"
                                  % (c["warn_bg"], c["warn"]))
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(14, 9, 14, 9)
        bl.setSpacing(10)
        self.banner_icon = QLabel()
        self.banner_icon.setFixedSize(18, 18)
        self.banner_icon.setPixmap(theme.icon_pixmap("clock", c["warn"], 18))
        self.banner_icon.setStyleSheet("background: transparent;")
        bl.addWidget(self.banner_icon)
        self.banner_label = QLabel("")
        self.banner_label.setWordWrap(True)
        self.banner_label.setStyleSheet("background: transparent; color: %s; font-weight: 600;" % c["warn"])
        bl.addWidget(self.banner_label, 1)
        self.banner_btn = QPushButton("Compléter")
        self.banner_btn.clicked.connect(self._goto_todo)
        bl.addWidget(self.banner_btn)
        self.banner.setVisible(False)
        lay.addWidget(self.banner)

        # ----- KPI (9 cartes, grille adaptative) -----
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(14)
        self.kpi = {}
        self._kpi_order = []
        specs = [("ca", "Chiffre d'affaires", "trend", "accent"),
                 ("costs", "Coûts", "tag", "highlight"),
                 ("profit", "Bénéfice net", "wallet", "ok"),
                 ("margin", "Marge", "percent", "accent2"),
                 ("count", "Ventes", "cart", "accent"),
                 ("avg", "Panier moyen", "euro", "accent"),
                 ("per_sale", "Bénéfice / vente", "chart", "accent2"),
                 ("pending", "En attente", "clock", "warn"),
                 ("cancelled", "Annulées", "ban", "bad")]
        for key, title, icon_name, color_key in specs:
            card, title_lab, value_lab = self._kpi(title, icon_name, color_key)
            self.kpi[key] = (card, title_lab, value_lab)
            self._kpi_order.append(key)
        lay.addLayout(self.kpi_grid)

        # ----- 4 graphiques du haut (grille adaptative) -----
        self.chart_rev = BarChart(eur_tick)
        self.chart_cum = LineChart(eur_tick)
        self.chart_mix = DonutChart(eur)
        self.chart_dow = BarChart(count_tick)
        self._chart_cards = []
        for title, widget, icon_name, color_key in [
                ("Chiffre d'affaires et bénéfice", self.chart_rev, "chart", "accent"),
                ("Cumul dans le temps", self.chart_cum, "trend", "accent2"),
                ("Où va l'argent ?", self.chart_mix, "tag", "highlight"),
                ("Ventes par jour de la semaine", self.chart_dow, "calendar", "accent")]:
            self._chart_cards.append(self._card(title, widget, icon_name, color_key))
        self.charts_grid = QGridLayout()
        self.charts_grid.setSpacing(14)
        lay.addLayout(self.charts_grid)

        # ----- À savoir -----
        t = QLabel("À savoir")
        t.setStyleSheet("font-size: 16px; font-weight: 700;")
        lay.addWidget(t)
        self.insights_host = QWidget()
        self.insights_grid = QGridLayout(self.insights_host)
        self.insights_grid.setContentsMargins(0, 0, 0, 0)
        self.insights_grid.setSpacing(10)
        lay.addWidget(self.insights_host)

        # ----- meilleurs articles + ventes par heure (grille adaptative) -----
        self.top_box = QWidget()
        self.top_box.setStyleSheet("background: transparent;")
        self.top_lay = QVBoxLayout(self.top_box)
        self.top_lay.setContentsMargins(0, 0, 0, 0)
        self.top_lay.setSpacing(6)
        self.chart_hour = BarChart(count_tick)
        self._low_cards = [
            self._card("Meilleurs articles (bénéfice)", self.top_box, "layers", "accent"),
            self._card("Ventes par heure de la journée", self.chart_hour, "clock", "accent2"),
        ]
        self.low_grid = QGridLayout()
        self.low_grid.setSpacing(14)
        lay.addLayout(self.low_grid)

        # ----- tableau « Mes ventes » -----
        self.table_card = QFrame()
        self.table_card.setObjectName("card")
        tl = QVBoxLayout(self.table_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(8)
        head = QHBoxLayout()
        th = QLabel("Mes ventes")
        th.setStyleSheet("font-size: 15px; font-weight: 600;")
        head.addWidget(th)
        head.addStretch(1)
        row_f, self.filter_btns, self._filter_group = _seg_buttons(
            self, [("Toutes", "all"), ("À compléter", "todo"), ("Annulées", "cancel")],
            self._set_filter, "all")
        head.addLayout(row_f)
        tl.addLayout(head)
        self.help = QLabel(
            "Saisis tes coûts : ils sont enregistrés dès que tu quittes la case. « Livraison » = frais de port "
            "que tu paies (achat, envoi), « Autres » = emballage, etc.\n"
            "Statut : Finalisée = le mail « La transaction est finalisée » a été reçu, la vente compte dans le CA · "
            "En attente = commande pas encore reçue/acceptée · Annulée = toujours rien après %d jours, "
            "elle est exclue du CA." % CONFIRM_DELAY_DAYS)
        self.help.setObjectName("muted")
        self.help.setWordWrap(True)
        tl.addWidget(self.help)

        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels(
            ["Article", "Vendu le", "Statut", "Prix", "Coût d'achat", "Livraison", "Autres",
             "Bénéfice", "Mis en vente le", "Bord.", ""])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setIconSize(QSize(34, 34))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self._cost_delegate = _FieldDelegate(
            self.table, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "Saisir")
        self._date_delegate = _FieldDelegate(
            self.table, Qt.AlignmentFlag.AlignCenter, "AAAA-MM-JJ")
        for col in (4, 5, 6):
            self.table.setItemDelegateForColumn(col, self._cost_delegate)
        self.table.setItemDelegateForColumn(8, self._date_delegate)
        self.table.setShowGrid(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 11):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._on_edit)
        self.table.cellClicked.connect(self._on_cell_clicked)
        tl.addWidget(self.table)

        foot = QHBoxLayout()
        self.info = QLabel("")
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        foot.addWidget(self.info, 1)
        reload_btn = QPushButton("Rafraîchir")
        reload_btn.setIcon(theme.icon("refresh", c["text"], 15))
        reload_btn.clicked.connect(self.reload)
        foot.addWidget(reload_btn)
        tl.addLayout(foot)
        lay.addWidget(self.table_card)
        lay.addStretch(1)

        photo_cache().loaded.connect(self._on_photo_loaded)
        self._apply_responsive()
        self.reload()

    # ---------- responsive ----------
    def _content_width(self):
        width = self.scroll.viewport().width() if hasattr(self, "scroll") else self.width()
        if width < 200:
            width = max(200, self.width())
        return width

    def _apply_responsive(self, width=None):
        """Recalcule les grilles (KPI, graphiques, À savoir) et les colonnes du tableau."""
        width = self._content_width() if width is None else width
        bp = {
            "kpi": 5 if width >= 980 else 3 if width >= 720 else 2,
            "charts": 2 if width >= 860 else 1,
            "insights": 2 if width >= 760 else 1,
            "low": 2 if width >= 860 else 1,
            "table_narrow": width < 780,
        }
        if bp == getattr(self, "_bp", None):
            return
        old = getattr(self, "_bp", None)
        self._bp = bp
        self._regrid(self.kpi_grid, [self.kpi[key][0] for key in self._kpi_order], bp["kpi"])
        self._regrid(self.charts_grid, self._chart_cards, bp["charts"])
        self._regrid(self.low_grid, self._low_cards, bp["low"])
        for col in (8, 9):  # « Mis en vente le » et « Bord. » masquées en fenêtre étroite
            self.table.setColumnHidden(col, bp["table_narrow"])
        if old is None or old.get("insights") != bp["insights"]:
            if self.rows is not None:
                self._render_insights()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive()

    @staticmethod
    def _regrid(grid, widgets, cols):
        while grid.count():
            grid.takeAt(0)
        for i, widget in enumerate(widgets):
            grid.addWidget(widget, i // cols, i % cols)
        for col in range(5):
            grid.setColumnStretch(col, 1 if col < cols else 0)

    # ---------- construction ----------
    def _kpi(self, title, icon_name=None, color_key="accent"):
        c = self.colors
        box = QFrame()
        box.setObjectName("card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        if icon_name:
            col = c.get(color_key, c["accent"])
            dark = QColor(c["bg"]).lightness() < 128
            ic = QLabel()
            ic.setFixedSize(28, 28)
            ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic.setPixmap(theme.icon_pixmap(icon_name, col, 16))
            ic.setStyleSheet("background: %s; border-radius: 8px;"
                             % theme._mix(c["card"], col, 0.16 if not dark else 0.28))
            head.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        t = QLabel(title)
        t.setObjectName("muted")
        t.setWordWrap(True)
        head.addWidget(t, 1)
        lay.addLayout(head)
        v = QLabel("—")
        v.setStyleSheet("font-size: 21px; font-weight: 700;")
        lay.addWidget(v)
        theme.add_shadow(box, blur=18, dy=4)
        return box, t, v

    def _card(self, title, widget, icon_name=None, color_key="accent"):
        c = self.colors
        box = QFrame()
        box.setObjectName("card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        if icon_name:
            ic = QLabel()
            ic.setFixedSize(16, 16)
            ic.setPixmap(theme.icon_pixmap(icon_name, c.get(color_key, c["accent"]), 16))
            ic.setStyleSheet("background: transparent;")
            head.addWidget(ic)
        t = QLabel(title)
        t.setStyleSheet("font-size: 14px; font-weight: 600;")
        head.addWidget(t, 1)
        lay.addLayout(head)
        lay.addWidget(widget)
        theme.add_shadow(box, blur=28, dy=6)
        return box

    # ---------- filtres ----------
    def _set_period(self, value):
        self.period = value
        self._render_all()

    def _set_gran(self, value):
        self.gran = value
        self._render_all()

    def _set_filter(self, value):
        self.only_todo = value == "todo"
        self.only_cancel = value == "cancel"
        self._render_all()

    def _goto_todo(self):
        self.only_todo = True
        self.only_cancel = False
        self._render_all()
        self.scroll.ensureWidgetVisible(self.table_card)

    # ---------- données ----------
    def reload(self):
        self.now = datetime.now()
        self.rows = []
        for s in services.sale_rows(db_load()):  # déjà triées : plus récente d'abord
            self.rows.append({
                "id": s["id"],
                "article": s.get("article") or "",
                "group": s.get("group") or s.get("article") or "",
                "price": float(s.get("price") or 0),
                # None = coût non saisi (affiché vide) ; 0 = coût explicitement nul
                "costs": [None if s.get(k) is None else float(s.get(k)) for k in COST_FIELDS],
                "status": s.get("status") or sales.STATUS_PENDING,
                "completed_at": s.get("completed_at"),
                "sold_at": s.get("sold_at") or "",
                "sold_dt": parse_dt(s.get("sold_at")),
                "photo": s.get("photo"),
                "ship_hours": s.get("ship_hours"),
                "label_id": s.get("label_id"),
                "listed_at": s.get("listed_at") or "",
                "note": s.get("note") or "",
            })
        self._render_all()

    def _period_start(self):
        if self.period == "all":
            return None
        days = {"30": 30, "90": 90, "365": 365}.get(self.period)
        if not days:
            return None
        return (self.now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)

    def _period_sales(self):
        st = self._period_start()
        return [r for r in self.rows if r["sold_dt"] is not None and (st is None or r["sold_dt"] >= st)]

    def _confirmed(self):
        return [r for r in self._period_sales() if r["status"] == sales.STATUS_CONFIRMED]

    # ---------- rendu ----------
    def _render_all(self):
        for val, b in self.period_btns.items():
            b.setChecked(val == self.period)
        for val, b in self.gran_btns.items():
            b.setChecked(val == self.gran)
        self.filter_btns["all"].setChecked(not self.only_todo and not self.only_cancel)
        self.filter_btns["todo"].setChecked(self.only_todo)
        self.filter_btns["cancel"].setChecked(self.only_cancel)
        self._render_kpis()
        self._render_charts()
        self._render_insights()
        self._render_top()
        self._render_table()

    def _render_kpis(self):
        c = self.colors
        in_period = self._period_sales()
        confirmed = [r for r in in_period if r["status"] == sales.STATUS_CONFIRMED]
        pending = [r for r in in_period if r["status"] == sales.STATUS_PENDING]
        cancelled = [r for r in in_period if r["status"] == sales.STATUS_CANCELLED]
        n = len(confirmed)
        rev = sum(r["price"] for r in confirmed)
        costs = sum(_cost(r) for r in confirmed)
        profit = rev - costs
        todo = [r for r in confirmed if r["costs"][0] is None]

        self.banner.setVisible(bool(todo))
        if todo:
            plur = "s" if len(todo) > 1 else ""
            self.banner_label.setText(
                f"{len(todo)} vente{plur} sans coût d'achat renseigné : le bénéfice affiché est surestimé.")

        values = {
            "ca": eur(rev),
            "costs": eur(costs),
            "profit": eur(profit),
            "margin": pct(profit / rev) if (n and rev) else "—",
            "count": str(n),
            "avg": eur(rev / n) if n else "—",
            "per_sale": eur(profit / n) if n else "—",
            "pending": str(len(pending)),
            "cancelled": str(len(cancelled)),
        }
        for key, value in values.items():
            self.kpi[key][2].setText(value)
        self.kpi["ca"][2].setStyleSheet("font-size: 21px; font-weight: 700; color: %s;" % c["accent"])
        self.kpi["profit"][2].setStyleSheet(
            "font-size: 21px; font-weight: 700; color: %s;" % (c["ok"] if profit >= 0 else c["bad"]))
        self.kpi["cancelled"][2].setStyleSheet(
            "font-size: 21px; font-weight: 700;" + (" color: %s;" % c["bad"] if cancelled else ""))
        self.kpi["pending"][1].setText(f"En attente · {eur(sum(r['price'] for r in pending))}")
        self.kpi["cancelled"][1].setText(f"Annulées · {eur(sum(r['price'] for r in cancelled))}")
        self.kpi["ca"][0].setStyleSheet("QFrame#card { border: 1px solid %s; border-radius: 14px; background: %s; }"
                                        % (c["accent"], c["card"]))
        self.kpi["profit"][0].setStyleSheet("QFrame#card { border: 1px solid %s; border-radius: 14px; background: %s; }"
                                            % (c["accent"], c["card"]))
        self.info.setText(f"{n} vente(s) confirmée(s) sur {len(self.rows)} · coûts saisis : {eur(costs)}")

    # ---------- graphiques ----------
    def _auto_gran(self, confirmed, st):
        first = st or min((r["sold_dt"] for r in confirmed), default=self.now)
        span = (self.now - first).total_seconds() / 86400
        if span <= 45:
            return "day"
        if span <= 200:
            return "week"
        return "month"

    @staticmethod
    def _key_of(dt, g):
        if g == "day":
            return dt.strftime("%Y-%m-%d")
        if g == "week":
            return (dt - timedelta(days=dt.weekday())).strftime("%Y-%m-%d")
        return dt.strftime("%Y-%m")

    @staticmethod
    def _label_of(key, g):
        if g == "month":
            y, m = key.split("-")
            return f"{MONTHS[int(m) - 1]} {y}"
        _y, m, d = key.split("-")
        return f"sem. {d}/{m}" if g == "week" else f"{d}/{m}"

    def _buckets(self, confirmed, g, st):
        first = st or min((r["sold_dt"] for r in confirmed), default=self.now)
        cur = first.replace(hour=0, minute=0, second=0, microsecond=0)
        if g == "week":
            cur -= timedelta(days=cur.weekday())
        elif g == "month":
            cur = cur.replace(day=1)
        keys, bmap = [], {}
        for _ in range(800):
            if cur > self.now:
                break
            key = self._key_of(cur, g)
            keys.append(key)
            bmap[key] = {"rev": 0.0, "profit": 0.0, "n": 0}
            if g == "day":
                cur += timedelta(days=1)
            elif g == "week":
                cur += timedelta(days=7)
            else:
                cur = cur.replace(year=cur.year + cur.month // 12, month=cur.month % 12 + 1)
        for r in confirmed:
            b = bmap.get(self._key_of(r["sold_dt"], g))
            if b:
                b["rev"] += r["price"]
                b["profit"] += _profit(r)
                b["n"] += 1
        return keys, bmap

    def _render_charts(self):
        c = self.colors
        empty = "Pas encore de ventes confirmées."
        for chart in (self.chart_rev, self.chart_cum, self.chart_mix, self.chart_dow, self.chart_hour):
            chart.empty_text = empty
        confirmed = self._confirmed()
        if not confirmed:
            for chart in (self.chart_rev, self.chart_cum, self.chart_dow, self.chart_hour):
                chart.set_data([], [])
            self.chart_mix.set_data([])
            return
        st = self._period_start()
        g = self.gran if self.gran != "auto" else self._auto_gran(confirmed, st)
        keys, bmap = self._buckets(confirmed, g, st)
        labels = [self._label_of(k, g) for k in keys]
        rev = [bmap[k]["rev"] for k in keys]
        prof = [bmap[k]["profit"] for k in keys]
        self.chart_rev.set_data(labels, [("Chiffre d'affaires", rev, "chart_ca"),
                                         ("Bénéfice", prof, "chart_profit")])

        cr = cp = 0.0
        cum_r, cum_p = [], []
        for k in keys:
            cr += bmap[k]["rev"]
            cp += bmap[k]["profit"]
            cum_r.append(cr)
            cum_p.append(cp)
        self.chart_cum.set_data(labels, [("CA cumulé", cum_r, "chart_ca"),
                                         ("Bénéfice cumulé", cum_p, "chart_profit")])

        buy = sum(r["costs"][0] or 0.0 for r in confirmed)
        ship = sum(r["costs"][1] or 0.0 for r in confirmed)
        oth = sum(r["costs"][2] or 0.0 for r in confirmed)
        prof_total = max(0.0, sum(_profit(r) for r in confirmed))
        self.chart_mix.set_data([
            ("Coût d'achat", buy, c["chart_cost"]),
            ("Livraison", ship, c["chart_cost2"]),
            ("Autres frais", oth, c["chart_other"]),
            ("Bénéfice", prof_total, c["chart_profit"]),
        ])

        by_dow = [0] * 7
        by_h = [0] * 24
        for r in confirmed:
            by_dow[r["sold_dt"].weekday()] += 1
            by_h[r["sold_dt"].hour] += 1
        self.chart_dow.set_data(["Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam.", "Dim."],
                                [("Ventes", by_dow, "accent")])
        self.chart_hour.set_data([f"{h} h" for h in range(24)], [("Ventes", by_h, "accent")])

    # ---------- « À savoir » ----------
    def _render_insights(self):
        while self.insights_grid.count():
            item = self.insights_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        c = self.colors
        confirmed = self._confirmed()
        if not confirmed:
            empty = QLabel("Pas encore de vente sur cette période.")
            empty.setObjectName("muted")
            self.insights_grid.addWidget(empty, 0, 0)
            return
        out = []  # [(titre, html)]
        add = lambda t, b: out.append((t, b))  # noqa: E731

        # rythme
        first = min(r["sold_dt"] for r in confirmed)
        start = self._period_start() or first
        weeks = max(1.0, (self.now - start).total_seconds() / 86400 / 7)
        rate = len(confirmed) / weeks
        add("Rythme", f"<b>{num1(rate)}</b> vente{'s' if rate >= 2 else ''} par semaine en moyenne.")

        # ce mois-ci vs le mois précédent (ventes confirmées)
        all_conf = [r for r in self.rows if r["status"] == sales.STATUS_CONFIRMED and r["sold_dt"]]
        y, m = self.now.year, self.now.month
        py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
        cm = [r for r in all_conf if r["sold_dt"].year == y and r["sold_dt"].month == m]
        prev = [r for r in all_conf if r["sold_dt"].year == py and r["sold_dt"].month == pm]
        c_rev = sum(r["price"] for r in cm)
        p_rev = sum(r["price"] for r in prev)
        dim = calendar.monthrange(y, m)[1]
        proj = c_rev / max(1, self.now.day) * dim
        txt = f"Ce mois-ci : <b>{eur(c_rev)}</b> ({len(cm)} vente{'s' if len(cm) > 1 else ''})."
        if prev:
            txt += f"<br>Mois dernier : <b>{eur(p_rev)}</b>"
            if p_rev:
                diff = c_rev / p_rev - 1
                txt += f" ({'+' if c_rev >= p_rev else ''}{pct(diff)} pour l'instant)"
            txt += "."
        if cm:
            txt += f"<br>Au rythme actuel : environ <b>{eur(proj)}</b> fin du mois."
        add("Ce mois vs le précédent", txt)

        # meilleur moment
        if len(confirmed) >= 3:
            dow = [0] * 7
            hh = [0] * 24
            for r in confirmed:
                dow[r["sold_dt"].weekday()] += 1
                hh[r["sold_dt"].hour] += 1
            add("Meilleur moment",
                f"Le plus de ventes le <b>{WEEKDAYS[dow.index(max(dow))].lower()}</b>, "
                f"surtout vers <b>{hh.index(max(hh))} h</b>.")

        # prix de vente
        prices = sorted(r["price"] for r in confirmed)
        add("Prix de vente",
            f"Moyen <b>{eur(sum(prices) / len(prices))}</b> · médian <b>{eur(prices[len(prices) // 2])}</b>"
            f"<br>Plus cher : <b>{eur(prices[-1])}</b> · moins cher : <b>{eur(prices[0])}</b>.")

        # réactivité (délai vente -> bordereau)
        delays = [r["ship_hours"] for r in confirmed if r["ship_hours"] is not None]
        if delays:
            add("Réactivité",
                f"Bordereau demandé <b>{dur(sum(delays) / len(delays))}</b> après la vente en moyenne "
                f"(sur {len(delays)} vente{'s' if len(delays) > 1 else ''}).")

        # temps pour vendre (date de mise en vente saisie)
        sell_days = []
        for r in confirmed:
            if not r["listed_at"]:
                continue
            try:
                listed = datetime.strptime(str(r["listed_at"])[:10], "%Y-%m-%d")
            except ValueError:
                continue
            days = (r["sold_dt"] - listed).total_seconds() / 86400
            if days >= 0:
                sell_days.append(days)
        if sell_days:
            add("Temps pour vendre",
                f"<b>{num1(sum(sell_days) / len(sell_days))} jours</b> en moyenne entre la mise en vente "
                f"et la vente (sur {len(sell_days)} article{'s' if len(sell_days) > 1 else ''} où tu as saisi la date).")
        else:
            add("Temps pour vendre",
                "Renseigne la date de mise en vente dans le tableau pour voir le temps moyen avant une vente.")

        # rentabilité (ventes dont le coût d'achat est renseigné)
        known = [r for r in confirmed if r["costs"][0] is not None]
        if known:
            neg = [r for r in known if _profit(r) < 0]
            margin = sum(_profit(r) for r in known) / max(1.0, sum(r["price"] for r in known))
            txt = f"Marge moyenne sur les ventes complétées : <b>{pct(margin)}</b>."
            if neg:
                txt += (f'<br><span style="color:{c["bad"]}">{len(neg)} vente'
                        f'{"s" if len(neg) > 1 else ""} à perte.</span>')
            else:
                txt += "<br>Aucune vente à perte."
            add("Rentabilité", txt)

        # ventes annulées de la période
        ann = [r for r in self._period_sales() if r["status"] == sales.STATUS_CANCELLED]
        if ann:
            add("Ventes annulées",
                f"<b>{len(ann)}</b> vente{'s' if len(ann) > 1 else ''} sans mail « La transaction est finalisée » "
                f"après {CONFIRM_DELAY_DAYS} jours (<b>{eur(sum(r['price'] for r in ann))}</b>) : exclues du CA.")

        for i, (title, body) in enumerate(out):
            card = QFrame()
            card.setObjectName("card")
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(12, 10, 12, 10)
            card_lay.setSpacing(4)
            t = QLabel(title.upper())
            t.setStyleSheet("color: %s; font-size: 11px; font-weight: 600; background: transparent;" % c["muted"])
            b = QLabel(body)
            b.setTextFormat(Qt.TextFormat.RichText)
            b.setWordWrap(True)
            b.setStyleSheet("background: transparent;")
            card_lay.addWidget(t)
            card_lay.addWidget(b)
            cols = max(1, (self._bp or {}).get("insights", 2))
            self.insights_grid.addWidget(card, i // cols, i % cols)
        cols = max(1, (self._bp or {}).get("insights", 2))
        for col in range(2):
            self.insights_grid.setColumnStretch(col, 1 if col < cols else 0)

    # ---------- meilleurs articles ----------
    def _render_top(self):
        while self.top_lay.count():
            item = self.top_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        c = self.colors
        groups = {}
        for r in self._confirmed():
            g = groups.setdefault(r["group"] or r["article"],
                                  {"article": r["article"], "n": 0, "rev": 0.0, "profit": 0.0})
            g["n"] += 1
            g["rev"] += r["price"]
            g["profit"] += _profit(r)
        top = sorted(groups.values(), key=lambda g: g["profit"], reverse=True)[:5]
        if not top:
            lab = QLabel("—")
            lab.setObjectName("muted")
            self.top_lay.addWidget(lab)
            self.top_lay.addStretch(1)
            return
        for g in top:
            row = QWidget()
            row.setStyleSheet("background: transparent;")
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 2, 0, 2)
            hl.setSpacing(8)
            left = QVBoxLayout()
            left.setSpacing(0)
            name = QLabel(g["article"])
            name.setWordWrap(True)
            name.setStyleSheet("font-weight: 600; background: transparent;")
            sub = QLabel(f"{g['n']} vente{'s' if g['n'] > 1 else ''} · CA {eur(g['rev'])}")
            sub.setStyleSheet("background: transparent; color: %s;" % c["muted"])
            left.addWidget(name)
            left.addWidget(sub)
            hl.addLayout(left, 1)
            val = QLabel(eur(g["profit"]))
            val.setStyleSheet("font-weight: 700; background: transparent; color: %s;"
                              % (c["ok"] if g["profit"] >= 0 else c["bad"]))
            hl.addWidget(val, 0, Qt.AlignmentFlag.AlignVCenter)
            self.top_lay.addWidget(row)
        self.top_lay.addStretch(1)

    # ---------- tableau ----------
    @staticmethod
    def _num_item(text, bold=False):
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if bold:
            f = item.font()
            f.setBold(True)
            item.setFont(f)
        return item

    @staticmethod
    def _text_item(text, center=False, bold=False):
        item = QTableWidgetItem(text)
        if center:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if bold:
            f = item.font()
            f.setBold(True)
            item.setFont(f)
        return item

    def _status_tip(self, r):
        st = r["status"]
        if st == sales.STATUS_CONFIRMED:
            when = day_fr(r.get("completed_at"))
            return "Transaction finalisée" + (f" le {when}" if when else "") + " : compte dans le CA"
        if st == sales.STATUS_CANCELLED:
            return f"Aucun mail « La transaction est finalisée » après {CONFIRM_DELAY_DAYS} jours : exclue du CA"
        return "Commande pas encore reçue et acceptée par l'acheteur"

    def _put(self, row, col, item, editable=False, tooltip=None):
        if editable:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        else:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        if tooltip:
            item.setToolTip(tooltip)
        self.table.setItem(row, col, item)

    def _render_table(self):
        c = self.colors
        in_period = self._period_sales()
        if self.only_cancel:
            scope = [r for r in in_period if r["status"] == sales.STATUS_CANCELLED]
        else:
            scope = [r for r in in_period if r["status"] != sales.STATUS_CANCELLED]
        if self.only_todo:
            scope = [r for r in scope if r["costs"][0] is None]
        self._visible = scope

        self._loading = True
        try:
            if not self.rows:
                self.table.setRowCount(1)
                msg = "Aucune vente pour l'instant. Clique sur « Synchroniser les boîtes mail » ou ajoute un .eml."
                self._put(0, 0, self._text_item(msg), editable=False)
                self.table.setSpan(0, 0, 1, 11)
                self.table.setFixedHeight(38 + 44)
                return
            if self.table.rowSpan(0, 0):
                self.table.clearSpans()
            self.table.setRowCount(len(scope))
            if not scope:
                msg = ("Aucune vente annulée sur cette période." if self.only_cancel
                       else "Tout est complété 🎉" if self.only_todo else "Aucune vente sur cette période.")
                self._put(0, 0, self._text_item(msg), editable=False)
                self.table.setSpan(0, 0, 1, 11)
                self.table.setFixedHeight(38 + 44)
                return
            for i, r in enumerate(scope):
                # article + vignette
                art = self._text_item(r["article"])
                art.setToolTip(r["article"])
                if r["photo"]:
                    pix = photo_cache().get(r["photo"])
                    if pix is not None:
                        thumb = rounded_pixmap(pix, 34, 6)
                        if thumb is not None:
                            art.setIcon(QIcon(thumb))
                self._put(i, 0, art, editable=False)

                sold = r["sold_dt"].strftime("%d/%m/%y %H:%M") if r["sold_dt"] else ""
                self._put(i, 1, self._text_item(sold), editable=False)

                st_item = self._text_item(services.STATUS_FR.get(r["status"], "En attente"), bold=True)
                st_item.setForeground(QColor(c[STATUS_COLORS.get(r["status"], "warn")]))
                st_item.setToolTip(self._status_tip(r))
                self._put(i, 2, st_item, editable=False)

                self._put(i, 3, self._num_item(eur(r["price"]), bold=True), editable=False)

                for j in range(3):
                    v = r["costs"][j]
                    txt = "" if v is None else f"{v:.2f}".replace(".", ",")
                    tooltip = "Montant en euros (vide = non saisi)" if j == 0 else "Montant en euros (ou vide)"
                    self._put(i, 4 + j, self._num_item(txt), editable=True, tooltip=tooltip)

                prof = _profit(r)
                p_item = self._num_item(eur(prof), bold=True)
                p_item.setForeground(QColor(c["ok"] if prof >= 0 else c["bad"]))
                self._put(i, 7, p_item, editable=False)

                self._put(i, 8, self._text_item(r["listed_at"] or "", center=True), editable=True,
                          tooltip="Date de mise en vente (AAAA-MM-JJ), vide si inconnue")

                dot = self._text_item("●" if r["label_id"] else "○", center=True)
                dot.setForeground(QColor(c["ok"] if r["label_id"] else c["line"]))
                dot.setToolTip("Bordereau récupéré" if r["label_id"] else "Pas de bordereau trouvé")
                self._put(i, 9, dot, editable=False)

                del_item = self._text_item("✕", center=True)
                del_item.setToolTip("Retirer cette vente")
                self._put(i, 10, del_item, editable=False)

            visible = max(1, min(len(scope), 14))
            self.table.setFixedHeight(38 + visible * 44 + 6)
        finally:
            self._loading = False

    # ---------- édition du tableau ----------
    def _save_sale(self, sid, patch):
        db = db_load()
        s = db["sales"].get(sid)
        if not s:
            return
        s.update(patch)
        db_save(db)

    def _on_edit(self, item):
        if self._loading:
            return
        i = item.row()
        if i < 0 or i >= len(self._visible):
            return
        r = self._visible[i]
        col = item.column()
        if col in (4, 5, 6):
            j = col - 4
            prev = r["costs"][j]
            try:
                value = services.parse_amount(item.text())
            except ValueError:
                self.info.setText("Valeur invalide : saisis un montant positif (ou laisse vide).")
                self._loading = True
                item.setText("" if prev is None else f"{prev:.2f}".replace(".", ","))
                self._loading = False
                return
            self._loading = True
            item.setText("" if value is None else f"{value:.2f}".replace(".", ","))
            self._loading = False
            if value == prev:
                return
            r["costs"][j] = value
            self._save_sale(r["id"], {COST_FIELDS[j]: value})
            self._render_kpis()
            self._render_charts()
            self._render_insights()
            self._render_top()
            self._update_profit_cell(i)
            if self.only_todo and col == 4 and value is not None:
                QTimer.singleShot(350, self._render_table)
        elif col == 8:
            raw = (item.text() or "").strip()
            prev = r["listed_at"] or ""
            if raw == "":
                value = None
            else:
                try:
                    datetime.strptime(raw, "%Y-%m-%d")
                    value = raw
                except ValueError:
                    self.info.setText("Date invalide : utilise le format AAAA-MM-JJ (ou laisse vide).")
                    self._loading = True
                    item.setText(prev)
                    self._loading = False
                    return
            if value == (prev or None):
                return
            r["listed_at"] = value or ""
            self._save_sale(r["id"], {"listed_at": value})
            self._render_insights()

    def _update_profit_cell(self, i):
        if i < 0 or i >= len(self._visible):
            return
        r = self._visible[i]
        item = self.table.item(i, 7)
        if item is None:
            return
        prof = _profit(r)
        self._loading = True
        item.setText(eur(prof))
        item.setForeground(QColor(self.colors["ok"] if prof >= 0 else self.colors["bad"]))
        self._loading = False

    def _on_cell_clicked(self, row, col):
        if row < 0 or row >= len(self._visible):
            return
        if col in (4, 5, 6, 8):
            item = self.table.item(row, col)
            if item is not None:
                self.table.editItem(item)
            return
        if col != 10:
            return
        r = self._visible[row]
        reply = QMessageBox.question(self, "Retirer la vente",
                                     f"Retirer « {r['article']} » de la liste ?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, message = actions.delete_sale(r["id"])
        if not ok:
            self.info.setText(message)
        self.reload()

    # ---------- vignettes ----------
    def _on_photo_loaded(self, url, pix):
        for i, r in enumerate(self._visible):
            if r.get("photo") == url:
                item = self.table.item(i, 0)
                if item is not None:
                    thumb = rounded_pixmap(pix, 34, 6)
                    if thumb is not None:
                        item.setIcon(QIcon(thumb))

    # ---------- export ----------
    def export_csv(self):
        default = str(Path.home() / "ventes-vinted.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Exporter les ventes en CSV", default,
                                              "Fichier CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            Path(path).write_bytes(("\ufeff" + services.sales_csv()).encode("utf-8"))  # BOM : Excel FR
        except OSError as exc:
            self.info.setText(f"Export impossible : {exc}")
            return
        self.info.setText(f"Export CSV : {path}")
