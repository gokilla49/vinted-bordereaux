"""Liste des bordereaux en natif : catégories, groupes par article, recherche, tri et actions.

Étape 2 (affichage) + étape 3 (actions) du plan natif : ouvrir le PDF, corriger le suivi,
marquer envoyé, supprimer, sélectionner pour fusionner.
"""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from vinted import sales
from vinted.parsing import norm_key
from vinted.storage import PDFS
from vinted.ui import actions, theme
from vinted.ui.tracking_dialog import TrackingDialog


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
    """Horodatage approximatif depuis une date RFC ou ISO (0 si inconnue)."""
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
    """Une ligne : sélection, informations utiles, actions."""

    def __init__(self, row, view, parent=None, show_title=True):
        super().__init__(parent)
        self.row = row
        self.view = view
        self.setObjectName("card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(10)

        self.check = QCheckBox()
        self.check.setChecked(row["id"] in view.selected)
        self.check.toggled.connect(lambda on: view.toggle_selected(row["id"], on))
        lay.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)

        left = QVBoxLayout()
        left.setSpacing(2)
        if show_title:
            title = QLabel(row.get("article") or "Article")
            title.setStyleSheet("font-weight: 600;")
            left.addWidget(title)
        left.addWidget(self._meta_label())
        when = QLabel(self._when(row))
        when.setObjectName("muted")
        if when.text():
            left.addWidget(when)
        lay.addLayout(left, 1)

        if row.get("account_label"):
            box = QLabel(row["account_label"])
            box.setObjectName("muted")
            lay.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        open_btn = QPushButton("Ouvrir")
        open_btn.setToolTip("Ouvrir le bordereau PDF")
        open_btn.clicked.connect(self._open)
        btns.addWidget(open_btn)

        track_btn = QPushButton("Suivi")
        track_btn.setToolTip("Voir, corriger le n° de suivi et l'état du colis")
        track_btn.clicked.connect(self._tracking)
        btns.addWidget(track_btn)

        if row.get("category") != sales.LAB_FINISHED:
            sent_btn = QPushButton("Annuler l'envoi" if row.get("manual_sent_at") else "Marquer envoyé")
            sent_btn.clicked.connect(self._toggle_sent)
            btns.addWidget(sent_btn)

        del_btn = QPushButton("✕")
        del_btn.setToolTip("Retirer ce bordereau de la liste")
        del_btn.clicked.connect(self._delete)
        btns.addWidget(del_btn)
        lay.addLayout(btns)

    # ---------- contenus ----------
    def _meta_label(self):
        bits = []
        if self.row.get("tracking"):
            carrier = self.row.get("carrier_label")
            line = f"N° {self.row['tracking']}"
            if carrier and carrier != "Transporteur inconnu":
                line += f" · {carrier}"
            bits.append(line)
        else:
            bits.append("pas de n° de suivi")
        if self.row.get("transaction"):
            bits.append(f"transaction {self.row['transaction']}")
        if self.row.get("weight"):
            bits.append(str(self.row["weight"]))
        label = QLabel(" · ".join(bits))
        label.setObjectName("muted")
        return label

    @staticmethod
    def _when(row):
        cat = row.get("category")
        if cat == sales.LAB_FINISHED and row.get("since"):
            return f"finalisée le {row['since'][:10]}"
        if row.get("sent_at"):
            return f"parti le {str(row['sent_at'])[:10]}"
        if row.get("deadline_raw"):
            return f"à envoyer avant le {row['deadline_raw']}"
        return ""

    # ---------- actions ----------
    def _open(self):
        pdf = PDFS / (self.row.get("pdf") or "")
        if pdf.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf)))

    def _tracking(self):
        dialog = TrackingDialog(self.row, self.window())
        dialog.exec()
        if dialog.changed:
            self.view.notify_changed()

    def _toggle_sent(self):
        if self.row.get("manual_sent_at"):
            actions.unmark_sent(self.row["id"])
        else:
            actions.mark_sent(self.row["id"])
        self.view.notify_changed()

    def _delete(self):
        ok, _ = actions.delete_label(self.row["id"])
        if ok:
            self.view.selected.discard(self.row["id"])
            self.view.notify_changed()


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
        self.selected = set()
        self.on_changed = None          # callback fourni par MainWindow
        self.on_selection = None        # callback (nombre sélectionné)
        self._host = QWidget()
        self._lay = QVBoxLayout(self._host)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(14)
        self.setWidget(self._host)

    # ---------- signaux internes ----------
    def notify_changed(self):
        self.selected.clear()
        if self.on_changed:
            self.on_changed()

    def toggle_selected(self, label_id, on):
        if on:
            self.selected.add(label_id)
        else:
            self.selected.discard(label_id)
        if self.on_selection:
            self.on_selection(len(self.selected))

    def selected_ids(self):
        return list(self.selected)

    # ---------- données ----------
    def set_rows(self, rows):
        self.rows = rows or []
        known = {r["id"] for r in self.rows}
        self.selected &= known
        if self.on_selection:
            self.on_selection(len(self.selected))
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
            lay.addWidget(LabelRow(row, self, show_title=self.compact))
        return box
