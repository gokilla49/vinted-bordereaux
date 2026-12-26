"""Toast : petite notification flottante en bas de la fenêtre (confirmation d'action)."""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel

from vinted.ui import theme


class Toast(QFrame):
    """Bandeau arrondi qui apparaît en fondu, reste ~2,6 s puis s'efface."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("toast")
        self.colors = theme.palette()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 18, 10)
        lay.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        lay.addWidget(self.icon)
        self.label = QLabel("")
        lay.addWidget(self.label)
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.anim = QPropertyAnimation(self.effect, b"opacity", self)
        self.anim.finished.connect(self._on_anim_finished)
        self._fading_out = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fade_out)
        self.hide()

    def text(self):
        return self.label.text()

    def _style(self, tone):
        c = self.colors
        tones = {
            "ok": (c["accent"], c["accent_ink"], c["accent"]),
            "info": (c["card"], c["text"], c["line"]),
            "warn": (c["warn_bg"], c["warn"], c["warn"]),
            "error": (c["bad_bg"], c["bad"], c["bad"]),
        }
        bg, fg, border = tones.get(tone, tones["ok"])
        self.setStyleSheet(
            f"QFrame#toast {{ background: {bg}; border: 1px solid {border}; border-radius: 12px; }} "
            f"QFrame#toast QLabel {{ background: transparent; color: {fg}; font-weight: 600; }}")
        return fg

    def show_message(self, message, tone="ok", icon="check", duration=2600):
        fg = self._style(tone)
        text = str(message or "")
        if len(text) > 110:
            text = text[:107] + "…"
        self.label.setText(text)
        self.icon.setPixmap(theme.icon_pixmap(icon, fg, 18))
        self.layout().activate()
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()
        self.anim.stop()
        self._fading_out = False
        self.effect.setOpacity(0.0)
        self.anim.setDuration(140)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.start()
        self.timer.start(int(duration))

    def _on_anim_finished(self):
        if self._fading_out:
            self.hide()

    def _reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        bottom_margin = 18
        status = getattr(parent, "status", None)
        if status is not None and status.isVisible():
            bottom_margin += status.height()
        x = parent.width() - self.width() - 24
        y = parent.height() - self.height() - bottom_margin
        self.move(max(12, x), max(12, y))

    def _fade_out(self):
        self.anim.stop()
        self._fading_out = True
        self.anim.setDuration(220)
        self.anim.setStartValue(self.effect.opacity())
        self.anim.setEndValue(0.0)
        self.anim.start()
