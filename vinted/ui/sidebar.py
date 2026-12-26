"""Barre latérale de navigation : teal Vinted dégradé, mode étendu ou icônes seules.

- Étendue (≥ 1080 px) : marque, boutons Bordereaux / Ventes & bénéfices, état de synchro,
  bouton Réglages et version.
- Repliée (< 1080 px) : seulement les icônes (info-bulles), largeur 68 px.
Les icônes sont recolorées selon l'état (actif = teal sur pastille blanche, inactif = clair).
"""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from vinted import APP_VERSION
from vinted.ui import theme

EXPANDED_WIDTH = 226
COLLAPSED_WIDTH = 68


def _mark_pixmap(size=38):
    """Pastille blanche arrondie avec un « V » teal (marque de l'application)."""
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(2, 2)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffffff"))
    painter.drawRoundedRect(0, 0, size, size, size * 0.28, size * 0.28)
    painter.setPen(QColor("#007782"))
    font = QFont("Segoe UI")
    font.setBold(True)
    font.setPixelSize(int(size * 0.62))
    painter.setFont(font)
    painter.drawText(0, 1, size, size, int(Qt.AlignmentFlag.AlignCenter), "V")
    painter.end()
    pix.setDevicePixelRatio(2.0)
    return pix


class _Brand(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        mark = QLabel()
        mark.setPixmap(_mark_pixmap(36))
        mark.setFixedSize(36, 36)
        mark.setStyleSheet("background: transparent;")
        lay.addWidget(mark)
        box = QWidget()
        box.setStyleSheet("background: transparent;")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.title = QLabel("Vinted")
        self.title.setObjectName("side-brand")
        self.sub = QLabel("Bordereaux & ventes")
        self.sub.setObjectName("side-sub")
        bl.addWidget(self.title)
        bl.addWidget(self.sub)
        self._box = box
        lay.addWidget(box, 1)

    def set_collapsed(self, collapsed):
        self._box.setVisible(not collapsed)


class Sidebar(QFrame):
    navigate = Signal(int)
    settings_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(EXPANDED_WIDTH)
        self.colors = theme.palette()
        self.collapsed = False
        self.current = 0
        self._nav = []  # (bouton, libellé, nom d'icône)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 16, 14, 14)
        lay.setSpacing(6)

        self.brand = _Brand()
        lay.addWidget(self.brand)
        lay.addSpacing(18)

        for index, label, icon_name in ((0, "Bordereaux", "inbox"), (1, "Ventes & bénéfices", "trend")):
            # « & » doit être doublé dans un QPushButton, sinon Qt le mange (raccourci clavier)
            btn = QPushButton(label.replace("&", "&&"))
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setIconSize(QSize(18, 18))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=index: self.navigate.emit(i))
            lay.addWidget(btn)
            self._nav.append((btn, label, icon_name))

        lay.addStretch(1)

        self.sync_label = QLabel("")
        self.sync_label.setObjectName("side-sub")
        self.sync_label.setWordWrap(True)
        self.sync_label.setStyleSheet("background: transparent;")
        lay.addWidget(self.sync_label)

        self.settings_btn = QPushButton("Réglages")
        self.settings_btn.setObjectName("nav")
        self.settings_btn.setIconSize(QSize(18, 18))
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self.settings_clicked.emit)
        lay.addWidget(self.settings_btn)

        self.version = QLabel(f"v{APP_VERSION}")
        self.version.setObjectName("side-sub")
        self.version.setStyleSheet("background: transparent;")
        lay.addWidget(self.version)

        self.set_page(0)
        self._apply_icons()

    # ---------- état ----------
    def set_page(self, index):
        self.current = index
        for i, (btn, _label, _icon) in enumerate(self._nav):
            btn.setChecked(i == index)
        self._apply_icons()

    def set_sync_status(self, text):
        self.sync_label.setText(text or "")
        self.sync_label.setToolTip(text or "")

    def set_collapsed(self, collapsed):
        collapsed = bool(collapsed)
        self.collapsed = collapsed
        self.setFixedWidth(COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH)
        self.brand.set_collapsed(collapsed)
        for btn, label, _icon in self._nav:
            btn.setText("" if collapsed else label.replace("&", "&&"))
            btn.setToolTip(label if collapsed else "")
            btn.setProperty("collapsed", collapsed)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.settings_btn.setText("" if collapsed else "Réglages")
        self.settings_btn.setToolTip("Réglages" if collapsed else "")
        self.settings_btn.setProperty("collapsed", collapsed)
        self.settings_btn.style().unpolish(self.settings_btn)
        self.settings_btn.style().polish(self.settings_btn)
        self.sync_label.setVisible(not collapsed)
        self.version.setVisible(not collapsed)

    def _apply_icons(self):
        c = self.colors
        for i, (btn, _label, icon_name) in enumerate(self._nav):
            color = c["accent"] if i == self.current else c["sidebar_ink"]
            btn.setIcon(theme.icon(icon_name, color=color, size=18))
        self.settings_btn.setIcon(theme.icon("settings", color=c["sidebar_ink"], size=18))
