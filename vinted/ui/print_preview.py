"""Aperçu avant impression : montre les pages 10 × 15 cm exactement comme elles seront envoyées.

Chaque image fournie par `actions.preview_labels` est déjà recadrée sur le cadre de l'étiquette,
pivotée si besoin, ajustée à 100 × 150 mm et filigranée : ce que l'on voit dans ce dialogue est
ce que l'imprimante recevra. L'impression réelle n'est lancée qu'après « Imprimer ».

Le dialogue est responsive : vignettes à gauche et grand aperçu à droite en large, vignettes en
bande horizontale au-dessus de l'aperçu sous 720 px, et il s'ouvre à une taille qui tient dans
l'écran disponible. Les vignettes sont générées en double résolution (nettes en 125–200 %).
"""
from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QBoxLayout, QDialog, QFrame,
                               QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QVBoxLayout)

from vinted.ui import theme

THUMB_SIZE = QSize(84, 126)
NARROW_WIDTH = 720
WIDGETSIZE_MAX = 16777215


class PrintPreviewDialog(QDialog):
    """Pages finales (QImage 10 × 15 cm) + confirmation : Annuler ou Imprimer."""

    def __init__(self, pages, printer_name="", message="", parent=None):
        super().__init__(parent)
        c = theme.palette()
        self.setWindowTitle("Aperçu avant impression")
        self.setModal(True)
        self.pages = [p for p in (pages or []) if isinstance(p, QImage) and not p.isNull()]
        self.current = 0
        self._pixmap = QPixmap()
        self.printer_name = str(printer_name or "").strip()
        self._narrow = None
        self.setMinimumSize(480, 440)
        self._fit_to_screen(parent)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        title = QLabel("Aperçu avant impression")
        title.setStyleSheet("font-weight: 700; font-size: 16px;")
        lay.addWidget(title)

        subtitle = QLabel("Ce qui sera imprimé après recadrage : chaque page en 10 × 15 cm, "
                          "avec le nom de l'article en filigrane s'il est activé.")
        subtitle.setObjectName("muted")
        subtitle.setWordWrap(True)
        subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(subtitle)

        self.info = QLabel(message or "")
        self.info.setWordWrap(True)
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.info.setStyleSheet(
            f"color: {c['warn'] if 'ignor' in (message or '').lower() else c['muted']};")
        self.info.setVisible(bool(message))
        lay.addWidget(self.info)

        self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.body.setSpacing(12)

        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListView.ViewMode.IconMode)
        self.thumbs.setIconSize(THUMB_SIZE)
        self.thumbs.setSpacing(6)
        self.thumbs.setMovement(QListView.Movement.Static)
        self.thumbs.setResizeMode(QListView.ResizeMode.Adjust)
        self.thumbs.setFlow(QListView.Flow.LeftToRight)
        self.thumbs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.thumbs.currentRowChanged.connect(self._on_pick)
        text_h = self.thumbs.fontMetrics().height()
        self._item_size = QSize(THUMB_SIZE.width() + 26,
                                THUMB_SIZE.height() + text_h + 18)
        self.thumbs.setGridSize(QSize(self._item_size.width() + 4,
                                      self._item_size.height() + 6))
        icon_2x = THUMB_SIZE * 2
        for i, page in enumerate(self.pages):
            thumb = page.scaled(icon_2x, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            pix = QPixmap.fromImage(thumb)
            pix.setDevicePixelRatio(2.0)
            item = QListWidgetItem(QIcon(pix), f"Page {i + 1}")
            item.setSizeHint(self._item_size)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            item.setToolTip(f"Page {i + 1} sur {len(self.pages)}")
            self.thumbs.addItem(item)
        self.body.addWidget(self.thumbs, 0)

        stage = QFrame()
        stage.setObjectName("previewStage")
        stage.setStyleSheet(
            f"QFrame#previewStage {{ background: {c['line_soft']}; border: 1px solid {c['line']}; "
            "border-radius: 12px; }")
        stage_lay = QVBoxLayout(stage)
        stage_lay.setContentsMargins(12, 12, 12, 12)
        stage_lay.setSpacing(8)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.preview.setMinimumSize(200, 160)
        self.preview.setStyleSheet("background: transparent; border: 0;")
        self.preview.installEventFilter(self)
        stage_lay.addWidget(self.preview, 1)
        self.caption = QLabel("")
        self.caption.setObjectName("muted")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setStyleSheet("background: transparent; border: 0;")
        stage_lay.addWidget(self.caption)
        self.body.addWidget(stage, 1)
        lay.addLayout(self.body, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.printer_label = QLabel()
        self.printer_label.setWordWrap(True)
        self.printer_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if self.printer_name:
            self.printer_label.setText(f"Imprimante : {self.printer_name}")
            self.printer_label.setObjectName("muted")
        else:
            self.printer_label.setText("Aucune imprimante détectée — choisis-en une dans "
                                       "Réglages → Impression des bordereaux.")
            self.printer_label.setStyleSheet(f"color: {c['warn']};")
        foot.addWidget(self.printer_label, 1)

        self.reject_btn = QPushButton("Annuler")
        self.reject_btn.setIcon(theme.icon("close", c["text"], 15))
        self.reject_btn.clicked.connect(self.reject)
        foot.addWidget(self.reject_btn)

        self.print_btn = QPushButton("Imprimer")
        self.print_btn.setIcon(theme.icon("printer", c["accent_ink"], 15))
        self.print_btn.setObjectName("primary")
        self.print_btn.setDefault(True)
        self.print_btn.setEnabled(bool(self.pages) and bool(self.printer_name))
        self.print_btn.clicked.connect(self.accept)
        foot.addWidget(self.print_btn)
        lay.addLayout(foot)

        self._apply_responsive(self.width())
        if self.pages:
            self.thumbs.setCurrentRow(0)
        else:
            self.caption.setText("Aucune page à imprimer.")

    # ---------- taille / responsive ----------
    def _fit_to_screen(self, parent=None):
        """Ouvre le dialogue à une taille qui tient dans l'écran disponible."""
        screen = parent.screen() if parent is not None else None
        screen = screen or QApplication.primaryScreen()
        if screen is None:
            self.resize(940, 700)
            return
        avail = screen.availableGeometry()
        width = max(self.minimumWidth(), min(940, avail.width() - 48))
        height = max(self.minimumHeight(), min(700, avail.height() - 64))
        self.resize(width, height)
        self.move(avail.x() + (avail.width() - width) // 2,
                  avail.y() + (avail.height() - height) // 2)

    def _apply_responsive(self, width=None):
        width = self.width() if width is None else width
        narrow = width < NARROW_WIDTH
        if self._narrow == narrow:
            return
        self._narrow = narrow
        self.body.setDirection(QBoxLayout.Direction.TopToBottom if narrow
                               else QBoxLayout.Direction.LeftToRight)
        self.body.setStretch(0, 0)
        self.body.setStretch(1, 1)
        if narrow:
            # bande horizontale de vignettes au-dessus de l'aperçu
            self.thumbs.setMinimumWidth(0)
            self.thumbs.setMaximumWidth(WIDGETSIZE_MAX)
            self.thumbs.setFixedHeight(self._item_size.height() + 22)
            self.thumbs.setWrapping(False)
            self.thumbs.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.thumbs.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        else:
            self.thumbs.setFixedWidth(154)
            self.thumbs.setMinimumHeight(0)
            self.thumbs.setMaximumHeight(WIDGETSIZE_MAX)
            self.thumbs.setWrapping(True)
            self.thumbs.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.thumbs.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    # ---------- aperçu ----------
    def _on_pick(self, row):
        if row < 0 or row >= len(self.pages):
            return
        self.current = row
        self._pixmap = QPixmap.fromImage(self.pages[row])
        self.caption.setText(f"Page {row + 1} / {len(self.pages)}")
        self._scale()

    def _scale(self):
        if self._pixmap.isNull():
            self.preview.clear()
            return
        dpr = float(self.devicePixelRatioF() or 1.0)
        area = self.preview.size()
        target = QSize(max(40, int(area.width() * dpr) - 6),
                       max(40, int(area.height() * dpr) - 6))
        scaled = self._pixmap.scaled(target, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        self.preview.setPixmap(scaled)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_responsive(self.width())
        self._scale()
        QTimer.singleShot(0, self._scale)

    def eventFilter(self, obj, event):
        if obj is self.preview and event.type() == QEvent.Type.Resize:
            self._scale()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive(event.size().width())
        self._scale()
