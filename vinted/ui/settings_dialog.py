"""Réglages natifs : boîtes mail (plusieurs), test de connexion, suivi auto, maintenance.

Remplace la modale web « Réglages ». Lit et écrit directement la base et les fichiers de
secrets ; aucun mot de passe ne transite par un serveur. Parité : état complet des boîtes,
dossiers proposés après le test, boîte active, « Tout oublier », aide mot de passe,
suivi automatique, redémarrage de l'application.
"""
from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from vinted import accounts, autosync, autotracking
from vinted.mailbox import imap_connect, imap_folders, imap_hint
from vinted.storage import DATA, db_load, db_save
from vinted.ui import theme

PRESETS = [
    ("Infomaniak", "mail.infomaniak.com"),
    ("Gmail", "imap.gmail.com"),
    ("Outlook / Hotmail", "outlook.office365.com"),
    ("Yahoo Mail", "imap.mail.yahoo.com"),
    ("iCloud", "imap.mail.me.com"),
    ("Free", "imap.free.fr"),
    ("Orange", "imap.orange.fr"),
    ("Autre serveur", ""),
]

PASSWORD_HELP = (
    "<b>Où trouver ce mot de passe ?</b><br>"
    "Infomaniak : Manager → Mail → ton adresse → mot de passe d'application.<br>"
    "Gmail : compte Google → Sécurité → validation en deux étapes → mots de passe des applications.<br>"
    "Outlook : Microsoft bloque souvent les mots de passe simples ; utilise un mot de passe "
    "d'application si ton compte le permet, sinon la connexion échouera."
)


def _state_text(a):
    """État lisible d'une boîte (même logique que l'ancienne modale web)."""
    if a.get("last_error"):
        return f"erreur : {a['last_error']}"
    if a.get("last_sync"):
        return f"synchronisée le {str(a['last_sync']).replace('T', ' ')}"
    if not a.get("has_password"):
        return "mot de passe manquant"
    return "jamais synchronisée"


class _TestWorker(QThread):
    done = Signal(bool, str, list)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg

    def run(self):
        try:
            with imap_connect(self.cfg, timeout=25) as M:
                M.login(self.cfg["user"], self.cfg["password"])
                dossiers = imap_folders(M)
            self.done.emit(True, f"Connexion réussie — {len(dossiers)} dossier(s) trouvé(s).", dossiers)
        except Exception as e:
            self.done.emit(False, imap_hint(e), [])


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Réglages")
        self.setMinimumSize(820, 560)
        self.resize(940, 800)
        self.colors = theme.palette()
        self.editing = None
        self.accounts = []
        self._worker = None
        self._loading_track = True

        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(16)

        # ----- colonne gauche : liste des boîtes -----
        left = QVBoxLayout()
        left.setSpacing(8)
        titre = QLabel("Boîtes mail")
        titre.setStyleSheet("font-weight: 600; font-size: 15px;")
        left.addWidget(titre)
        intro = QLabel("Connexion IMAP en lecture seule : tes mails ne sont pas marqués comme lus. "
                       "Plusieurs boîtes coexistent dans la même liste, chacune avec sa boîte d'origine.")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        left.addWidget(intro)
        self.liste = QListWidget()
        self.liste.currentRowChanged.connect(self._on_select)
        left.addWidget(self.liste, 1)
        add_btn = QPushButton("+ Ajouter une boîte")
        add_btn.clicked.connect(self.new_account)
        left.addWidget(add_btn)
        self.forget_btn = QPushButton("Tout oublier")
        self.forget_btn.setToolTip("Supprimer toutes les boîtes mail enregistrées (adresses et mots de passe)")
        self.forget_btn.clicked.connect(self.forget_all)
        left.addWidget(self.forget_btn)
        lay.addLayout(left, 1)

        # ----- colonne droite : formulaire (défilant si la fenêtre est petite) -----
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right = QWidget()
        right_scroll.setWidget(right)
        form_lay = QVBoxLayout(right)
        form_lay.setContentsMargins(0, 0, 10, 0)
        form_lay.setSpacing(10)
        self.form_title = QLabel("Nouvelle boîte")
        self.form_title.setStyleSheet("font-weight: 600; font-size: 15px;")
        form_lay.addWidget(self.form_title)

        form = QFormLayout()
        form.setSpacing(8)
        self.label = QLineEdit()
        self.label.setPlaceholderText("Vinted A")
        self.preset = QComboBox()
        for name, host in PRESETS:
            self.preset.addItem(name, host)
        self.preset.currentIndexChanged.connect(self._apply_preset)
        self.host = QLineEdit()
        self.host.setPlaceholderText("mail.infomaniak.com")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(993)
        self.user = QLineEdit()
        self.user.setPlaceholderText("prenom@exemple.fr")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.folder = QComboBox()
        self.folder.setEditable(True)
        self.folder.addItem("INBOX")
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setValue(90)
        self.days.setSuffix(" jours")
        self.active = QCheckBox("Boîte active (lue à la synchronisation)")
        self.active.setChecked(True)

        form.addRow("Nom de la boîte", self.label)
        form.addRow("Fournisseur", self.preset)
        form.addRow("Serveur IMAP", self.host)
        form.addRow("Port", self.port)
        form.addRow("Adresse e-mail", self.user)
        form.addRow("Mot de passe", self.password)
        form.addRow("Dossier", self.folder)
        form.addRow("Historique", self.days)
        form.addRow("", self.active)
        form_lay.addLayout(form)

        self.help = QLabel(PASSWORD_HELP)
        self.help.setObjectName("muted")
        self.help.setWordWrap(True)
        self.help.setTextFormat(Qt.TextFormat.RichText)
        form_lay.addWidget(self.help)

        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setObjectName("muted")
        form_lay.addWidget(self.message)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.test_btn = QPushButton("Tester la connexion")
        self.test_btn.clicked.connect(self.test)
        self.save_btn = QPushButton("Enregistrer")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        self.delete_btn = QPushButton("Supprimer")
        self.delete_btn.clicked.connect(self.delete)
        buttons.addWidget(self.test_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.delete_btn)
        buttons.addWidget(self.save_btn)
        form_lay.addLayout(buttons)

        # ----- suivi automatique des colis -----
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: %s;" % self.colors["line"])
        form_lay.addWidget(sep)
        track_title = QLabel("Suivi automatique des colis")
        track_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        form_lay.addWidget(track_title)
        track_row = QHBoxLayout()
        track_row.setSpacing(8)
        self.track_auto = QCheckBox("Vérifier les suivis automatiquement")
        track_row.addWidget(self.track_auto)
        track_row.addSpacing(12)
        track_row.addWidget(QLabel("toutes les"))
        self.track_interval = QSpinBox()
        self.track_interval.setRange(10, 1440)
        self.track_interval.setValue(60)
        self.track_interval.setSuffix(" min")
        self.track_interval.setSingleStep(5)
        track_row.addWidget(self.track_interval)
        track_row.addStretch(1)
        form_lay.addLayout(track_row)
        track_hint = QLabel("Au démarrage puis à cet intervalle, l'appli interroge les transporteurs "
                            "sans navigateur ouvert (Colissimo, Chronopost, Vinted Go ; Mondial Relay "
                            "n'expose pas de suivi public).")
        track_hint.setObjectName("muted")
        track_hint.setWordWrap(True)
        form_lay.addWidget(track_hint)

        # ----- synchronisation automatique des boîtes mail -----
        sync_title = QLabel("Synchronisation automatique des boîtes mail")
        sync_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        form_lay.addWidget(sync_title)
        sync_row = QHBoxLayout()
        sync_row.setSpacing(8)
        self.sync_auto = QCheckBox("Synchroniser les boîtes mail automatiquement")
        sync_row.addWidget(self.sync_auto)
        sync_row.addSpacing(12)
        sync_row.addWidget(QLabel("toutes les"))
        self.sync_interval = QSpinBox()
        self.sync_interval.setRange(autosync.MIN_INTERVAL, autosync.MAX_INTERVAL)
        self.sync_interval.setValue(autosync.DEFAULT_INTERVAL)
        self.sync_interval.setSuffix(" min")
        self.sync_interval.setSingleStep(15)
        sync_row.addWidget(self.sync_interval)
        sync_row.addStretch(1)
        form_lay.addLayout(sync_row)
        sync_hint = QLabel("Au démarrage puis à cet intervalle, lit toutes les boîtes actives (IMAP, "
                           "lecture seule) en arrière-plan et annonce les nouveaux bordereaux et ventes.")
        sync_hint.setObjectName("muted")
        sync_hint.setWordWrap(True)
        form_lay.addWidget(sync_hint)

        # ----- maintenance -----
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("color: %s;" % self.colors["line"])
        form_lay.addWidget(sep2)
        maint = QHBoxLayout()
        maint.setSpacing(8)
        open_data = QPushButton("Ouvrir le dossier de données")
        open_data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA))))
        self.restart_btn = QPushButton("Redémarrer l'application")
        self.restart_btn.setToolTip("Relance l'application (utile après une mise à jour ou si elle ne répond plus)")
        self.restart_btn.clicked.connect(self.restart)
        close_btn = QPushButton("Fermer")
        close_btn.clicked.connect(self.accept)
        maint.addWidget(open_data)
        maint.addWidget(self.restart_btn)
        maint.addStretch(1)
        maint.addWidget(close_btn)
        form_lay.addLayout(maint)

        lay.addWidget(right_scroll, 2)

        self.reload()
        self._load_tracking()
        self.track_auto.toggled.connect(self._on_track_changed)
        self.track_interval.valueChanged.connect(self._on_track_changed)
        self.sync_auto.toggled.connect(self._on_sync_changed)
        self.sync_interval.valueChanged.connect(self._on_sync_changed)

    # ---------- liste ----------
    def reload(self):
        db = db_load()
        accounts.ensure_default_account(db)
        db_save(db)
        self.accounts = [accounts.public_account(a) for a in accounts.list_accounts(db)]
        self.liste.blockSignals(True)
        self.liste.clear()
        for acc in self.accounts:
            etat = _state_text(acc)
            off = "" if acc.get("active", True) else " (désactivée)"
            label = f"{acc.get('label') or acc.get('user')}{off}\n{acc.get('user', '')} · {etat}"
            self.liste.addItem(QListWidgetItem(label))
        self.liste.blockSignals(False)
        self.forget_btn.setEnabled(bool(self.accounts))
        if self.accounts and self.liste.currentRow() < 0:
            self.liste.setCurrentRow(0)
        elif not self.accounts:
            self.new_account()

    def _on_select(self, row):
        if row < 0 or row >= len(self.accounts):
            return
        acc = self.accounts[row]
        self.editing = acc["id"]
        self.form_title.setText(f"Modifier « {acc.get('label') or acc.get('user')} »")
        self.label.setText(acc.get("label") or "")
        self.host.setText(acc.get("host") or "")
        self.port.setValue(int(acc.get("port") or 993))
        self.user.setText(acc.get("user") or "")
        self.password.clear()
        self.password.setPlaceholderText("•••••••• (enregistré)" if acc.get("has_password") else "mot de passe")
        self._set_folders([acc.get("folder") or "INBOX"])
        self.days.setValue(int(acc.get("days") or 90))
        self.active.setChecked(bool(acc.get("active", True)))
        self.delete_btn.setEnabled(True)
        self.message.setText("")

    def new_account(self):
        self.editing = None
        self.liste.setCurrentRow(-1)
        self.form_title.setText("Nouvelle boîte")
        for w in (self.label, self.host, self.user, self.password):
            w.clear()
        self._set_folders(["INBOX"])
        self.port.setValue(993)
        self.days.setValue(90)
        self.active.setChecked(True)
        self.preset.setCurrentIndex(0)
        self.delete_btn.setEnabled(False)
        self.message.setText("")
        self.label.setFocus()

    def _set_folders(self, dossiers):
        """Remplit la liste des dossiers sans perdre la valeur courante."""
        current = dossiers[0] if dossiers else "INBOX"
        self.folder.blockSignals(True)
        self.folder.clear()
        for d in dossiers:
            if d and self.folder.findText(d) < 0:
                self.folder.addItem(d)
        self.folder.setCurrentText(current)
        self.folder.blockSignals(False)

    def _apply_preset(self, _index):
        host = self.preset.currentData()
        if host:
            self.host.setText(host)

    # ---------- suivi automatique ----------
    def _load_tracking(self):
        autotracking.auto_tracking_config_load()
        self.track_auto.setChecked(bool(autotracking.AUTO_TRACKING["enabled"]))
        self.track_interval.setValue(int(autotracking.AUTO_TRACKING["interval_min"]))
        self.track_interval.setEnabled(self.track_auto.isChecked())
        autosync.auto_sync_config_load()
        self.sync_auto.setChecked(bool(autosync.AUTO_SYNC["enabled"]))
        self.sync_interval.setValue(int(autosync.AUTO_SYNC["interval_min"]))
        self.sync_interval.setEnabled(self.sync_auto.isChecked())
        self._loading_track = False

    def _on_track_changed(self, *_args):
        if self._loading_track:
            return
        self.track_interval.setEnabled(self.track_auto.isChecked())
        enabled = self.track_auto.isChecked()
        ok = autotracking.auto_tracking_config_set(enabled, self.track_interval.value())
        if not ok:
            self.message.setText("Réglage du suivi impossible : écriture de data/settings.json refusée.")
        elif enabled:
            self.message.setText(f"Suivi automatique enregistré : toutes les {self.track_interval.value()} min.")
        else:
            self.message.setText("Suivi automatique désactivé.")

    def _on_sync_changed(self, *_args):
        if self._loading_track:
            return
        self.sync_interval.setEnabled(self.sync_auto.isChecked())
        enabled = self.sync_auto.isChecked()
        ok = autosync.auto_sync_config_set(enabled, self.sync_interval.value())
        if not ok:
            self.message.setText("Réglage de la synchro automatique impossible : écriture de "
                                 "data/settings.json refusée.")
        elif enabled:
            self.message.setText(f"Synchronisation automatique enregistrée : toutes les "
                                 f"{self.sync_interval.value()} min.")
        else:
            self.message.setText("Synchronisation automatique désactivée.")

    # ---------- valeurs ----------
    def _values(self):
        return {
            "label": self.label.text().strip(),
            "host": self.host.text().strip(),
            "port": self.port.value(),
            "user": self.user.text().strip(),
            "password": self.password.text(),
            "folder": self.folder.currentText().strip() or "INBOX",
            "days": self.days.value(),
            "active": self.active.isChecked(),
        }

    def _cfg(self, values):
        base = accounts.account_cfg(db_load(), self.editing) if self.editing else {}
        cfg = {
            "host": values["host"] or base.get("host", ""),
            "port": values["port"],
            "user": values["user"] or base.get("user", ""),
            "password": values["password"] or base.get("password", ""),
            "folder": values["folder"],
            "days": values["days"],
        }
        return cfg

    # ---------- actions ----------
    def test(self):
        values = self._values()
        cfg = self._cfg(values)
        if not (cfg["user"] and cfg["password"]):
            self.message.setText("Renseigne l'adresse et le mot de passe pour tester.")
            return
        self.test_btn.setEnabled(False)
        self.message.setText("Connexion au serveur…")
        self._worker = _TestWorker(cfg)
        self._worker.done.connect(self._on_tested)
        self._worker.start()

    def _on_tested(self, ok, message, dossiers):
        self.test_btn.setEnabled(True)
        if ok and dossiers:
            current = self.folder.currentText().strip() or "INBOX"
            self.folder.blockSignals(True)
            self.folder.clear()
            self.folder.addItems(dossiers)
            self.folder.setCurrentText(current if current in dossiers else dossiers[0])
            self.folder.blockSignals(False)
            self.message.setText(f"Connexion réussie — {len(dossiers)} dossier(s) trouvé(s). "
                                 "Vérifie le dossier puis enregistre.")
        else:
            self.message.setText(message or "Connexion impossible.")

    def save(self):
        values = self._values()
        db = db_load()
        try:
            acc = accounts.upsert_account(db, values, account=self.editing)
        except ValueError as e:
            self.message.setText(str(e))
            return
        db_save(db)
        target = acc["id"]
        self.editing = target
        self.reload()
        self._select_by_id(target)  # reload a pu sélectionner la première boîte : on revient sur celle-ci
        self.message.setText("Boîte enregistrée. Elle sera synchronisée avec les autres.")

    def _select_by_id(self, account_id):
        for i, acc in enumerate(self.accounts):
            if acc["id"] == account_id:
                self.liste.blockSignals(True)
                self.liste.setCurrentRow(i)
                self.liste.blockSignals(False)
                self._on_select(i)
                return

    def delete(self):
        if not self.editing:
            return
        db = db_load()
        acc = accounts.get_account(db, self.editing)
        if not acc:
            return
        label = acc.get("label") or acc.get("user") or self.editing
        reply = QMessageBox.question(
            self, "Retirer la boîte",
            f"Retirer la boîte « {label} » ?\nSes bordereaux déjà importés sont conservés.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        accounts.remove_account(db, self.editing)
        db_save(db)
        self.editing = None
        self.liste.setCurrentRow(-1)
        self.reload()
        self.message.setText("Boîte retirée.")

    def forget_all(self):
        if not self.accounts:
            self.message.setText("Aucune boîte enregistrée.")
            return
        reply = QMessageBox.question(
            self, "Tout oublier",
            "Supprimer toutes les boîtes mail enregistrées (adresses et mots de passe) ?\n"
            "Les bordereaux et ventes déjà importés sont conservés.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        db = db_load()
        for acc in list(self.accounts):
            accounts.remove_account(db, acc["id"])
        db_save(db)
        self.editing = None
        self.liste.setCurrentRow(-1)
        self.reload()
        self.message.setText("Toutes les boîtes ont été retirées.")

    def restart(self):
        reply = QMessageBox.question(
            self, "Redémarrer l'application",
            "Redémarrer l'application maintenant ?\nLa fenêtre va se fermer puis se rouvrir.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        app = QApplication.instance()
        if app is not None:
            app.setProperty("vinted_restart", True)
        self.accept()
        if app is not None:
            QTimer.singleShot(250, app.quit)
