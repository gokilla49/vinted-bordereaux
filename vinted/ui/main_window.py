"""Fenêtre principale de l'interface native (PySide6).

Deux pages (bordereaux, ventes), réglages des boîtes mail, synchronisation en tâche de fond.
Aucun serveur HTTP : la fenêtre lit et écrit directement dans `data/vinted.db`.
"""
import os
import sys

from PySide6.QtCore import QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from vinted import accounts, sales, services, tracking
from vinted.storage import STATIC, db_load, db_save
from vinted.ui import theme
from vinted.ui.actions import import_eml as actions_import
from vinted.ui.actions import merge_pdfs as actions_merge
from vinted.ui.labels_view import LabelsView
from vinted.ui.sales_page import SalesPage
from vinted.ui.settings_dialog import SettingsDialog
from vinted.ui.sync import sync_all

APP_TITLE = "Bordereaux & Ventes"


class _SyncWorker(QThread):
    done = Signal(dict)

    def __init__(self, days=None):
        super().__init__()
        self.days = days

    def run(self):
        try:
            self.done.emit(sync_all(days=self.days))
        except Exception as exc:  # ne jamais laisser le fil mourir en silence
            self.done.emit({"ok": False, "message": f"Synchronisation impossible : {exc}"})


class _TrackingWorker(QThread):
    """Vérification globale des suivis (réseau) hors du fil de l'interface."""

    done = Signal(dict)

    def run(self):
        try:
            db = db_load()
            summary = tracking.tracking_refresh(db, limit=60, min_age_hours=0)
            db_save(db)
            self.done.emit(summary)
        except Exception as exc:
            self.done.emit({"checked": 0, "shipped": 0,
                            "errors": [{"error": str(exc)[:160]}]})


class CategoryStrip(QWidget):
    """Bandeau des catégories : nom + compteur + liseré de couleur."""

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
        self.resize(1280, 880)
        self.setMinimumSize(QSize(900, 580))
        self.setAcceptDrops(True)
        self.colors = theme.palette()
        self._sync_worker = None
        self._tracking_worker = None
        self.settings = QSettings()

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._header())

        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(18, 14, 18, 16)
        body_lay.setSpacing(12)

        self.view = LabelsView()
        self.view.on_changed = self.refresh
        self.view.on_selection = self._update_merge
        self.view.on_merge = self._merge_ids

        self.toolbar = self._toolbar()
        body_lay.addWidget(self.toolbar)
        self.strip = CategoryStrip()
        body_lay.addWidget(self.strip)

        self.sales_page = SalesPage()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.sales_page)
        body_lay.addWidget(self.stack, 1)

        outer.addWidget(body, 1)
        self.status = self.statusBar()
        self._show_page(0)  # onglet actif mis en avant dès le démarrage
        self.refresh()
        self._load_settings()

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
        self.tab_bordereaux.setCheckable(True)
        self.tab_bordereaux.setChecked(True)
        self.tab_ventes = QPushButton("Ventes & bénéfices")
        self.tab_ventes.setCheckable(True)
        self.tab_bordereaux.clicked.connect(lambda: self._show_page(0))
        self.tab_ventes.clicked.connect(lambda: self._show_page(1))
        lay.addWidget(self.tab_bordereaux)
        lay.addWidget(self.tab_ventes)
        self.sync_days = QComboBox()
        self.sync_days.setToolTip("Combien d'historique relire dans ta boîte mail (page Ventes)")
        for text, days in (("Historique : 90 j", 90), ("Historique : 30 j", 30),
                           ("Historique : 1 an", 365), ("Historique : tout", 3650)):
            self.sync_days.addItem(text, days)
        self.sync_days.setVisible(False)
        lay.addWidget(self.sync_days)
        lay.addStretch(1)

        self.import_btn = QPushButton("Ajouter des .eml")
        self.import_btn.setToolTip("Importer des mails Vinted enregistrés (.eml) — ou glisse-les sur la fenêtre")
        self.import_btn.clicked.connect(self._import_eml)
        lay.addWidget(self.import_btn)
        self.track_btn = QPushButton("Vérifier les suivis")
        self.track_btn.setToolTip("Interroge Colissimo, Chronopost et Vinted Go pour chaque n° de suivi")
        self.track_btn.clicked.connect(self.check_tracking)
        lay.addWidget(self.track_btn)
        self.sync_btn = QPushButton("Synchroniser les boîtes mail")
        self.sync_btn.setObjectName("primary")
        self.sync_btn.clicked.connect(self.sync)
        lay.addWidget(self.sync_btn)
        self.settings_btn = QPushButton("Réglages")
        self.settings_btn.setToolTip("Connexion à ta boîte mail, dossier, redémarrage")
        self.settings_btn.clicked.connect(self.open_settings)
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
        for label, key in (("Urgence (échéance)", "urgence"), ("Plus récent", "recent"),
                           ("Plus ancien", "ancien"), ("Article A → Z", "article"),
                           ("Transporteur", "transporteur"), ("Montant", "montant")):
            self.sort.addItem(label, key)
        lay.addWidget(self.sort, 1)

        self.account_box = QComboBox()
        self.account_box.setToolTip("Filtrer par boîte mail")
        self.account_box.setMinimumWidth(160)
        lay.addWidget(self.account_box, 1)
        lay.addStretch(1)

        self.sel_label = QLabel("Aucun bordereau sélectionné")
        self.sel_label.setObjectName("muted")
        lay.addWidget(self.sel_label)

        self.merge_btn = QPushButton("Fusionner")
        self.merge_btn.setEnabled(False)
        self.merge_btn.setToolTip("Fusionner les bordereaux cochés en un seul PDF")
        self.merge_btn.clicked.connect(self._merge_selected)
        lay.addWidget(self.merge_btn)

        self.compact_btn = QPushButton("Vue compacte")
        self.compact_btn.setCheckable(True)
        lay.addWidget(self.compact_btn)

        self.search.textChanged.connect(self._on_search)
        self.sort.currentIndexChanged.connect(
            lambda _i: self.view.set_sort(self.sort.currentData()))
        self.compact_btn.toggled.connect(self.view.set_compact)
        self.account_box.currentIndexChanged.connect(
            lambda _i: self.view.set_account(self.account_box.currentData() or ""))
        return bar

    def _show_page(self, index):
        self.stack.setCurrentIndex(index)
        self.tab_bordereaux.setChecked(index == 0)
        self.tab_ventes.setChecked(index == 1)
        for w in (self.toolbar, self.strip):
            w.setVisible(index == 0)
        self.sync_days.setVisible(index == 1)
        if index == 1:
            self.sales_page.reload()
        self.tab_bordereaux.setObjectName("primary" if index == 0 else "")
        self.tab_ventes.setObjectName("primary" if index == 1 else "")
        for b in (self.tab_bordereaux, self.tab_ventes):
            b.style().unpolish(b)
            b.style().polish(b)

    def _on_search(self, text):
        """Recherche différée : on ne reconstruit pas la liste à chaque frappe."""
        self._pending_query = text
        if getattr(self, "_search_timer", None) is None:
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.setInterval(140)
            self._search_timer.timeout.connect(
                lambda: self.view.set_query(getattr(self, "_pending_query", "")))
        self._search_timer.start()

    # ---------- données ----------
    def refresh(self):
        try:
            db = db_load()
            rows = services.label_rows(db)
            comptes_liste = [accounts.public_account(a) for a in accounts.list_accounts(db)]
        except Exception as exc:
            self.status.showMessage("Lecture impossible : %s" % exc)
            return
        counts = {}
        for row in rows:
            counts[row["category"]] = counts.get(row["category"], 0) + 1
        self.strip.update_counts(counts)
        # état vide contextuel : une boîte utilisable existe-t-elle déjà ?
        self.view.imap_configured = any(a.get("active", True) and a.get("has_password")
                                        for a in comptes_liste)
        self.view.set_rows(rows)
        self._fill_accounts(db)
        comptes = len(db.get("accounts") or {})
        self.status.showMessage("%d bordereaux · %d boîte(s) mail" % (len(rows), comptes))

    def _fill_accounts(self, db):
        """Filtre « boîte » : visible seulement à partir de deux boîtes."""
        items = accounts.list_accounts(db)
        current = self.account_box.currentData() or ""
        self.account_box.blockSignals(True)
        self.account_box.clear()
        self.account_box.addItem("Toutes les boîtes", "")
        for acc in items:
            self.account_box.addItem(acc.get("label") or acc.get("user") or acc["id"], acc["id"])
        self.account_box.setVisible(len(items) > 1)
        index = self.account_box.findData(current)
        self.account_box.setCurrentIndex(max(0, index))
        self.account_box.blockSignals(False)
        self.view.set_account(self.account_box.currentData() or "")

    # ---------- actions ----------
    def open_settings(self):
        dialog = SettingsDialog(self)
        dialog.exec()
        self.refresh()

    def sync(self):
        if self._sync_worker and self._sync_worker.isRunning():
            return
        self.sync_btn.setEnabled(False)
        self.sync_btn.setText("Synchronisation…")
        self.status.showMessage("Lecture des boîtes mail…")
        # l'historique choisi sur la page Ventes ne vaut que pour cette page (comme l'ancienne UI)
        days = self.sync_days.currentData() if self.stack.currentIndex() == 1 else None
        self._sync_worker = _SyncWorker(days)
        self._sync_worker.done.connect(self._on_synced)
        self._sync_worker.start()

    def _reload_sales_if_visible(self):
        if self.stack.currentIndex() == 1:
            self.sales_page.reload()

    def _on_synced(self, result):
        self.sync_btn.setEnabled(True)
        self.sync_btn.setText("Synchroniser les boîtes mail")
        self.status.showMessage(result.get("message") or "Synchronisation terminée.")
        self.refresh()
        self._reload_sales_if_visible()

    def _update_merge(self, count):
        self.merge_btn.setText(f"Fusionner ({count})" if count else "Fusionner")
        self.merge_btn.setEnabled(bool(count))
        if count:
            plur = "x" if count > 1 else ""
            self.sel_label.setText(f"{count} bordereau{plur} sélectionné{'s' if count > 1 else ''}")
        else:
            self.sel_label.setText("Aucun bordereau sélectionné")

    def _merge_selected(self):
        self._merge_ids(self.view.selected_ids())

    def _merge_ids(self, ids):
        ids = [i for i in (ids or []) if i]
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

    # ---------- vérification globale des suivis ----------
    def check_tracking(self):
        if self._tracking_worker and self._tracking_worker.isRunning():
            return
        self.track_btn.setEnabled(False)
        self.track_btn.setText("Vérification…")
        self.status.showMessage("Vérification des suivis (Colissimo, Chronopost, Vinted Go)…")
        self._tracking_worker = _TrackingWorker()
        self._tracking_worker.done.connect(self._on_tracked)
        self._tracking_worker.start()

    def _on_tracked(self, summary):
        self.track_btn.setEnabled(True)
        self.track_btn.setText("Vérifier les suivis")
        parts = [f"{int(summary.get('checked') or 0)} suivi(s) vérifié(s)"]
        if summary.get("shipped"):
            parts.append(f"{summary['shipped']} colis détecté(s) comme envoyé(s)")
        errors = summary.get("errors") or []
        if errors:
            parts.append(f"{len(errors)} indisponible(s)")
        self.status.showMessage(", ".join(parts) + ".")
        self.refresh()
        self._reload_sales_if_visible()

    # ---------- import .eml ----------
    def _import_eml(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Ajouter des mails Vinted (.eml)", "",
                                                "Mails Vinted (*.eml)")
        if paths:
            self._import_paths(paths)

    def _import_paths(self, paths):
        ok, message = actions_import(paths)
        self.status.showMessage(message if ok else "Import impossible.")
        self.refresh()
        self._reload_sales_if_visible()

    # ---------- préférences (tri, vue compacte, géométrie) ----------
    def _load_settings(self):
        sort_key = self.settings.value("ui/sort", "urgence")
        index = self.sort.findData(sort_key)
        if index >= 0:
            self.sort.setCurrentIndex(index)
        self.compact_btn.setChecked(self.settings.value("ui/compact", False, type=bool))
        geometry = self.settings.value("ui/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = self.settings.value("ui/window_state")
        if state is not None:
            self.restoreState(state)

    def _save_settings(self):
        self.settings.setValue("ui/sort", self.sort.currentData() or "urgence")
        self.settings.setValue("ui/compact", self.compact_btn.isChecked())
        self.settings.setValue("ui/geometry", self.saveGeometry())
        self.settings.setValue("ui/window_state", self.saveState())

    def closeEvent(self, event):
        self._save_settings()
        super().closeEvent(event)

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
        self._import_paths(paths)


def app_icon():
    """Icône de l'application depuis static/ (ico de préférence, sinon png), ou None."""
    for name in ("icon.ico", "icon.png"):
        path = STATIC / name
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return None


def run(argv=None):
    """Lance la fenêtre native. Renvoie le code de sortie."""
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setOrganizationName("BordereauxVentes")
    icon = app_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    theme.apply(app)
    win = MainWindow()
    if icon is not None:
        win.setWindowIcon(icon)
    win.show()

    smoke = os.environ.get("VINTED_SMOKE_SECONDS")
    if smoke:
        QTimer.singleShot(int(float(smoke) * 1000), app.quit)

    code = app.exec()
    if app.property("vinted_restart"):
        # « Redémarrer l'application » : la boucle est terminée, on relance un processus propre
        from vinted.ui.actions import launch_new_instance
        ok, message = launch_new_instance()
        if not ok:
            print(message, file=sys.stderr)
            return 1
    return code
