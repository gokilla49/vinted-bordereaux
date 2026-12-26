"""Fenêtre « Suivi du colis » : n° de suivi, transporteur, état et événements.

Présentation en cartes (champs / état du colis), boutons à icônes. Permet de corriger un n°
erroné, de forcer le transporteur, d'interroger le service public, d'ouvrir la page du
transporteur et de marquer le colis envoyé — les gestes qui débloquent un bordereau.
"""
from datetime import datetime

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout)

from vinted import tracking
from vinted.ui import actions, theme


def _day(value):
    """Date ISO → « jj/mm/aaaa » (comme l'ancienne interface), texte brut sinon."""
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)[:10]


class _CheckWorker(QThread):
    """Appel réseau hors du fil de l'interface (sinon la fenêtre se figerait)."""

    done = Signal(bool, str, dict)

    def __init__(self, label_id):
        super().__init__()
        self.label_id = label_id

    def run(self):
        ok, message, result = actions.check_tracking(self.label_id)
        self.done.emit(ok, message, result or {})


class TrackingDialog(QDialog):
    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.row = row
        self.colors = theme.palette()
        c = self.colors
        self.changed = False
        self.setWindowTitle("Suivi du colis")
        self.setMinimumWidth(600)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        title = QLabel(row.get("article") or "Bordereau")
        title.setStyleSheet("font-weight: 700; font-size: 16px;")
        title.setWordWrap(True)
        lay.addWidget(title)

        subtitle = QLabel(f"transaction {row.get('transaction') or '—'}")
        subtitle.setObjectName("muted")
        lay.addWidget(subtitle)

        # ----- carte : n° de suivi + transporteur -----
        card = QFrame()
        card.setObjectName("card")
        fl = QVBoxLayout(card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(8)

        def field_label(text):
            lab = QLabel(text)
            lab.setObjectName("muted")
            lab.setMinimumWidth(92)
            return lab

        line = QHBoxLayout()
        line.setSpacing(8)
        line.addWidget(field_label("N° de suivi"))
        self.number = QLineEdit(row.get("tracking") or "")
        self.number.setPlaceholderText("N° de suivi")
        line.addWidget(self.number, 2)
        self.copy_btn = QPushButton("Copier")
        self.copy_btn.setIcon(theme.icon("copy", c["text"], 15))
        self.copy_btn.setToolTip("Copier le n° de suivi")
        self.copy_btn.clicked.connect(self.copy_number)
        line.addWidget(self.copy_btn)
        fl.addLayout(line)

        line2 = QHBoxLayout()
        line2.setSpacing(8)
        line2.addWidget(field_label("Transporteur"))
        self.carrier = QComboBox()
        self.carrier.addItem("(détection automatique)", "")
        for key, info in tracking.CARRIERS.items():
            if key == "inconnu":
                continue
            self.carrier.addItem(info["label"], key)
        forced = row.get("carrier") or ""
        index = self.carrier.findData(forced)
        self.carrier.setCurrentIndex(max(0, index))
        line2.addWidget(self.carrier, 1)
        fl.addLayout(line2)
        lay.addWidget(card)

        # ----- carte : état du colis + événements -----
        card2 = QFrame()
        card2.setObjectName("card")
        sl = QVBoxLayout(card2)
        sl.setContentsMargins(16, 12, 16, 12)
        sl.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        ic = QLabel()
        ic.setFixedSize(17, 17)
        ic.setPixmap(theme.icon_pixmap("truck", c["accent"], 17))
        ic.setStyleSheet("background: transparent;")
        head.addWidget(ic)
        st = QLabel("État du colis")
        st.setStyleSheet("font-weight: 700; font-size: 14px;")
        head.addWidget(st, 1)
        sl.addLayout(head)
        self.state = QLabel(self._state_text(row))
        self.state.setWordWrap(True)
        self.state.setTextFormat(Qt.TextFormat.RichText)
        sl.addWidget(self.state)
        self.events = QPlainTextEdit()
        self.events.setObjectName("events")
        self.events.setReadOnly(True)
        self.events.setMinimumHeight(120)
        self.events.setPlainText(self._events_text(row))
        sl.addWidget(self.events)
        lay.addWidget(card2)

        self.msg = QLabel("")
        self.msg.setObjectName("muted")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)

        # ----- boutons (2 rangées : actions de vérification puis validation) -----
        foot1 = QHBoxLayout()
        foot1.setSpacing(8)
        self.check_btn = QPushButton("Vérifier maintenant")
        self.check_btn.setIcon(theme.icon("refresh", c["text"], 15))
        self.check_btn.clicked.connect(self.check)
        self.quick_btn = QPushButton("Ouvrir + marquer envoyé")
        self.quick_btn.setIcon(theme.icon("external", c["text"], 15))
        self.quick_btn.setToolTip("Ouvre la page du transporteur et marque le colis envoyé en un clic "
                                  "(transporteurs sans suivi public, ex. Mondial Relay)")
        self.quick_btn.clicked.connect(self.open_and_mark_sent)
        self.link_btn = QPushButton("Page du transporteur")
        self.link_btn.setIcon(theme.icon("external", c["text"], 15))
        self.link_btn.setToolTip("Ouvrir le suivi du colis sur le site du transporteur")
        self.link_btn.clicked.connect(self.open_carrier_page)
        foot1.addWidget(self.check_btn)
        foot1.addWidget(self.quick_btn)
        foot1.addWidget(self.link_btn)
        foot1.addStretch(1)
        lay.addLayout(foot1)

        foot2 = QHBoxLayout()
        foot2.setSpacing(8)
        self.sent_btn = QPushButton()
        self.sent_btn.clicked.connect(self.toggle_sent)
        save_btn = QPushButton("Enregistrer")
        save_btn.setIcon(theme.icon("check", c["accent_ink"], 15))
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self.save)
        close_btn = QPushButton("Fermer")
        close_btn.setIcon(theme.icon("close", c["text"], 15))
        close_btn.clicked.connect(self.reject)
        foot2.addStretch(1)
        foot2.addWidget(self.sent_btn)
        foot2.addWidget(save_btn)
        foot2.addWidget(close_btn)
        lay.addLayout(foot2)

        self._update_sent_btn()
        self.number.textChanged.connect(self._sync_link)
        self.carrier.currentIndexChanged.connect(self._sync_link)
        self._sync_link()
        self._worker = None

    def _update_sent_btn(self):
        c = self.colors
        sent = bool(self.row.get("manual_sent_at"))
        self.sent_btn.setText("Annuler l'envoi" if sent else "Marquer envoyé")
        self.sent_btn.setIcon(theme.icon("close" if sent else "check", c["text"], 15))

    # ---------- affichage ----------
    @staticmethod
    def _state_text(row):
        bits = []
        if row.get("tracking"):
            carrier = row.get("carrier")
            if carrier and carrier != "inconnu":
                bits.append(str(row.get("carrier_label") or carrier))
            else:
                bits.append("transporteur non reconnu : choisis-le ci-dessous")
        track = row.get("tracking_state") or {}
        if track.get("checked_at"):
            bits.append(f"vérifié le {_day(track['checked_at'])}")
        lines = []
        if bits:
            lines.append(" · ".join(bits))
        if track:
            state = row.get("tracking_state_label") or track.get("label") or track.get("state") or ""
            detail = f"<b>{state}</b>" if state else ""
            label = track.get("label") or ""
            if label and label != state and label != track.get("state"):
                detail += (" — " if detail else "") + str(label)
            if track.get("date"):
                detail += f" ({_day(track['date'])})"
            if detail:
                lines.append(detail)
        return "<br>".join(lines) if lines else "Aucun état connu : clique sur « Vérifier maintenant »."

    @staticmethod
    def _events_text(row):
        track = row.get("tracking_state") or {}
        events = track.get("events") or []
        if not events:
            return "Aucun événement enregistré."
        return "\n".join(f"{str(e.get('date') or '')[:16].replace('T', ' ')}  {e.get('label') or ''}"
                         for e in events)

    def _apply_result(self, result):
        track = result or {}
        fake = {"tracking_state": track, "tracking_state_label":
                tracking.TRACKING_STATE_LABELS.get(track.get("state"), ""),
                "tracking": track.get("carrier") or self.row.get("tracking"),
                "carrier": track.get("carrier") or self.row.get("carrier"),
                "carrier_label": tracking.CARRIERS.get(track.get("carrier") or "", {}).get("label")}
        self.state.setText(self._state_text(fake))
        self.events.setPlainText(self._events_text(fake))

    # ---------- actions ----------
    def _effective(self):
        """(transporteur effectif, n° normalisé) d'après les champs saisis."""
        number = tracking.norm_tracking(self.number.text())
        if not number:
            return "", ""
        carrier = self.carrier.currentData() or tracking.carrier_detect(number)
        return carrier, number

    def _carrier_url(self):
        carrier, number = self._effective()
        return tracking.tracking_url(carrier, number) if number else ""

    def _sync_link(self):
        carrier, number = self._effective()
        url = self._carrier_url()
        trackable = bool(number) and carrier in tracking.TRACKING_PROVIDERS
        # transporteur sans suivi public (Mondial Relay, GLS, DPD…) : un seul bouton combiné
        manual_only = bool(url) and not trackable
        self.copy_btn.setEnabled(bool(number))
        self.link_btn.setEnabled(bool(url))
        self.link_btn.setToolTip(url or "Aucune page de suivi publique pour ce transporteur "
                                        "(Mondial Relay : pas de suivi public).")
        self.quick_btn.setVisible(manual_only)
        self.link_btn.setVisible(not manual_only)
        self.check_btn.setVisible(not manual_only)

    def copy_number(self):
        _carrier, number = self._effective()
        if not number:
            self.msg.setText("Aucun n° de suivi à copier.")
            return
        QApplication.clipboard().setText(number)
        self.msg.setText("N° de suivi copié.")

    def open_carrier_page(self):
        url = self._carrier_url()
        if url:
            QDesktopServices.openUrl(QUrl(url))
        else:
            self.msg.setText("Aucune page de suivi publique pour ce transporteur.")

    def open_and_mark_sent(self):
        """Transporteurs sans suivi public : ouvre la page et marque le colis envoyé en un clic."""
        url = self._carrier_url()
        if not url:
            self.msg.setText("Aucune page de suivi publique pour ce transporteur.")
            return
        if not self.save():  # enregistre d'abord un éventuel n° / transporteur corrigé
            return
        QDesktopServices.openUrl(QUrl(url))
        if self.row.get("manual_sent_at"):
            self.msg.setText("Page du transporteur ouverte (colis déjà marqué envoyé).")
            return
        ok, message = actions.mark_sent(self.row["id"])
        if ok:
            self.row["manual_sent_at"] = True
            self._update_sent_btn()
            self.changed = True
            self.msg.setText("Page du transporteur ouverte et colis marqué envoyé.")
        else:
            self.msg.setText(message or "Marquage impossible.")

    def check(self):
        if self._worker and self._worker.isRunning():
            return
        if not tracking.norm_tracking(self.number.text()):
            self.msg.setText("Renseigne d'abord un n° de suivi.")
            return
        self.check_btn.setEnabled(False)
        self.check_btn.setText("Vérification…")
        self.msg.setText("Interrogation du transporteur…")
        # on enregistre d'abord un éventuel n° corrigé
        self.save()
        self._worker = _CheckWorker(self.row["id"])
        self._worker.done.connect(self._on_checked)
        self._worker.start()

    def _on_checked(self, ok, message, result):
        self.check_btn.setEnabled(True)
        self.check_btn.setText("Vérifier maintenant")
        if result:
            self._apply_result(result)
        if not ok:
            self.msg.setText("Suivi indisponible : " + (message or "réponse inattendue"))
        elif tracking.tracking_shipped(result):
            self.msg.setText("Colis parti : le bordereau passe en « envoyés ».")
        else:
            self.msg.setText(message or (result or {}).get("label") or "Suivi récupéré.")
        self.changed = True

    def save(self):
        number = self.number.text().strip()
        carrier = self.carrier.currentData() or ""
        ok, message = actions.set_tracking(self.row["id"], number=number, carrier=carrier)
        if ok:
            self.row["tracking"] = tracking.norm_tracking(number)
            self.row["carrier"] = carrier
            self.changed = True
        self.msg.setText(message)
        return ok

    def toggle_sent(self):
        if self.row.get("manual_sent_at"):
            ok, message = actions.unmark_sent(self.row["id"])
            if ok:
                self.row["manual_sent_at"] = None
        else:
            ok, message = actions.mark_sent(self.row["id"])
            if ok:
                self.row["manual_sent_at"] = True
        self._update_sent_btn()
        self.changed = True
        self.msg.setText(message)
