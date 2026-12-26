"""Liste des bordereaux en natif : catégories, groupes par article, recherche, tri et actions.

Étape 2 (affichage) + étape 3 (actions) du plan natif : ouvrir le PDF, corriger le suivi,
marquer envoyé, supprimer, sélectionner pour fusionner. Parité avec l'ancienne page web :
vignettes photo, chips d'urgence, preuves d'envoi, lien de suivi cliquable, fusion de groupe.
"""
import email.utils
from datetime import datetime
from html import escape as _esc

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from vinted import sales
from vinted.parsing import norm_key
from vinted.storage import PDFS
from vinted.ui import actions, theme
from vinted.ui.photos import Thumb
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
    if not value:
        return 0
    try:
        if "," in value:  # « Mon, 30 Nov 2026 21:27:41 +0000 »
            return email.utils.parsedate_to_datetime(value).timestamp()
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0


def _day(value):
    """Date ISO → « jj/mm/aaaa » (comme l'ancienne interface), texte brut sinon."""
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)[:10]


class LabelRow(QFrame):
    """Une ligne : sélection, informations utiles, actions."""

    def __init__(self, row, view, parent=None, show_title=True, show_account=False,
                 show_thumb=False, now=None):
        super().__init__(parent)
        self.row = row
        self.view = view
        self._now = now or datetime.now()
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
            title_line = QHBoxLayout()
            title_line.setSpacing(8)
            if show_thumb and row.get("photo"):
                title_line.addWidget(Thumb(row["photo"], 32))
            title = QLabel(row.get("article") or "Article")
            title.setStyleSheet("font-weight: 600;")
            title.setWordWrap(True)
            title_line.addWidget(title, 1)
            left.addLayout(title_line)
        left.addWidget(self._track_label())
        detail = self._detail_text()
        if detail:
            left.addWidget(self._rich_label(detail))
        lay.addLayout(left, 1)

        if show_account and row.get("account_label"):
            box = QLabel(str(row["account_label"]))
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
    def _rich_label(self, html):
        lab = QLabel()
        lab.setTextFormat(Qt.TextFormat.RichText)
        lab.setText(html)
        lab.setWordWrap(True)
        lab.setStyleSheet("color: %s;" % self.view.colors["muted"])
        return lab

    def _track_label(self):
        """Ligne « N° suivi … · transporteur · transaction · poids » (n° cliquable si URL)."""
        c = self.view.colors
        row = self.row
        if not row.get("tracking"):
            return self._rich_label(f'<span style="color:{c["muted"]}">pas de n° de suivi</span>')
        num = _esc(str(row["tracking"]))
        url = row.get("tracking_url")
        if url:
            num_html = (f'<a href="{_esc(str(url), quote=True)}" style="color:{c["accent"]}; '
                        f'text-decoration:none;">{num}</a>')
        else:
            num_html = f'<b style="color:{c["text"]}">{num}</b>'
        bits = [f"N° suivi {num_html}"]
        carrier = row.get("carrier")
        if carrier and carrier != "inconnu":
            bits.append(_esc(str(row.get("carrier_label") or "")))
        if row.get("transaction"):
            bits.append("transaction " + _esc(str(row["transaction"])))
        if row.get("weight"):
            bits.append(_esc(str(row["weight"])))
        lab = self._rich_label(f'<span style="color:{c["muted"]}">{" · ".join(bits)}</span>')
        lab.setOpenExternalLinks(True)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        return lab

    def _chip(self):
        """Chip « expiré » / « bientôt » : mêmes règles que l'ancienne interface web."""
        row = self.row
        cat, src = row.get("category"), row.get("sent_source")
        if (src and src != "delai") or cat in (sales.LAB_FINISHED, sales.LAB_CANCELLED):
            return None
        deadline = row.get("deadline")
        if not deadline:
            return None
        try:
            hours = (datetime.fromisoformat(deadline) - self._now).total_seconds() / 3600
        except (TypeError, ValueError):
            return None
        if hours < 0:
            return ("expiré", "bad", "bad_bg")
        if hours < 48:
            return ("bientôt", "warn", "warn_bg")
        return None

    def _sent_html(self):
        """Ce qui a fait passer le bordereau plus loin : toi, le transporteur, l'échéance."""
        row, c = self.row, self.view.colors
        cat, src = row.get("category"), row.get("sent_source")

        def tag(text, col, bg):
            return (f'<span style="background-color:{c[bg]}; color:{c[col]}; '
                    f'font-weight:600;">&nbsp;{text}&nbsp;</span>')

        if cat == sales.LAB_FINISHED:
            return f"finalisée le {_day(row.get('since'))}" if row.get("since") else ""
        if src == "manuel":
            return f'{tag("envoyé", "ok", "ok_bg")} marqué à la main le {_day(row.get("sent_at"))}'
        if src == "suivi":
            when = f" le {_day(row.get('sent_at'))}" if row.get("sent_at") else ""
            return f'{tag("envoyé", "ok", "ok_bg")} {_esc(str(row.get("tracking_state_label") or "suivi"))}{when}'
        if src == "delai":
            return f'{tag("envoyé", "warn", "warn_bg")} échéance dépassée le {_day(row.get("sent_at"))}'
        track = row.get("tracking_state") or {}
        if track.get("state"):
            date = f" ({_day(track.get('date'))})" if track.get("date") else ""
            label = row.get("tracking_state_label") or track.get("state")
            return f"suivi : {_esc(str(label))}{date}"
        return ""

    def _detail_text(self):
        row, c = self.row, self.view.colors
        parts = []
        if row.get("deadline_raw"):
            when = f'<b style="color:{c["text"]}">{_esc(str(row["deadline_raw"]))}</b>'
            if row.get("category") == sales.LAB_TO_SEND:
                parts.append(f"à envoyer avant le {when}")
            else:
                parts.append(f"échéance d'envoi : {when}")
        chip = self._chip()
        if chip:
            text, col, bg = chip
            parts.append(f'<span style="background-color:{c[bg]}; color:{c[col]}; '
                         f'font-weight:600;">&nbsp;{text}&nbsp;</span>')
        sent = self._sent_html()
        if sent:
            parts.append(sent)
        return " · ".join(parts)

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
        self.on_merge = None            # callback (liste d'ids) pour fusionner un groupe
        self.imap_configured = False    # au moins une boîte mail utilisable
        self._now = datetime.now()
        self._multi_account = False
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
        self._now = datetime.now()
        self._multi_account = len({r.get("account") for r in self.rows if r.get("account")}) > 1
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
            if self.rows and (self.query or self.account):
                text = ("Aucun bordereau dans cette boîte pour l'instant." if not self.query
                        else "Aucun bordereau ne correspond.")
            elif self.query:
                text = "Aucun bordereau ne correspond."
            else:
                text = ("Aucun bordereau pour l'instant.\n"
                        + ("Clique sur « Synchroniser les boîtes mail »." if self.imap_configured
                           else "Clique sur « Réglages » pour ajouter une boîte mail."))
            empty = QLabel(text)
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
        for r in rows:
            g = r.get("group") or r.get("article") or ""
            groups.setdefault(g, []).append(r)
        return sorted(groups.items(),
                      key=lambda kv: norm_key(kv[1][0].get("article") or kv[0]))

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
            hl.setSpacing(10)
            photo = items[0].get("photo")
            if photo:
                hl.addWidget(Thumb(photo, 44))
            name = QLabel(items[0].get("article") or group)
            name.setStyleSheet("font-weight: 600;")
            name.setWordWrap(True)
            hl.addWidget(name, 1)
            if len(items) > 1:
                many = QLabel(f"{len(items)} bordereaux")
                many.setObjectName("muted")
                hl.addWidget(many)
                merge_btn = QPushButton("Fusionner le groupe")
                merge_btn.setToolTip("Fusionner les bordereaux de cet article en un seul PDF")
                merge_btn.setObjectName("primary")
                merge_btn.clicked.connect(lambda _=False, ids=[r["id"] for r in items]:
                                          self._merge_group(ids))
                hl.addWidget(merge_btn)
            lay.addWidget(head)

        for row in items:
            lay.addWidget(LabelRow(row, self, show_title=self.compact, show_account=self._multi_account,
                                   show_thumb=self.compact, now=self._now))
        return box

    def _merge_group(self, ids):
        if self.on_merge:
            self.on_merge(list(ids))
