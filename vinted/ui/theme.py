"""Thème de l'interface native : palette douce, densité confortable, clair/sombre.

Un seul endroit pour les couleurs et les espacements : les écrans ne codent jamais une
couleur en dur, ils utilisent les constantes ci-dessous ou les feuilles de style.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# Palette « douce » : pas de noir pur, pas de blanc pur, accents désaturés.
LIGHT = {
    "bg": "#f4f5f7", "card": "#ffffff", "text": "#23272e", "muted": "#6b7280",
    "line": "#e2e5ea", "line_soft": "#edf0f3",
    "accent": "#2f6f7e", "accent_ink": "#ffffff",
    "ok": "#2f6f4f", "ok_bg": "#e7f2ec",
    "warn": "#9a6b18", "warn_bg": "#fbf1dc",
    "bad": "#a4483f", "bad_bg": "#fbe9e7",
    "urgent": "#c98a4b", "send": "#6f8fb5", "transit": "#6f9a9f",
    "livred": "#7f96c0", "done": "#7d9b84", "cancel": "#a0a4ab",
}
DARK = {
    "bg": "#14161b", "card": "#1b1e24", "text": "#e6e8ec", "muted": "#9aa1ad",
    "line": "#2a2f38", "line_soft": "#232730",
    "accent": "#79b3c0", "accent_ink": "#10222a",
    "ok": "#86b9a1", "ok_bg": "#1b2a24",
    "warn": "#d9b06a", "warn_bg": "#2e2718",
    "bad": "#d99a92", "bad_bg": "#2e1e1c",
    "urgent": "#c1924f", "send": "#7d99bd", "transit": "#79a3a8",
    "livred": "#8aa0c9", "done": "#87a48c", "cancel": "#8f949c",
}

# Couleur du liseré de catégorie, par clé renvoyée par vinted.sales.
CATEGORY_COLORS = {
    "A_ENVOYER_URGENT": "urgent",
    "A_ENVOYER": "send",
    "EN_TRANSIT": "transit",
    "LIVRE": "livred",
    "TERMINE": "done",
    "ANNULE": "cancel",
}


def is_dark(app=None):
    """Suit le thème de Windows (préférence système), surchargeable par VINTED_THEME."""
    import os

    forced = (os.environ.get("VINTED_THEME") or "").strip().lower()
    if forced in ("dark", "sombre"):
        return True
    if forced in ("light", "clair"):
        return False
    hints = (app or QApplication.instance()).styleHints()
    try:
        return hints.colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:  # Qt plus ancien
        return False


def palette(dark=None):
    app = QApplication.instance()
    return DARK if (dark if dark is not None else is_dark(app)) else LIGHT


def base_font():
    """Segoe UI Variable si présent, sinon Segoe UI : 10,5 pt (≈ 14 px) pour la lisibilité."""
    font = QFont("Segoe UI Variable Text")
    if not font.exactMatch():
        font = QFont("Segoe UI")
    font.setPointSizeF(10.5)
    return font


def apply(app, dark=None):
    """Applique police, palette Qt et feuille de style globale. Renvoie les couleurs utilisées."""
    colors = palette(dark)
    app.setFont(base_font())

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(colors["bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(colors["card"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["line_soft"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(colors["card"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(colors["accent"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(colors["accent_ink"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["card"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text"]))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(colors))
    return colors


def stylesheet(c):
    """QSS global : formes douces, séparateurs légers, boutons sobres."""
    return f"""
    QWidget {{ background: {c['bg']}; color: {c['text']}; }}
    QLabel {{ background: transparent; }}
    QLabel#muted, QLabel.muted {{ color: {c['muted']}; }}
    QLabel#thumb {{ background: {c['line_soft']}; border-radius: 8px; }}
    QPushButton[seg="true"]:checked {{
        background: {c['accent']}; color: {c['accent_ink']}; border-color: {c['accent']}; font-weight: 600;
    }}
    QTableWidget {{
        background: {c['card']}; border: 0; gridline-color: {c['line_soft']};
        alternate-background-color: {c['line_soft']};
    }}
    QTableWidget::item {{ padding: 4px 6px; }}
    QTableWidget::item:selected {{ background: {c['ok_bg']}; color: {c['text']}; }}
    QHeaderView::section {{
        background: {c['card']}; color: {c['muted']}; border: 0; border-bottom: 1px solid {c['line']};
        padding: 6px 8px; font-size: 12px; font-weight: 600;
    }}
    QFrame#card {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: 10px; }}
    QFrame#header {{ background: {c['card']}; border-bottom: 1px solid {c['line']}; }}
    QPushButton {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: 9px; padding: 7px 12px;
    }}
    QPushButton:hover {{ border-color: {c['accent']}; }}
    QPushButton:disabled {{ color: {c['muted']}; }}
    QPushButton#primary {{
        background: {c['accent']}; color: {c['accent_ink']}; border-color: {c['accent']};
        font-weight: 600;
    }}
    QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: 9px; padding: 7px 10px; selection-background-color: {c['accent']};
    }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {c['accent']}; }}
    QListWidget, QTreeWidget, QTableView {{
        background: {c['bg']}; border: 0; outline: 0;
    }}
    QListWidget::item, QTreeWidget::item {{ border: 0; padding: 0; }}
    QListWidget::item:selected, QTreeWidget::item:selected {{
        background: {c['ok_bg']}; color: {c['text']};
    }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
    QScrollBar::handle:vertical {{ background: {c['line']}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {c['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QMenu {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {c['ok_bg']}; }}
    QToolTip {{ background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']}; padding: 5px; }}
    """
