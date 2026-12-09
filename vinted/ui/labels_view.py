"""Liste des bordereaux en natif : catégories, groupes par article, recherche et tri.

Étape 2 du plan natif. Les actions (suivi, marquage envoyé, fusion) arrivent à l'étape 3 ;
ici on affiche et on ouvre le PDF.
"""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from vinted import sales
from vinted.parsing import norm_key
from vinted.storage import PDFS
from vinted.ui import theme


def _sort_key(name):
    keys = {
        "urgence": lambda r: r.get("deadline") or "9999",
        "recent": lambda r: -_ts(r.get("mail_date")),
        "ancien": lambda r: _ts(r.get("mail_date")),
        "article": lambda r: norm_key(r.get("article") or ""),
        "transporteur": lambda r: norm_key(r.get("carrier_label") or ""),
        "montant": lambda r: -(float(r.get("amount") or 0)),
    }
    return keys.get(name, keys["urgence"])


def _ts(value):
    """Horodatage approximatif à partir d'une date RFC ou ISO (0 si inconnue)."""
    import email.utils
    from datetime import datetime

    if not value:
        return 0
    try:
        if "," in value:  # « Mon, 30 Nov 2026 21:27:41 +0000 »
            return email.utils.parsedate_to_datetime(value).timestamp()
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0


class LabelRow(QFrame):
    """Une ligne : article, informations utiles, ouverture du PDF."""

    def __init__(self, row, colors, parent=None, show_title=True):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(2)
        if show_title:
            title = QLabel(row.get("article") or "Article")
            title.setStyleSheet("font-weight: 600;")
            left.addWidget(title)

        bits = []
        if row.get("tracking"):
            carrier = row.get("carrier_label")
            bits.append(f"N° {row['tracking']}" + (f" · {carrier}" if carrier and carrier != "Transporteur inconnu" else ""))
        else:
            bits.append("pas de n° de suivi")
        if row.get("transaction"):
            bits.append(f"transaction {row['transaction']}")
        if row.get("weight"):
            bits.append(str(row["weight"]))
        meta = QLabel(" · ".join(bits))
        meta.setObjectName("muted")
        left.addWidget(meta)

        when = self._when(row)
        if when:
            s = QLabel(when)
            s.setObjectName("muted")
            left.addWidget(s)

        lay.addLayout(left, 1)

        if row.get("account_label"):
            box = QLabel(row["account_label"])
            box.setObjectName("muted")
            lay.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)

        open_btn = QPushButton("Ouvrir")
        open_btn.setToolTip("Ouvrir le bordereau PDF")
        open_btn.clicked.connect(lambda: self._open(row))
        lay.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignTop)

    @staticmethod
    def _when(row):
        cat = row.get("category")
        if cat == sales.LAB_FINISHED and row.get("since"):
            return f"finalisée le {row['since'][:10]}"
        if row.get("sent_at"):
            return f"parti le {row['sent_at'][:10]}"
        if row.get("deadline_raw"):
            return f"à envoyer avant le {row['deadline_raw']}"
        return ""

    @staticmethod
    def _open(row):
        pdf = PDFS / (row.get("pdf") or "")
        if pdf.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf)))


class LabelsView(QScrollArea):
    """Liste défilante des bordereaux, rangée par catégorie puis par article."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.colors = theme.palette()
        self.sort = "urgence"
        self.query = ""
        self.account = ""
        self.compact = False
        self.rows = []
        self._host = QWidget()
        self._lay = QVBoxLayout(self._host)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(14)
        self.setWidget(self._host)

    # ---------- données ----------
    def set_rows(self, rows):
        self.rows = rows or []
        self.rebuild()

    def set_sort(self, name):
        self.sort = name
        self.rebuild()

    def set_query(self, text):
        self.query = text or ""
        self.rebuild()

    def set_account(self, account):
        self.account = account or ""
        self.rebuild()

    def set_compact(self, compact):
        self.compact = bool(compact)
        self.rebuild()

    def _matches(self, row):
        if self.account and row.get("account") != self.account:
            return False
        q = norm_key(self.query)
        if not q:
            return True
        hay = " ".join(str(row.get(k) or "") for k in
                       ("article", "transaction", "tracking", "carrier_label", "account_label", "weight"))
        return q in norm_key(hay)

    # ---------- rendu ----------
    def rebuild(self):
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        key = _sort_key(self.sort)
        any_row = False
        for cat, title, hint in sales.LAB_CATEGORIES:
            rows = [r for r in self.rows if r.get("category") == cat and self._matches(r)]
            if not rows:
                continue
            any_row = True
            rows.sort(key=key)
            self._lay.addWidget(self._category_header(cat, title, len(rows), hint))
            for group, items in self._group_by_article(rows):
                self._lay.addWidget(self._group_block(group, items))
        if not any_row:
            empty = QLabel("Aucun bordereau ne correspond." if (self.query or self.account)
                           else "Aucun bordereau pour l'instant.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setObjectName("muted")
            empty.setMinimumHeight(120)
            self._lay.addWidget(empty)
        self._lay.addStretch(1)

    def _category_header(self, cat, title, count, hint):
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(2, 6, 2, 0)
        lay.setSpacing(2)

        line = QHBoxLayout()
        line.setSpacing(8)
        dot = QFrame()
        dot.setFixedSize(4, 16)
        dot.setStyleSheet("background: %s; border-radius: 2px;"
                          % self.colors[theme.CATEGORY_COLORS.get(cat, "cancel")])
        name = QLabel(title)
        name.setStyleSheet("font-weight: 600; font-size: 14px;")
        num = QLabel(str(count))
        num.setObjectName("muted")
        line.addWidget(dot)
        line.addWidget(name)
        line.addWidget(num)
        line.addStretch(1)
        lay.addLayout(line)

        if not self.compact:
            sub = QLabel(hint)
            sub.setObjectName("muted")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        return box

    @staticmethod
    def _group_by_article(rows):
        groups = {}
        order = []
        for r in rows:
            g = r.get("group") or r.get("article") or ""
            if g not in groups:
                groups[g] = []
                order.append(g)
            groups[g].append(r)
        return [(order[i], groups[order[i]]) for i in range(len(order))]

    def _group_block(self, group, items):
        box = QFrame()
        box.setObjectName("card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        if not self.compact:
            head = QWidget()
            hl = QHBoxLayout(head)
            hl.setContentsMargins(12, 8, 12, 8)
            name = QLabel(items[0].get("article") or group)
            name.setStyleSheet("font-weight: 600;")
            hl.addWidget(name)
            if len(items) > 1:
                many = QLabel(f"{len(items)} bordereaux")
                many.setObjectName("muted")
                hl.addStretch(1)
                hl.addWidget(many)
            lay.addWidget(head)

        for row in items:
            lay.addWidget(LabelRow(row, self.colors, show_title=self.compact))
        return box
