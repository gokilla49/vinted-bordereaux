"""Fenêtre principale de l'interface native (PySide6).

Étape 1 du passage en natif : le socle. La fenêtre lit directement la base (aucun serveur
HTTP) et affiche déjà les catégories, leur nombre et une barre d'outils de recherche/tri.
Les listes de bordereaux elles-mêmes arrivent à l'étape 2.
"""
import os
import sys
import threading

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from vinted import sales
from vinted.storage import db_load
from vinted.ui import theme
from vinted.ui.actions import import_eml as actions_import
from vinted.ui.actions import merge_pdfs as actions_merge
from vinted.ui.labels_view import LabelsView

APP_TITLE = "Bordereaux & Ventes"


class CategoryStrip(QWidget):
    """Bandeau des catégories : nom + compteur + liseré de couleur (remplace le DOM)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = theme.palette()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(8)
        self._build({})

    def _build(self, counts):
        while self.row.count():
            item = self.row.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        for key, title, _hint in sales.LAB_CATEGORIES:
            chip = QFrame()
            chip.setObjectName("card")
            lay = QHBoxLayout(chip)
            lay.setContentsMargins(10, 6, 10, 6)
            lay.setSpacing(8)
            dot = QFrame()
            dot.setFixedSize(6, 22)
            dot.setStyleSheet(
                "background: %s; border-radius: 3px;" % self.colors[theme.CATEGORY_COLORS[key]])
            label = QLabel(title)
            label.setStyleSheet("font-weight: 600;")
            n = QLabel(str(counts.get(key, 0)))
            n.setObjectName("muted")
            lay.addWidget(dot)
            lay.addWidget(label)
            lay.addWidget(n)
            self.row.addWidget(chip)
        self.row.addStretch(1)

    def update_counts(self, counts):
        self._build(counts)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1280, 860)
        self.setMinimumSize(QSize(880, 560))
        self.colors = theme.palette()

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._header())

        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(18, 14, 18, 18)
        body_lay.setSpacing(12)
        # la vue existe avant la barre d'outils : ses signaux s'y connectent
        self.view = LabelsView()
        self.view.on_changed = self.refresh
        self.view.on_selection = self._update_merge
        body_lay.addWidget(self._toolbar())
        self.strip = CategoryStrip()
        body_lay.addWidget(self.strip)

        body_lay.addWidget(self.view, 1)
        outer.addWidget(body, 1)

        self.status = self.statusBar()
        self.status.showMessage("Prêt")
        self.refresh()

    # ---------- construction ----------
    def _header(self):
        header = QFrame()
        header.setObjectName("header")
        lay = QHBoxLayout(header)
        lay.setContentsMargins(18, 10, 18, 10)
        lay.setSpacing(8)

        title = QLabel("Vinted")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        lay.addWidget(title)

        self.tab_bordereaux = QPushButton("Bordereaux")
        self.tab_bordereaux.setObjectName("primary")
        self.tab_ventes = QPushButton("Ventes & bénéfices")
        self.tab_ventes.setEnabled(False)
        self.tab_ventes.setToolTip("Étape 5 du plan natif")
        lay.addWidget(self.tab_bordereaux)
        lay.addWidget(self.tab_ventes)
        lay.addStretch(1)

        self.sync_btn = QPushButton("Synchroniser les boîtes mail")
        self.sync_btn.setObjectName("primary")
        lay.addWidget(self.sync_btn)
        self.settings_btn = QPushButton("Réglages")
        lay.addWidget(self.settings_btn)
        return header

    def _toolbar(self):
        bar = QFrame()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher : article, n° de transaction, n° de suivi…")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search, 3)

        self.sort = QComboBox()
        self.sort.addItem("Urgence (échéance)", "urgence")
        self.sort.addItem("Plus récent", "recent")
        self.sort.addItem("Plus ancien", "ancien")
        self.sort.addItem("Article A → Z", "article")
        self.sort.addItem("Transporteur", "transporteur")
        self.sort.addItem("Montant", "montant")
        lay.addWidget(self.sort, 1)
        lay.addStretch(1)
        self.merge_btn = QPushButton("Fusionner")
        self.merge_btn.setEnabled(False)
        self.merge_btn.setToolTip("Fusionner les bordereaux cochés en un seul PDF")
        self.merge_btn.clicked.connect(self._merge_selected)
        lay.addWidget(self.merge_btn)
        self.compact_btn = QPushButton("Vue compacte")
        self.compact_btn.setCheckable(True)
        lay.addWidget(self.compact_btn)

        # câblage : recherche, tri, densité
        self.search.textChanged.connect(self._on_search)
        self.sort.currentIndexChanged.connect(
            lambda _i: self.view.set_sort(self.sort.currentData()))
        self.compact_btn.toggled.connect(self.view.set_compact)
        return bar

    def _on_search(self, text):
        """Recherche différée : on évite de reconstruire la liste à chaque frappe."""
        self._pending_query = text
        if getattr(self, "_search_timer", None) is None:
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.setInterval(140)
            self._search_timer.timeout.connect(
                lambda: self.view.set_query(getattr(self, "_pending_query", "")))
        self._search_timer.start()

    # ---------- sélection et fusion ----------
    def _update_merge(self, count):
        self.merge_btn.setText(f"Fusionner ({count})" if count else "Fusionner")
        self.merge_btn.setEnabled(bool(count))

    def _merge_selected(self):
        ids = self.view.selected_ids()
        if not ids:
            return
        data, count = actions_merge(ids)
        if not data:
            self.status.showMessage("Aucun PDF à fusionner pour cette sélection.")
            return
        import tempfile
        from pathlib import Path

        out = Path(tempfile.gettempdir()) / "bordereaux-fusionnes.pdf"
        out.write_bytes(data)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))
        self.status.showMessage(f"{count} bordereau(x) fusionné(s).")

    # ---------- glisser-déposer de .eml ----------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls()
                 if u.toLocalFile().lower().endswith(".eml")]
        if not paths:
            self.status.showMessage("Dépose des fichiers .eml uniquement.")
            return
        ok, message = actions_import(paths)
        self.status.showMessage(message if ok else "Import impossible.")
        self.refresh()

    # ---------- données ----------
    def refresh(self):
        """Relit la base et met à jour compteurs + liste (aucun HTTP)."""
        try:
            db = db_load()
            rows = sales.label_categories(db)
        except Exception as exc:  # ne jamais bloquer la fenêtre sur une erreur de données
            self.status.showMessage("Lecture impossible : %s" % exc)
            return
        counts = {}
        for row in rows:
            counts[row["category"]] = counts.get(row["category"], 0) + 1
        self.strip.update_counts(counts)
        self.view.set_rows(rows)
        accounts = len(db.get("accounts") or {})
        self.status.showMessage("%d bordereaux · %d boîte(s) mail" % (len(rows), accounts))


def run(argv=None):
    """Lance la fenêtre native. Renvoie le code de sortie."""
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setOrganizationName("BordereauxVentes")
    theme.apply(app)
    win = MainWindow()
    win.show()

    smoke = os.environ.get("VINTED_SMOKE_SECONDS")
    if smoke:
        QTimer.singleShot(int(float(smoke) * 1000), app.quit)

    return app.exec()
