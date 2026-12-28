"""Aperçu avant impression : montre les pages 10 × 15 cm exactement comme elles seront envoyées.

Chaque image fournie par `actions.preview_labels` est déjà recadrée sur le cadre de l'étiquette,
pivotée si besoin, ajustée à 100 × 150 mm et filigranée : ce que l'on voit dans ce dialogue est
ce que l'imprimante recevra. L'impression réelle n'est lancée qu'après « Imprimer ».
"""
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFrame, QHBoxLayout, QLabel, QListView,
                               QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout)

from vinted.ui import theme

THUMB_SIZE = QSize(92, 138)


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
        self.setMinimumSize(700, 520)
        self.resize(940, 700)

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

        body = QHBoxLayout()
        body.setSpacing(12)

        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListView.ViewMode.IconMode)
        self.thumbs.setIconSize(THUMB_SIZE)
        self.thumbs.setGridSize(QSize(128, 166))
        self.thumbs.setSpacing(6)
        self.thumbs.setMovement(QListView.Movement.Static)
        self.thumbs.setResizeMode(QListView.ResizeMode.Adjust)
        self.thumbs.setWrapping(True)
        self.thumbs.setFlow(QListView.Flow.LeftToRight)
        self.thumbs.setFixedWidth(152)
        self.thumbs.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.thumbs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.thumbs.currentRowChanged.connect(self._on_pick)
        for i, page in enumerate(self.pages):
            thumb = page.scaled(THUMB_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            item = QListWidgetItem(QIcon(QPixmap.fromImage(thumb)), f"Page {i + 1}")
            item.setSizeHint(QSize(118, 160))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.thumbs.addItem(item)
        body.addWidget(self.thumbs, 0)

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
        self.preview.setMinimumSize(300, 340)
        self.preview.setStyleSheet("background: transparent; border: 0;")
        stage_lay.addWidget(self.preview, 1)
        self.caption = QLabel("")
        self.caption.setObjectName("muted")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setStyleSheet("background: transparent; border: 0;")
        stage_lay.addWidget(self.caption)
        body.addWidget(stage, 1)
        lay.addLayout(body, 1)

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

        if self.pages:
            self.thumbs.setCurrentRow(0)
        else:
            self.caption.setText("Aucune page à imprimer.")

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
        area = self.preview.size()
        target = QSize(max(40, area.width() - 6), max(40, area.height() - 6))
        self.preview.setPixmap(self._pixmap.scaled(
            target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def showEvent(self, event):
        super().showEvent(event)
        self._scale()
        QTimer.singleShot(0, self._scale)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale()
