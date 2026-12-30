"""Réglages natifs : boîtes mail (plusieurs), test de connexion, suivi auto, maintenance.

Présentation en cartes ; sous 860 px de large, la liste des boîtes passe au-dessus du
formulaire (une seule colonne). Lit et écrit directement la base et les secrets.
"""
from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QBoxLayout, QCheckBox, QComboBox, QDialog, QFormLayout,
                               QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                               QVBoxLayout, QWidget)

from vinted import accounts, autosync, autotracking, printing, vinted_api
from vinted.mailbox import imap_connect, imap_folders, imap_hint
from vinted.storage import DATA, db_load, db_save
from vinted.ui import theme
from vinted.ui.flow_layout import FlowLayout

NARROW_WIDTH = 860

# (nom, serveur IMAP, port SSL) : le port fait partie du préréglage pour ne jamais
# garder celui d'un autre fournisseur quand on change de fournisseur.
PRESETS = [
    ("Infomaniak", "mail.infomaniak.com", 993),
    ("Gmail", "imap.gmail.com", 993),
    ("Outlook / Hotmail", "outlook.office365.com", 993),
    ("Yahoo Mail", "imap.mail.yahoo.com", 993),
    ("iCloud", "imap.mail.me.com", 993),
    ("Free", "imap.free.fr", 993),
    ("Orange", "imap.orange.fr", 993),
    ("Autre serveur", "", 993),
]

# Domaine de l'adresse → fournisseur, pour remplir serveur + port dès la saisie.
PROVIDERS_BY_DOMAIN = {
    "infomaniak.com": "Infomaniak", "ik.me": "Infomaniak", "infomaniak.ch": "Infomaniak",
    "gmail.com": "Gmail", "googlemail.com": "Gmail",
    "outlook.com": "Outlook / Hotmail", "outlook.fr": "Outlook / Hotmail",
    "hotmail.com": "Outlook / Hotmail", "hotmail.fr": "Outlook / Hotmail",
    "live.com": "Outlook / Hotmail", "live.fr": "Outlook / Hotmail", "msn.com": "Outlook / Hotmail",
    "yahoo.com": "Yahoo Mail", "yahoo.fr": "Yahoo Mail",
    "icloud.com": "iCloud", "me.com": "iCloud", "mac.com": "iCloud",
    "free.fr": "Free",
    "orange.fr": "Orange", "wanadoo.fr": "Orange",
}


def _preset_index(name):
    for i, preset in enumerate(PRESETS):
        if preset[0] == name:
            return i
    return len(PRESETS) - 1


def _preset_for_host(host):
    """Index du préréglage dont le serveur est `host` (sinon « Autre serveur »)."""
    host = (host or "").strip().lower()
    for i, (_name, preset_host, _port) in enumerate(PRESETS):
        if preset_host and preset_host.lower() == host:
            return i
    return len(PRESETS) - 1

PASSWORD_HELP = (
    "<b>Où trouver ce mot de passe ?</b><br>"
    "Infomaniak : Manager → Mail → ton adresse → mot de passe d'application.<br>"
    "Gmail : compte Google → Sécurité → validation en deux étapes → mots de passe des applications.<br>"
    "iCloud : compte Apple → Connexion et sécurité → mots de passe des apps "
    "(obligatoire pour l'IMAP ; serveur imap.mail.me.com, port 993).<br>"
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


class _ClickableLabel(QLabel):
    """Libellé cliquable (pour cocher/décocher une case depuis son texte replié)."""
    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class _CheckRow(QWidget):
    """Case à cocher dont le libellé passe à la ligne (aucun texte coupé en étroit).

    Expose isChecked()/setChecked() et le signal toggled comme un QCheckBox ; la case
    elle-même reste un vrai QCheckBox (clavier, thème, accessibilité).
    """
    toggled = Signal(bool)

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self._box = QCheckBox()
        self._box.setAccessibleName(text)
        self._label = _ClickableLabel(text)
        self._label.setWordWrap(True)
        self._label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._label.clicked.connect(self._toggle)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self._box, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self._label, 1)
        self._box.toggled.connect(self.toggled.emit)

    def _toggle(self):
        if self.isEnabled():
            self._box.toggle()

    def isChecked(self):
        return self._box.isChecked()

    def setChecked(self, value):
        self._box.setChecked(bool(value))

    def checkState(self):
        return self._box.checkState()


class _AccountRow(QWidget):
    """Carte d'une boîte mail : pastille + nom + adresse/état repliés (jamais tronqués)."""

    def __init__(self, dot, title, subtitle, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.dot = QLabel()
        self.dot.setPixmap(dot)
        self.dot.setFixedSize(14, 14)
        self.dot.setStyleSheet("background: transparent;")
        lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(2)
        self.title = QLabel(title)
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight: 600; background: transparent;")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.subtitle = QLabel(subtitle)
        self.subtitle.setWordWrap(True)
        self.subtitle.setObjectName("muted")
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        lay.addLayout(texts, 1)


class _AccountList(QListWidget):
    """Liste des boîtes en cartes de hauteur adaptée à la largeur disponible."""
    # Padding vertical/horizontal du style QListWidget#accountList::item (theme.py)
    # + marge intérieure autour du widget d'item.
    ROW_INSET_H = 32
    ROW_INSET_V = 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.viewport() and event.type() == QEvent.Type.Resize:
            self.refit()
        return super().eventFilter(obj, event)

    def add_row(self, item, row):
        self.addItem(item)
        self.setItemWidget(item, row)
        self._rows.append((item, row))

    def clear_rows(self):
        self.clear()
        self._rows = []

    def refit(self):
        """Recalcule la hauteur de chaque carte pour que tout le texte soit visible."""
        width = max(80, self.viewport().width() - self.ROW_INSET_H)
        for item, row in self._rows:
            lay = row.layout()
            needed = lay.heightForWidth(width) if lay is not None else -1
            if needed <= 0:
                needed = row.sizeHint().height()
            item.setSizeHint(QSize(0, needed + self.ROW_INSET_V))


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


class _VintedWorker(QThread):
    done = Signal(bool, str, dict)

    def __init__(self, token):
        super().__init__()
        self.token = token

    def run(self):
        try:
            user = vinted_api.fetch_current_user(token=self.token)
        except vinted_api.VintedApiError as e:
            self.done.emit(False, str(e), {})
        except Exception as e:  # noqa: BLE001 — jamais de plantage silencieux du thread
            self.done.emit(False, f"Connexion à Vinted impossible : {e}", {})
        else:
            self.done.emit(True, "", user)


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Réglages")
        self.setMinimumSize(400, 360)
        self.setSizeGripEnabled(True)
        self._fit_to_screen(parent)
        self.colors = theme.palette()
        c = self.colors
        self.editing = None
        self.accounts = []
        self._worker = None
        self._loading_track = True
        self._loading_print = True
        self._vinted_worker = None
        self._narrow = None

        self.root = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.root.setContentsMargins(18, 16, 18, 16)
        self.root.setSpacing(16)

        # ----- colonne gauche : liste des boîtes (cartes) -----
        self.left_widget = QWidget()
        left = QVBoxLayout(self.left_widget)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        self.left_lay = left
        left.addWidget(self._section_title("Boîtes mail", "inbox"))
        self.intro = QLabel("Connexion IMAP en lecture seule : tes mails ne sont pas marqués comme lus. "
                            "Plusieurs boîtes coexistent dans la même liste, chacune avec sa boîte d'origine.")
        self.intro.setObjectName("muted")
        self.intro.setWordWrap(True)
        self.intro.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left.addWidget(self.intro)
        self.liste = _AccountList()
        self.liste.setObjectName("accountList")
        self.liste.setSpacing(5)
        self.liste.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.liste.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.liste.currentRowChanged.connect(self._on_select)
        left.addWidget(self.liste, 1)
        left_btns_host = QWidget()
        left_btns_host.setObjectName("formRow")
        left_btns_host.setStyleSheet("QWidget#formRow { background: transparent; }")
        left_btns = FlowLayout(left_btns_host, margin=0, h_spacing=8, v_spacing=8)
        add_btn = QPushButton("+ Ajouter une boîte")
        add_btn.setIcon(theme.icon("plus", c["text"], 15))
        add_btn.clicked.connect(self.new_account)
        left_btns.addWidget(add_btn)
        self.forget_btn = QPushButton("Tout oublier")
        self.forget_btn.setIcon(theme.icon("trash", c["text"], 15))
        self.forget_btn.setToolTip("Supprimer toutes les boîtes mail enregistrées (adresses et mots de passe)")
        self.forget_btn.clicked.connect(self.forget_all)
        left_btns.addWidget(self.forget_btn)
        left.addWidget(left_btns_host)
        self.root.addWidget(self.left_widget, 1)

        # ----- colonne droite : formulaire en cartes (défilant) -----
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right = QWidget()
        right_scroll.setWidget(right)
        self.right_scroll = right_scroll
        self.right_widget = right
        right.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        form_lay = QVBoxLayout(right)
        form_lay.setContentsMargins(0, 0, 12, 0)
        form_lay.setSpacing(12)

        # --- carte 1 : boîte mail ---
        card, cl = self._card()
        self.form_title = QLabel("Nouvelle boîte")
        self.form_title.setStyleSheet("font-weight: 700; font-size: 15px; background: transparent;")
        self.form_title.setWordWrap(True)
        self.form_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(self.form_title)

        form = QFormLayout()
        form.setSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form = form
        self.label = QLineEdit()
        self.label.setPlaceholderText("Vinted A")
        self.preset = QComboBox()
        for name, host, _port in PRESETS:
            self.preset.addItem(name, host)
        self.preset.currentIndexChanged.connect(self._apply_preset)
        self.host = QLineEdit()
        self.host.setPlaceholderText("mail.infomaniak.com")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(993)
        self.user = QLineEdit()
        self.user.setPlaceholderText("prenom@exemple.fr")
        self.user.textChanged.connect(self._on_email_changed)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.folder = QComboBox()
        self.folder.setEditable(True)
        self.folder.addItem("INBOX")
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setValue(90)
        self.days.setSuffix(" jours")
        self.active = _CheckRow("Boîte active (lue à la synchronisation)")
        self.active.setChecked(True)

        form.addRow("Nom de la boîte", self.label)
        form.addRow("Fournisseur", self.preset)
        form.addRow("Serveur IMAP", self.host)
        form.addRow("Port", self.port)
        form.addRow("Adresse e-mail", self.user)
        form.addRow("Mot de passe", self.password)
        form.addRow("Dossier", self.folder)
        form.addRow("Historique", self.days)
        cl.addLayout(form)
        cl.addWidget(self.active)

        self.help = QLabel(PASSWORD_HELP)
        self.help.setObjectName("muted")
        self.help.setWordWrap(True)
        self.help.setTextFormat(Qt.TextFormat.RichText)
        self.help.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(self.help)

        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setObjectName("muted")
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(self.message)

        buttons_host = QWidget()
        buttons_host.setObjectName("formRow")
        buttons_host.setStyleSheet("QWidget#formRow { background: transparent; }")
        buttons = FlowLayout(buttons_host, margin=0, h_spacing=8, v_spacing=8)
        self.test_btn = QPushButton("Tester la connexion")
        self.test_btn.setIcon(theme.icon("refresh", c["text"], 15))
        self.test_btn.clicked.connect(self.test)
        self.save_btn = QPushButton("Enregistrer")
        self.save_btn.setIcon(theme.icon("check", c["accent_ink"], 15))
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        self.delete_btn = QPushButton("Supprimer")
        self.delete_btn.setIcon(theme.icon("trash", c["text"], 15))
        self.delete_btn.clicked.connect(self.delete)
        buttons.addWidget(self.test_btn)
        buttons.addWidget(self.delete_btn)
        buttons.addWidget(self.save_btn)
        cl.addWidget(buttons_host)
        form_lay.addWidget(card)

        # --- carte 2 : suivi automatique des colis ---
        card, cl = self._card()
        cl.addWidget(self._section_title("Suivi automatique des colis", "truck", 14))
        self.track_auto = _CheckRow("Vérifier les suivis automatiquement")
        cl.addWidget(self.track_auto)
        track_host = QWidget()
        track_host.setObjectName("formRow")
        track_host.setStyleSheet("QWidget#formRow { background: transparent; }")
        track_row = FlowLayout(track_host, margin=0, h_spacing=8, v_spacing=8)
        track_row.addWidget(QLabel("Toutes les"))
        self.track_interval = QSpinBox()
        self.track_interval.setRange(10, 1440)
        self.track_interval.setValue(60)
        self.track_interval.setSuffix(" min")
        self.track_interval.setSingleStep(5)
        track_row.addWidget(self.track_interval)
        cl.addWidget(track_host)
        track_hint = QLabel("Au démarrage puis à cet intervalle, l'appli interroge les transporteurs "
                            "sans navigateur ouvert (Colissimo, Chronopost, Vinted Go ; Mondial Relay "
                            "n'expose pas de suivi public).")
        track_hint.setObjectName("muted")
        track_hint.setWordWrap(True)
        track_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(track_hint)
        form_lay.addWidget(card)

        # --- carte 3 : synchronisation automatique des boîtes mail ---
        card, cl = self._card()
        cl.addWidget(self._section_title("Synchronisation automatique des boîtes mail", "refresh", 14))
        self.sync_auto = _CheckRow("Activer la synchronisation automatique")
        cl.addWidget(self.sync_auto)
        sync_host = QWidget()
        sync_host.setObjectName("formRow")
        sync_host.setStyleSheet("QWidget#formRow { background: transparent; }")
        sync_row = FlowLayout(sync_host, margin=0, h_spacing=8, v_spacing=8)
        sync_row.addWidget(QLabel("Toutes les"))
        self.sync_interval = QSpinBox()
        self.sync_interval.setRange(autosync.MIN_INTERVAL, autosync.MAX_INTERVAL)
        self.sync_interval.setValue(autosync.DEFAULT_INTERVAL)
        self.sync_interval.setSuffix(" min")
        self.sync_interval.setSingleStep(15)
        sync_row.addWidget(self.sync_interval)
        cl.addWidget(sync_host)
        sync_hint = QLabel("Au démarrage puis à cet intervalle, lit toutes les boîtes actives (IMAP, "
                           "lecture seule) en arrière-plan et annonce les nouveaux bordereaux et ventes.")
        sync_hint.setObjectName("muted")
        sync_hint.setWordWrap(True)
        sync_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(sync_hint)
        form_lay.addWidget(card)

        # --- carte 4 : impression des bordereaux ---
        card, cl = self._card()
        cl.addWidget(self._section_title("Impression des bordereaux", "printer", 14))
        print_form = QFormLayout()
        print_form.setSpacing(9)
        print_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        print_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        print_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.printer_box = QComboBox()
        self.printer_box.setToolTip("File Windows utilisée par le bouton « Imprimer »")
        self.printer_box.addItem("Automatique (imprimante d'étiquettes)", "")
        for name in printing.available_printers():
            self.printer_box.addItem(name, name)
        print_form.addRow("Imprimante", self.printer_box)
        cl.addLayout(print_form)
        self.watermark_check = _CheckRow(
            "Nom de l'article en filigrane discret sur chaque bordereau")
        self.watermark_check.setChecked(True)
        cl.addWidget(self.watermark_check)
        print_hint = QLabel("Les bordereaux cochés sont imprimés en 10 × 15 cm, un par page "
                            "(imprimante d'étiquettes, par exemple « Y41BT Label »), avec le nom de "
                            "l'article en tout petit dans le bas de l'étiquette.")
        print_hint.setObjectName("muted")
        print_hint.setWordWrap(True)
        print_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(print_hint)
        form_lay.addWidget(card)

        # --- carte 5 : compte Vinted (lecture seule des informations du compte) ---
        card, cl = self._card()
        cl.addWidget(self._section_title("Compte Vinted", "user", 14))
        vinted_intro = QLabel("Connecte l'application à ton compte Vinted pour afficher ton profil "
                              "(pseudo, note, avis, abonnés, articles…). Lecture seule : aucune "
                              "recherche d'articles, aucun bot, aucune action automatique. Les "
                              "requêtes sont espacées et mises en pause automatiquement en cas "
                              "de blocage.")
        vinted_intro.setObjectName("muted")
        vinted_intro.setWordWrap(True)
        vinted_intro.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(vinted_intro)
        vinted_form = QFormLayout()
        vinted_form.setSpacing(9)
        vinted_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        vinted_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        vinted_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.vinted_token = QLineEdit()
        self.vinted_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.vinted_token.setPlaceholderText("Colle ton jeton Vinted ici")
        vinted_form.addRow("Jeton Vinted", self.vinted_token)
        cl.addLayout(vinted_form)
        vinted_help = QLabel(
            "<b>Où trouver mon jeton ?</b><br>"
            "Ouvre vinted.fr dans ton navigateur, connecte-toi, puis (Chrome) F12 → Application → "
            "Cookies → vinted.fr → copie la valeur de <b>access_token_web</b>. Le jeton est "
            "conservé chiffré sur cet ordinateur, jamais affiché ni envoyé ailleurs qu'à Vinted.")
        vinted_help.setObjectName("muted")
        vinted_help.setWordWrap(True)
        vinted_help.setTextFormat(Qt.TextFormat.RichText)
        vinted_help.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(vinted_help)
        vinted_btns_host = QWidget()
        vinted_btns_host.setObjectName("formRow")
        vinted_btns_host.setStyleSheet("QWidget#formRow { background: transparent; }")
        vinted_btns = FlowLayout(vinted_btns_host, margin=0, h_spacing=8, v_spacing=8)
        self.vinted_connect_btn = QPushButton("Connecter")
        self.vinted_connect_btn.setIcon(theme.icon("user", c["text"], 15))
        self.vinted_connect_btn.setObjectName("primary")
        self.vinted_connect_btn.clicked.connect(self.vinted_connect)
        self.vinted_forget_btn = QPushButton("Oublier le jeton")
        self.vinted_forget_btn.setIcon(theme.icon("trash", c["text"], 15))
        self.vinted_forget_btn.clicked.connect(self.vinted_forget)
        vinted_btns.addWidget(self.vinted_connect_btn)
        vinted_btns.addWidget(self.vinted_forget_btn)
        cl.addWidget(vinted_btns_host)
        self.vinted_status = QLabel("")
        self.vinted_status.setObjectName("muted")
        self.vinted_status.setWordWrap(True)
        self.vinted_status.setTextFormat(Qt.TextFormat.RichText)
        self.vinted_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cl.addWidget(self.vinted_status)
        form_lay.addWidget(card)

        # --- carte 6 : maintenance ---
        card, cl = self._card()
        cl.addWidget(self._section_title("Maintenance", "settings", 14))
        maint_host = QWidget()
        maint_host.setObjectName("formRow")
        maint_host.setStyleSheet("QWidget#formRow { background: transparent; }")
        maint = FlowLayout(maint_host, margin=0, h_spacing=8, v_spacing=8)
        open_data = QPushButton("Ouvrir le dossier de données")
        open_data.setIcon(theme.icon("external", c["text"], 15))
        open_data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA))))
        self.restart_btn = QPushButton("Redémarrer l'application")
        self.restart_btn.setIcon(theme.icon("refresh", c["text"], 15))
        self.restart_btn.setToolTip("Relance l'application (utile après une mise à jour ou si elle ne répond plus)")
        self.restart_btn.clicked.connect(self.restart)
        maint.addWidget(open_data)
        maint.addWidget(self.restart_btn)
        cl.addWidget(maint_host)
        form_lay.addWidget(card)
        form_lay.addStretch(1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton("Fermer")
        close_btn.setIcon(theme.icon("close", c["text"], 15))
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        self.close_btn = close_btn

        # « Fermer » reste toujours visible sous la zone défilante (jamais à chercher en bas
        # d'une longue liste de cartes, même en fenêtre basse).
        right_box = QWidget()
        right_box_lay = QVBoxLayout(right_box)
        right_box_lay.setContentsMargins(0, 0, 0, 0)
        right_box_lay.setSpacing(10)
        right_box_lay.addWidget(right_scroll, 1)
        right_box_lay.addLayout(foot)
        self.right_box = right_box
        self.root.addWidget(right_box, 2)

        self.reload()
        self._load_tracking()
        self._load_printing()
        self._load_vinted()
        self.track_auto.toggled.connect(self._on_track_changed)
        self.track_interval.valueChanged.connect(self._on_track_changed)
        self.sync_auto.toggled.connect(self._on_sync_changed)
        self.sync_interval.valueChanged.connect(self._on_sync_changed)
        self.printer_box.currentIndexChanged.connect(self._on_printing_changed)
        self.watermark_check.toggled.connect(self._on_printing_changed)
        self._apply_responsive()

    # ---------- construction ----------
    def _section_title(self, text, icon_name=None, size=15):
        box = QWidget()
        box.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        if icon_name:
            ic = QLabel()
            ic.setFixedSize(size + 3, size + 3)
            ic.setPixmap(theme.icon_pixmap(icon_name, self.colors["accent"], size))
            ic.setStyleSheet("background: transparent;")
            lay.addWidget(ic)
        lab = QLabel(text)
        lab.setStyleSheet(f"font-size: {size}px; font-weight: 700; background: transparent;")
        lab.setWordWrap(True)
        lab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(lab, 1)
        return box

    def _card(self):
        box = QFrame()
        box.setObjectName("card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)
        return box, lay

    # ---------- responsive ----------
    def _fit_to_screen(self, parent=None):
        """Ouvre le dialogue à une taille qui tient dans l'écran disponible (sans déborder)."""
        screen = parent.screen() if parent is not None else None
        screen = screen or QApplication.primaryScreen()
        if screen is None:
            self.resize(980, 830)
            return
        avail = screen.availableGeometry()
        width = max(self.minimumWidth(), min(980, avail.width() - 48))
        height = max(self.minimumHeight(), min(830, avail.height() - 64))
        self.resize(width, height)
        self.move(avail.x() + (avail.width() - width) // 2,
                  avail.y() + (avail.height() - height) // 2)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive(event.size().width())

    def _apply_responsive(self, width=None):
        width = self.width() if width is None else width
        narrow = width < NARROW_WIDTH
        if self._narrow != narrow:
            self._narrow = narrow
            self.root.setDirection(QBoxLayout.Direction.TopToBottom if narrow
                                   else QBoxLayout.Direction.LeftToRight)
            self.root.setStretch(0, 0)
            self.root.setStretch(1, 1)
            self.left_widget.setMinimumWidth(0 if narrow else 360)
            self.left_widget.setMaximumWidth(16777215 if narrow else 360)
            self.left_lay.setStretchFactor(self.liste, 0 if narrow else 1)
            self.intro.setVisible(not narrow)
            self.form.setRowWrapPolicy(
                QFormLayout.RowWrapPolicy.WrapLongRows if narrow
                else QFormLayout.RowWrapPolicy.DontWrapRows)
            self.root.setContentsMargins(*((12, 10, 12, 10) if narrow else (18, 16, 18, 16)))
            self.root.setSpacing(10 if narrow else 16)
        # En une colonne, la liste des boîtes prend une part raisonnable de la hauteur :
        # le formulaire garde l'essentiel de la place, même dans une fenêtre basse.
        if narrow:
            max_h = max(96, min(170, int(self.height() * 0.24)))
            self.liste.setMaximumHeight(max_h)
            self.liste.setMinimumHeight(min(72, max_h))
        else:
            self.liste.setMaximumHeight(16777215)
            self.liste.setMinimumHeight(0)

    # ---------- liste ----------
    def _dot(self, acc):
        c = self.colors
        if not acc.get("active", True):
            color = c["cancel"]
        elif acc.get("last_error"):
            color = c["bad"]
        elif acc.get("last_sync"):
            color = c["ok"]
        else:
            color = c["highlight"]
        return theme.icon_pixmap("check", color, 18) if False else self._plain_dot(color)

    def _plain_dot(self, color):
        from PySide6.QtGui import QColor, QPainter, QPixmap

        pix = QPixmap(20, 20)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(5, 5, 10, 10)
        painter.end()
        pix.setDevicePixelRatio(2.0)
        return pix

    def reload(self):
        db = db_load()
        accounts.ensure_default_account(db)
        db_save(db)
        self.accounts = [accounts.public_account(a) for a in accounts.list_accounts(db)]
        self.liste.blockSignals(True)
        self.liste.clear_rows()
        for acc in self.accounts:
            etat = _state_text(acc)
            off = "" if acc.get("active", True) else " (désactivée)"
            name = f"{acc.get('label') or acc.get('user')}{off}"
            subtitle = f"{acc.get('user', '')} · {etat}"
            # Le texte n'est pas dessiné par le délégué (la carte le fait, replié) : on le
            # garde pour l'accessibilité et les infobulles.
            item = QListWidgetItem("")
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{name}\n{subtitle}")
            item.setToolTip(f"{name}\n{subtitle}")
            color = (self.colors["cancel"] if not acc.get("active", True)
                     else self.colors["bad"] if acc.get("last_error")
                     else self.colors["ok"] if acc.get("last_sync")
                     else self.colors["highlight"])
            self.liste.add_row(item, _AccountRow(self._plain_dot(color), name, subtitle))
        self.liste.refit()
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
        self._show_preset_for_host(acc.get("host") or "")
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
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(0)
        self.preset.blockSignals(False)
        self._apply_preset(0)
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
        """Choisit un fournisseur : son serveur ET son port, jamais celui du précédent."""
        host, port = self.preset.currentData(), PRESETS[self.preset.currentIndex()][2]
        if host:
            self.host.setText(host)
            self.port.setValue(int(port or 993))

    def _show_preset_for_host(self, host):
        """Affiche le fournisseur réellement enregistré (sans réécrire serveur ni port)."""
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(_preset_for_host(host))
        self.preset.blockSignals(False)

    def _on_email_changed(self, text):
        """Nouvelle boîte : l'adresse saisie choisit le fournisseur et son port.

        Seulement si le serveur n'a pas été personnalisé (vide ou celui du fournisseur
        affiché) et en création : modifier une boîte existante ne change rien.
        """
        if self.editing is not None:
            return
        address = (text or "").strip().lower()
        if "@" not in address:
            return
        provider = PROVIDERS_BY_DOMAIN.get(address.rsplit("@", 1)[1])
        if not provider:
            return
        current_host = self.host.text().strip().lower()
        preset_host = (self.preset.currentData() or "").lower()
        if current_host and current_host != preset_host:
            return  # serveur saisi à la main : on le respecte
        idx = _preset_index(provider)
        if idx != self.preset.currentIndex() or current_host != PRESETS[idx][1].lower():
            self.preset.setCurrentIndex(idx)
            self._apply_preset(idx)

    # ---------- suivi automatique / synchro automatique ----------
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

    # ---------- impression ----------
    def _load_printing(self):
        s = QSettings()
        name = str(s.value("printing/printer", "") or "")
        idx = self.printer_box.findData(name)
        self.printer_box.setCurrentIndex(idx if idx >= 0 else 0)
        self.watermark_check.setChecked(s.value("printing/watermark", True, type=bool))
        self._loading_print = False

    def _on_printing_changed(self, *_args):
        if self._loading_print:
            return
        s = QSettings()
        s.setValue("printing/printer", self.printer_box.currentData() or "")
        s.setValue("printing/watermark", self.watermark_check.isChecked())
        s.sync()

    # ---------- compte Vinted ----------
    def _show_vinted_profile(self, user, cached=False):
        summary = vinted_api.account_summary(user)
        if not summary:
            self.vinted_status.setText("Connecté, mais Vinted n'a pas renvoyé de profil lisible.")
            return
        lines = [f"<b>Connecté : {summary['title']}</b>"]
        if summary["details"]:
            lines.append(summary["details"])
        if summary["location"]:
            lines.append(summary["location"])
        if summary["badges"]:
            lines.append(summary["badges"])
        if cached:
            age = vinted_api.cache_age()
            if age is not None:
                lines.append(f"<i>Profil en cache (mis à jour il y a "
                             f"{vinted_api.format_duration(age)}) — aucune requête envoyée.</i>")
        self.vinted_status.setText("<br>".join(lines))

    def _load_vinted(self):
        self.vinted_token.clear()
        self.vinted_forget_btn.setEnabled(vinted_api.has_token())
        remaining = vinted_api.cooldown_remaining()
        if remaining > 0:
            self.vinted_connect_btn.setText("Actualiser")
            self.vinted_status.setText("Requêtes Vinted en pause (encore "
                                       f"{vinted_api.format_duration(remaining)}).")
        elif vinted_api.has_token():
            self.vinted_token.setPlaceholderText("•••••••• (jeton enregistré)")
            self.vinted_connect_btn.setText("Actualiser")
            cached = vinted_api.cache_get()
            if cached is not None:
                self._show_vinted_profile(cached, cached=True)
            else:
                self.vinted_status.setText("Un jeton est enregistré. Clique sur « Actualiser » pour "
                                           "afficher les informations de ton compte.")
        else:
            self.vinted_token.setPlaceholderText("Colle ton jeton Vinted ici")
            self.vinted_connect_btn.setText("Connecter")
            self.vinted_status.setText("")

    def vinted_connect(self):
        remaining = vinted_api.cooldown_remaining()
        if remaining > 0:
            self.vinted_status.setText("Requêtes Vinted en pause (encore "
                                       f"{vinted_api.format_duration(remaining)}). "
                                       "Réessaie plus tard.")
            return
        token = self.vinted_token.text().strip()
        if not token:
            if vinted_api.has_token():
                token = vinted_api.token_get()
            else:
                self.vinted_status.setText("Colle ton jeton Vinted puis clique sur « Connecter ».")
                return
        cached = vinted_api.cache_get(token)
        if cached is not None:
            self._show_vinted_profile(cached, cached=True)
            return
        self.vinted_connect_btn.setEnabled(False)
        self.vinted_connect_btn.setText("Connexion…")
        self.vinted_status.setText("Connexion à Vinted…")
        self._vinted_worker = _VintedWorker(token)
        self._vinted_worker.done.connect(self._on_vinted)
        self._vinted_worker.start()

    def _on_vinted(self, ok, message, user):
        self.vinted_connect_btn.setEnabled(True)
        self.vinted_connect_btn.setText("Actualiser" if vinted_api.has_token() else "Connecter")
        if not ok:
            self.vinted_status.setText(message or "Connexion impossible.")
            return
        vinted_api.token_set(self.vinted_token.text().strip() or vinted_api.token_get())
        self.vinted_forget_btn.setEnabled(True)
        self.vinted_token.clear()
        self.vinted_token.setPlaceholderText("•••••••• (jeton enregistré)")
        self._show_vinted_profile(user, cached=False)

    def vinted_forget(self):
        vinted_api.token_set("")
        self.vinted_token.clear()
        self.vinted_token.setPlaceholderText("Colle ton jeton Vinted ici")
        self.vinted_connect_btn.setText("Connecter")
        self.vinted_forget_btn.setEnabled(False)
        self.vinted_status.setText("Jeton Vinted supprimé.")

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
        self.test_btn.setText("Connexion…")
        self.message.setText("Connexion au serveur…")
        self._worker = _TestWorker(cfg)
        self._worker.done.connect(self._on_tested)
        self._worker.start()

    def _on_tested(self, ok, message, dossiers):
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Tester la connexion")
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
        self._select_by_id(target)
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
