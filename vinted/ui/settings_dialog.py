"""Réglages natifs : boîtes mail (plusieurs), test de connexion, dossier de données.

Remplace la modale web « Réglages ». Lit et écrit directement la base et les fichiers de
secrets ; aucun mot de passe ne transite par un serveur.
"""
from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from vinted import accounts
from vinted.mailbox import imap_connect, imap_folders, imap_hint
from vinted.storage import DATA, db_load, db_save
from vinted.ui import theme

PRESETS = [
    ("Infomaniak", "mail.infomaniak.com"),
    ("Gmail", "imap.gmail.com"),
    ("Outlook / Hotmail", "outlook.office365.com"),
    ("Yahoo Mail", "imap.mail.yahoo.com"),
    ("iCloud", "imap.mail.apple.com"),
    ("Free", "imap.free.fr"),
    ("Orange", "imap.orange.fr"),
    ("Autre serveur", ""),
]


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
            self.done.emit(True, f"Connexion réussie — {len(dossiers)} dossier(s).", dossiers)
        except Exception as e:
            self.done.emit(False, imap_hint(e), [])


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Réglages")
        self.setMinimumSize(760, 520)
        self.colors = theme.palette()
        self.editing = None
        self.accounts = []
        self._worker = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(16)

        # ----- colonne gauche : liste des boîtes -----
        left = QVBoxLayout()
        left.setSpacing(8)
        titre = QLabel("Boîtes mail")
        titre.setStyleSheet("font-weight: 600; font-size: 15px;")
        left.addWidget(titre)
        self.liste = QListWidget()
        self.liste.currentRowChanged.connect(self._on_select)
        left.addWidget(self.liste, 1)
        add_btn = QPushButton("+ Ajouter une boîte")
        add_btn.clicked.connect(self.new_account)
        left.addWidget(add_btn)
        lay.addLayout(left, 1)

        # ----- colonne droite : formulaire -----
        right = QWidget()
        form_lay = QVBoxLayout(right)
        form_lay.setContentsMargins(0, 0, 0, 0)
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
        self.folder = QLineEdit("INBOX")
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setValue(90)
        self.days.setSuffix(" jours")

        form.addRow("Nom de la boîte", self.label)
        form.addRow("Fournisseur", self.preset)
        form.addRow("Serveur IMAP", self.host)
        form.addRow("Port", self.port)
        form.addRow("Adresse e-mail", self.user)
        form.addRow("Mot de passe", self.password)
        form.addRow("Dossier", self.folder)
        form.addRow("Historique", self.days)
        form_lay.addLayout(form)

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

        # ----- maintenance -----
        maint = QHBoxLayout()
        maint.setSpacing(8)
        open_data = QPushButton("Ouvrir le dossier de données")
        open_data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA))))
        close_btn = QPushButton("Fermer")
        close_btn.clicked.connect(self.accept)
        maint.addWidget(open_data)
        maint.addStretch(1)
        maint.addWidget(close_btn)
        form_lay.addLayout(maint)

        lay.addWidget(right, 2)

        self.reload()

    # ---------- liste ----------
    def reload(self):
        db = db_load()
        accounts.ensure_default_account(db)
        db_save(db)
        self.accounts = accounts.list_accounts(db)
        self.liste.blockSignals(True)
        self.liste.clear()
        for acc in self.accounts:
            etat = acc.get("last_error") or (f"synchronisée le {acc['last_sync']}"
                                             if acc.get("last_sync") else "jamais synchronisée")
            item = QListWidgetItem(f"{acc.get('label') or acc.get('user')}\n{etat}")
            self.liste.addItem(item)
        self.liste.blockSignals(False)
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
        self.password.setPlaceholderText("•••••••• (enregistré)" if accounts.secret_get(acc["id"]) else "mot de passe")
        self.folder.setText(acc.get("folder") or "INBOX")
        self.days.setValue(int(acc.get("days") or 90))
        self.delete_btn.setEnabled(True)
        self.message.setText("")

    def new_account(self):
        self.editing = None
        self.liste.setCurrentRow(-1)
        self.form_title.setText("Nouvelle boîte")
        for w in (self.label, self.host, self.user, self.password):
            w.clear()
        self.folder.setText("INBOX")
        self.port.setValue(993)
        self.days.setValue(90)
        self.preset.setCurrentIndex(0)
        self.delete_btn.setEnabled(False)
        self.message.setText("")
        self.label.setFocus()

    def _apply_preset(self, _index):
        host = self.preset.currentData()
        if host:
            self.host.setText(host)

    # ---------- valeurs ----------
    def _values(self):
        return {
            "label": self.label.text().strip(),
            "host": self.host.text().strip(),
            "port": self.port.value(),
            "user": self.user.text().strip(),
            "password": self.password.text(),
            "folder": self.folder.text().strip() or "INBOX",
            "days": self.days.value(),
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
        texte = message
        if ok and dossiers:
            texte += "  Exemples : " + ", ".join(dossiers[:6])
            if self.folder.text().strip() not in dossiers:
                self.folder.setText(dossiers[0])
        self.message.setText(texte)

    def save(self):
        values = self._values()
        db = db_load()
        try:
            acc = accounts.upsert_account(db, values, account=self.editing)
        except ValueError as e:
            self.message.setText(str(e))
            return
        db_save(db)
        self.editing = acc["id"]
        self.reload()
        self.message.setText("Boîte enregistrée.")

    def delete(self):
        if not self.editing:
            return
        acc = accounts.get_account(db_load(), self.editing)
        if not acc:
            return
        db = db_load()
        accounts.remove_account(db, self.editing)
        db_save(db)
        self.editing = None
        self.reload()
        self.message.setText("Boîte supprimée (les bordereaux déjà importés sont conservés).")
