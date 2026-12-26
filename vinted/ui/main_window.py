"""Fenêtre principale de l'interface native (PySide6).

Deux pages (bordereaux, ventes), réglages des boîtes mail, synchronisation en tâche de fond.
Aucun serveur HTTP : la fenêtre lit et écrit directement dans `data/vinted.db`.
Comportement Windows : instance unique, icône de zone de notification (la croix réduit
l'application dans le tray), suivi automatique des colis annoncé dans l'interface, journal
des erreurs dans `data/app.log`.
"""
import hashlib
import os
import sys
import threading
import time
from datetime import datetime

from PySide6.QtCore import (QCoreApplication, QLockFile, QSettings, QSize, Qt, QThread, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QMenu, QPushButton, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from vinted import (APP_VERSION, accounts, autosync, autotracking, sales, services, tracking,
                    updates)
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


class _UpdateWorker(QThread):
    """Recherche de mise à jour (réseau) hors du fil de l'interface. N'échoue jamais."""

    found = Signal(dict)

    def run(self):
        try:
            rel = updates.check_for_update()
            if rel:
                self.found.emit(rel)
        except Exception:
            pass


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
        self._sync_mode = "manual"    # « manual » (bouton / F5) ou « auto » (synchro planifiée)
        self._tracking_worker = None
        self._update_worker = None
        self._update_version = ""
        self._update_url = ""
        self.settings = QSettings()
        self._tray = None             # QSystemTrayIcon fourni par run() (None en test)
        self._tray_notified = False
        self._force_quit = False
        self._seen_auto_key = self._auto_key()
        autosync.auto_sync_config_load()
        autosync.auto_sync_state_load()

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

        self.update_banner = self._update_banner()  # masquée tant qu'aucune mise à jour n'est trouvée
        body_lay.addWidget(self.update_banner)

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

        # arrière-plan : suivi auto (résultat + synchro auto des mails dues) vérifié toutes les 30 s
        self.tracking_timer = QTimer(self)
        self.tracking_timer.setInterval(30_000)
        self.tracking_timer.timeout.connect(self._background_tick)
        self.tracking_timer.start()
        self._add_shortcuts()
        QTimer.singleShot(1500, self._maybe_auto_sync)  # synchro auto au démarrage si activée
        QTimer.singleShot(2500, self._check_updates)    # recherche de mise à jour discrète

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

    def _update_banner(self):
        box = QFrame()
        box.setObjectName("banner")
        c = self.colors
        box.setStyleSheet("QFrame#banner { background: %s; border: 1px solid %s; border-radius: 10px; }"
                          % (c["ok_bg"], c["ok"]))
        lay = QHBoxLayout(box)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(10)
        self.update_label = QLabel("")
        self.update_label.setWordWrap(True)
        self.update_label.setStyleSheet("background: transparent; color: %s; font-weight: 600;" % c["ok"])
        lay.addWidget(self.update_label, 1)
        self.update_link_btn = QPushButton("Voir la version")
        self.update_link_btn.clicked.connect(self._open_update_page)
        lay.addWidget(self.update_link_btn)
        self.update_dismiss_btn = QPushButton("Plus tard")
        self.update_dismiss_btn.clicked.connect(self._dismiss_update)
        lay.addWidget(self.update_dismiss_btn)
        box.setVisible(False)
        return box

    # ---------- recherche de mise à jour ----------
    def _check_updates(self):
        if os.environ.get("VINTED_NO_UPDATE_CHECK") == "1":
            return
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return  # tests d'interface : pas de réseau
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self._update_worker = _UpdateWorker(self)
        self._update_worker.found.connect(self._on_update_found)
        self._update_worker.start()

    def _on_update_found(self, rel):
        version = str(rel.get("version") or "").strip()
        if not version:
            return
        if version == str(self.settings.value("updates/dismissed", "") or ""):
            return  # déjà ignorée par l'utilisateur pour cette version
        self._update_version = version
        self._update_url = rel.get("url") or updates.RELEASE_PAGE
        self.update_label.setText(
            f"Mise à jour disponible : version {version} (vous utilisez la {APP_VERSION}).")
        self.update_banner.setVisible(True)

    def _open_update_page(self):
        if self._update_url:
            QDesktopServices.openUrl(QUrl(self._update_url))

    def _dismiss_update(self):
        if self._update_version:
            self.settings.setValue("updates/dismissed", self._update_version)
        self.update_banner.setVisible(False)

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
        autosync.auto_sync_config_load()
        self._maybe_auto_sync()  # la synchro auto vient peut-être d'être activée

    # ---------- synchronisation des boîtes mail (manuelle et automatique) ----------
    def _sync_busy(self):
        return bool(self._sync_worker is not None and self._sync_worker.isRunning())

    def sync(self):
        if self._sync_busy():
            return
        # l'historique choisi sur la page Ventes ne vaut que pour cette page (comme l'ancienne UI)
        days = self.sync_days.currentData() if self.stack.currentIndex() == 1 else None
        self._start_sync(days, "manual")

    def _start_sync(self, days, mode):
        self._sync_mode = mode
        if mode == "manual":
            self.sync_btn.setEnabled(False)
            self.sync_btn.setText("Synchronisation…")
            self.status.showMessage("Lecture des boîtes mail…")
        else:
            self.status.showMessage("Synchronisation automatique des boîtes mail…")
        self._sync_worker = _SyncWorker(days)
        self._sync_worker.done.connect(self._on_synced)
        self._sync_worker.start()

    def _maybe_auto_sync(self):
        """Lance une synchronisation en arrière-plan si le délai configuré est écoulé."""
        if self._sync_busy() or not autosync.auto_sync_due():
            return False
        self._start_sync(None, "auto")
        return True

    def _background_tick(self):
        self._poll_auto_tracking()
        self._maybe_auto_sync()

    def _reload_sales_if_visible(self):
        if self.stack.currentIndex() == 1:
            self.sales_page.reload()

    def _on_synced(self, result):
        mode = self._sync_mode
        self.sync_btn.setEnabled(True)
        self.sync_btn.setText("Synchroniser les boîtes mail")
        message = result.get("message") or "Synchronisation terminée."

        # état du dernier passage (auto ou manuel), utilisé par la synchro automatique
        now = datetime.now().isoformat(timespec="minutes")
        autosync.AUTO_SYNC["last_check"] = now
        autosync.AUTO_SYNC["last_result"] = {k: result.get(k) for k in
                                             ("ok", "labels", "sales", "completed", "message")}
        errors = [r.get("error") for r in (result.get("accounts") or {}).values()
                  if isinstance(r, dict) and r.get("error")]
        autosync.AUTO_SYNC["last_error"] = " ; ".join(errors) if errors and not result.get("ok") else None
        autosync.auto_sync_state_save()

        self.refresh()  # remet la barre d'état à jour : le résumé s'affiche après
        self._reload_sales_if_visible()
        new = int(result.get("labels") or 0) + int(result.get("sales") or 0) + int(result.get("completed") or 0)
        if mode == "auto":
            if new > 0:
                self.status.showMessage(f"Synchronisation automatique — {message}", 15000)
                if self._tray is not None:
                    try:
                        self._tray.showMessage("Nouveautés Vinted", message,
                                               QSystemTrayIcon.MessageIcon.Information, 8000)
                    except Exception:
                        pass
            # rien de nouveau : silencieux (pas de notification inutile)
        else:
            self.status.showMessage(message, 15000)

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
        self.refresh()
        self._reload_sales_if_visible()
        self.status.showMessage(message if ok else "Import impossible.", 15000)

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

    # ---------- raccourcis clavier ----------
    def _add_shortcuts(self):
        self._shortcuts = []
        for seq, slot in (("F5", self.sync), ("Ctrl+F", self._focus_search),
                          ("Escape", self._clear_search), ("Ctrl+Q", self.request_quit)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(slot)
            self._shortcuts.append(sc)

    def _focus_search(self):
        if self.stack.currentIndex() != 0:
            self._show_page(0)
        self.search.setFocus()
        self.search.selectAll()

    def _clear_search(self):
        # Échap n'efface la recherche que sur la page Bordereaux (pas pendant l'édition d'une vente)
        if self.stack.currentIndex() == 0 and self.search.text():
            self.search.clear()

    # ---------- zone de notification / fermeture ----------
    def show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def request_quit(self):
        """Quitter pour de bon (menu de l'icône de notification ou redémarrage)."""
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            QTimer.singleShot(0, app.quit)

    def closeEvent(self, event):
        self._save_settings()
        if not self._force_quit and self._tray is not None:
            # la croix ne quitte pas : l'application continue dans la zone de notification
            event.ignore()
            self.hide()
            if not self._tray_notified:
                self._tray_notified = True
                try:
                    self._tray.showMessage(
                        APP_TITLE,
                        "L'application continue dans la zone de notification.\n"
                        "Clic droit sur l'icône pour rouvrir ou quitter.",
                        QSystemTrayIcon.MessageIcon.Information, 5000)
                except Exception:
                    pass
            return
        super().closeEvent(event)

    # ---------- suivi automatique en arrière-plan ----------
    @staticmethod
    def _auto_key():
        state = autotracking.AUTO_TRACKING
        changes = autotracking.tracking_changes(state.get("last_result"))
        shipped = tuple(changes.get("shipped") or [])
        states = tuple((c.get("id"), c.get("to")) for c in (changes.get("states") or []))
        return (state.get("last_check"), shipped, states)

    def _poll_auto_tracking(self):
        """Annonce ce que le suivi automatique vient de détecter (colis partis, états changés)."""
        key = self._auto_key()
        if key == self._seen_auto_key:
            return
        self._seen_auto_key = key
        changes = autotracking.tracking_changes(autotracking.AUTO_TRACKING.get("last_result"))
        shipped = changes.get("shipped") or []
        states = changes.get("states") or []
        if not shipped and not states:
            return
        try:
            labels = db_load()["labels"]
        except Exception:
            labels = {}

        def name(label_id):
            return (labels.get(label_id) or {}).get("article") or label_id

        parts = []
        if shipped:
            parts.append(f"colis parti{'s' if len(shipped) > 1 else ''} : "
                         + ", ".join(name(i) for i in shipped))
        if states:
            def state_name(change):
                to = change.get("to")
                label = tracking.TRACKING_STATE_LABELS.get(to, to) if to else ""
                return f"{name(change.get('id'))} ({label})"
            parts.append("suivi mis à jour : " + ", ".join(state_name(c) for c in states))
        message = "Vérification automatique des suivis — " + " ; ".join(parts) + "."
        self.refresh()  # remet la barre d'état à jour : on annonce donc après
        self._reload_sales_if_visible()
        self.status.showMessage(message, 15000)
        if self._tray is not None:
            try:
                self._tray.showMessage(APP_TITLE, message, QSystemTrayIcon.MessageIcon.Information, 8000)
            except Exception:
                pass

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


# ---------- instance unique, journal ----------
def instance_name():
    """Nom du canal d'instance unique : un par dossier de données (VINTED_DATA)."""
    from vinted.storage import DATA
    digest = hashlib.sha1(str(DATA.resolve()).lower().encode("utf-8")).hexdigest()[:12]
    return f"vinted-bordereaux-{digest}"


def notify_primary(name=None, timeout=800):
    """Demande à l'instance déjà ouverte de réafficher sa fenêtre. Vrai si elle a répondu."""
    sock = QLocalSocket()
    sock.connectToServer(name or instance_name())
    if not sock.waitForConnected(timeout):
        return False
    sock.write(b"show\n")
    sock.flush()
    # laisse partir les octets (et tourner la boucle si l'instance principale est dans ce processus)
    deadline = time.monotonic() + max(0.2, timeout / 1000.0)
    while sock.bytesToWrite() > 0 and time.monotonic() < deadline:
        sock.waitForBytesWritten(50)
        QCoreApplication.processEvents()
    sock.disconnectFromServer()
    return True


def acquire_instance():
    """Réserve l'instance unique.

    Renvoie (serveur, verrou, True) pour la première instance ; (None, None, False) si une
    autre instance tourne déjà (elle est alors réaffichée par notify_primary).
    Le verrou (`data/app.lock`) fait foi : sous Windows, Qt autorise plusieurs serveurs à
    écouter le même nom de canal, le fichier verrouillé est donc la vraie garantie.
    """
    from vinted.storage import DATA
    name = instance_name()
    try:
        DATA.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    lock = QLockFile(str(DATA / "app.lock"))
    if not lock.tryLock(150):
        notify_primary(name)
        return None, None, False
    server = QLocalServer()
    if not server.listen(name):
        QLocalServer.removeServer(name)  # canal orphelin d'un processus tué
        if not server.listen(name):
            lock.unlock()
            return None, None, False
    return server, lock, True


def serve_pending(server, on_show):
    """Lit les demandes entrantes du canal d'instance unique (appelé sur newConnection).

    Lecture non bloquante et pilotée par événements : la donnée peut arriver après
    l'acceptation de la connexion (notamment quand le client est dans le même processus).
    """
    while server.hasPendingConnections():
        sock = server.nextPendingConnection()
        if sock is None:
            continue
        sock._vinted_buf = b""

        def _read(s=sock):
            s._vinted_buf += bytes(s.readAll())
            if b"show" in s._vinted_buf:
                s._vinted_buf = b""
                on_show()
                s.disconnectFromServer()

        sock.readyRead.connect(_read)
        sock.disconnected.connect(sock.deleteLater)
        if sock.bytesAvailable():
            _read()


def log_line(text):
    """Ajoute une ligne horodatée au journal data/app.log (jamais bloquant)."""
    try:
        from vinted.storage import LOG_FILE
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {text}\n")
    except OSError:
        pass


def _log_exception(exc_type, exc, tb):
    """Journalise les erreurs non gérées dans data/app.log avant l'affichage habituel."""
    try:
        import traceback
        from vinted.storage import LOG_FILE
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] ERREUR NON GÉRÉE\n")
            traceback.print_exception(exc_type, exc, tb, file=f)
    except Exception:
        pass
    sys.__excepthook__(exc_type, exc, tb)


def run(argv=None):
    """Lance la fenêtre native. Renvoie le code de sortie."""
    if os.name == "nt":
        try:  # icône et regroupement corrects dans la barre des tâches Windows
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "BordereauxVentes.BordereauxVentes")
        except Exception:
            pass

    # instance unique : une deuxième ouverture réaffiche la fenêtre existante
    server, lock, primary = acquire_instance()
    if not primary:
        return 0

    sys.excepthook = _log_exception
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setOrganizationName("BordereauxVentes")
    icon = app_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    theme.apply(app)

    try:
        accounts.migrate_secrets()  # chiffre les anciens mots de passe en clair (DPAPI Windows)
    except Exception:
        pass
    autosync.auto_sync_config_load()
    autosync.auto_sync_state_load()

    # suivi automatique des colis : un passage au démarrage puis toutes les « interval_min »
    autotracking.auto_tracking_config_load()
    autotracking.auto_tracking_state_load()
    autotracking.auto_tracking_start()
    threading.Thread(target=autotracking.ensure_tracking_fresh, name="suivi-demarrage",
                     daemon=True).start()

    win = MainWindow()
    if icon is not None:
        win.setWindowIcon(icon)

    def _on_show_request():
        QTimer.singleShot(0, win.show_from_tray)

    server.newConnection.connect(lambda: serve_pending(server, _on_show_request))

    # icône de la zone de notification (absente en environnement de test « offscreen »)
    tray = None
    if os.environ.get("VINTED_NO_TRAY") != "1" and QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon if icon is not None else app.windowIcon(), win)
        tray.setToolTip(APP_TITLE)
        menu = QMenu(win)
        act_open = menu.addAction("Ouvrir")
        act_open.triggered.connect(win.show_from_tray)
        menu.setDefaultAction(act_open)
        act_check = menu.addAction("Vérifier les suivis")
        act_check.triggered.connect(win.check_tracking)
        menu.addSeparator()
        act_quit = menu.addAction("Quitter")
        act_quit.triggered.connect(win.request_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: win.show_from_tray()
                               if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                                             QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        tray.messageClicked.connect(win.show_from_tray)  # clic sur une notification → ouvrir la fenêtre
        win._tray = tray
        win._tray_menu = menu  # garde une référence (sinon ramassé par le ramasse-miettes)
        tray.show()

    win.show()
    log_line(f"Démarrage {APP_TITLE} (pid {os.getpid()})")

    smoke = os.environ.get("VINTED_SMOKE_SECONDS")
    if smoke:
        QTimer.singleShot(int(float(smoke) * 1000), app.quit)

    code = app.exec()
    if tray is not None:
        tray.hide()
    server.close()
    if lock is not None:
        lock.unlock()
    if app.property("vinted_restart"):
        # « Redémarrer l'application » : la boucle est terminée, on relance un processus propre
        from vinted.ui.actions import launch_new_instance
        ok, message = launch_new_instance()
        log_line(message)
        if not ok:
            print(message, file=sys.stderr)
            return 1
    return code
