"""Fenêtre « Suivi du colis » : n° de suivi, transporteur, état et événements.

Permet de corriger un n° erroné, de forcer le transporteur, d'interroger le service public
et de marquer le colis envoyé — les trois gestes qui débloquent un bordereau.
"""
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QVBoxLayout)

from vinted import tracking
from vinted.ui import actions, theme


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
        self.changed = False
        self.setWindowTitle("Suivi du colis")
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        title = QLabel(row.get("article") or "Bordereau")
        title.setStyleSheet("font-weight: 600; font-size: 15px;")
        title.setWordWrap(True)
        lay.addWidget(title)

        subtitle = QLabel(f"transaction {row.get('transaction') or '—'}")
        subtitle.setObjectName("muted")
        lay.addWidget(subtitle)

        line = QHBoxLayout()
        line.setSpacing(8)
        self.number = QLineEdit(row.get("tracking") or "")
        self.number.setPlaceholderText("N° de suivi")
        line.addWidget(self.number, 2)
        self.carrier = QComboBox()
        self.carrier.addItem("(détection automatique)", "")
        for key, info in tracking.CARRIERS.items():
            if key == "inconnu":
                continue
            self.carrier.addItem(info["label"], key)
        forced = row.get("carrier") or ""
        index = self.carrier.findData(forced)
        self.carrier.setCurrentIndex(max(0, index))
        line.addWidget(self.carrier, 1)
        lay.addLayout(line)

        self.state = QLabel(self._state_text(row))
        self.state.setWordWrap(True)
        lay.addWidget(self.state)

        self.events = QPlainTextEdit()
        self.events.setReadOnly(True)
        self.events.setMinimumHeight(140)
        self.events.setPlainText(self._events_text(row))
        lay.addWidget(self.events)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.check_btn = QPushButton("Vérifier maintenant")
        self.check_btn.clicked.connect(self.check)
        self.sent_btn = QPushButton("Marquer envoyé" if not row.get("manual_sent_at") else "Annuler l'envoi")
        self.sent_btn.clicked.connect(self.toggle_sent)
        save_btn = QPushButton("Enregistrer")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self.save)
        close_btn = QPushButton("Fermer")
        close_btn.clicked.connect(self.reject)
        foot.addWidget(self.check_btn)
        foot.addWidget(self.sent_btn)
        foot.addStretch(1)
        foot.addWidget(save_btn)
        foot.addWidget(close_btn)
        lay.addLayout(foot)

        self._worker = None

    # ---------- affichage ----------
    @staticmethod
    def _state_text(row):
        track = row.get("tracking_state") or {}
        if not track:
            return "Aucun état connu : clique sur « Vérifier maintenant »."
        bits = [track.get("label") or track.get("state") or "état inconnu"]
        if track.get("date"):
            bits.append(f"le {str(track['date'])[:16].replace('T', ' ')}")
        if row.get("tracking_state_label"):
            bits.append(f"({row['tracking_state_label']})")
        return " · ".join(bits)

    @staticmethod
    def _events_text(row):
        track = row.get("tracking_state") or {}
        events = track.get("events") or []
        if not events:
            return "Aucun événement enregistré."
        return "\n".join(f"{str(e.get('date') or '')[:16].replace('T', ' ')}  {e.get('label') or ''}"
                         for e in events)

    # ---------- actions ----------
    def _apply_result(self, result):
        track = result or {}
        fake = {"tracking_state": track, "tracking_state_label":
                tracking.TRACKING_STATE_LABELS.get(track.get("state"), "")}
        self.state.setText(self._state_text(fake))
        self.events.setPlainText(self._events_text(fake))

    def check(self):
        if self._worker and self._worker.isRunning():
            return
        self.check_btn.setEnabled(False)
        self.check_btn.setText("Vérification…")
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
            self.state.setText(f"Suivi indisponible : {message or 'réponse inattendue'}")
        self.changed = True

    def save(self):
        number = self.number.text().strip()
        carrier = self.carrier.currentData() or ""
        ok, message = actions.set_tracking(self.row["id"], number=number, carrier=carrier)
        if ok:
            self.row["tracking"] = tracking.norm_tracking(number)
            self.changed = True
        self.state.setToolTip(message)
        return ok

    def toggle_sent(self):
        if self.row.get("manual_sent_at"):
            ok, message = actions.unmark_sent(self.row["id"])
            if ok:
                self.row["manual_sent_at"] = None
                self.sent_btn.setText("Marquer envoyé")
        else:
            ok, message = actions.mark_sent(self.row["id"])
            if ok:
                self.row["manual_sent_at"] = True
                self.sent_btn.setText("Annuler l'envoi")
        self.changed = True
        self.state.setToolTip(message)
