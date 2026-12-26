"""Thème de l'interface native : palette douce, densité confortable, clair/sombre.

Un seul endroit pour les couleurs et les espacements : les écrans ne codent jamais une
couleur en dur, ils utilisent les constantes ci-dessous ou les feuilles de style.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# Palette « Vinted classique » (choix utilisateur) : teal officiel #007782 sur fond blanc et
# gris très clair, texte encre #15191a (jamais de noir pur). Le thème sombre reprend le même
# esprit : anthracite neutre + teal éclairci pour rester lisible sur fond foncé.
LIGHT = {
    "bg": "#f6f7f8", "card": "#ffffff", "text": "#15191a", "muted": "#5a6566",
    "line": "#e0e4e8", "line_soft": "#edf2f2",
    "accent": "#007782", "accent_ink": "#ffffff",
    "ok": "#28865a", "ok_bg": "#e3f4ec",
    "warn": "#a86500", "warn_bg": "#fff2d4",
    "bad": "#c23b4b", "bad_bg": "#fde8ea",
    "urgent": "#d99a1c", "send": "#007782", "transit": "#2b9ca6",
    "livred": "#4c8fbf", "done": "#28865a", "cancel": "#9aa3a6",
}
DARK = {
    "bg": "#15191a", "card": "#1e2426", "text": "#e9eef0", "muted": "#94a0a3",
    "line": "#2d3639", "line_soft": "#242c2e",
    "accent": "#3fb8c4", "accent_ink": "#052226",
    "ok": "#6fcfae", "ok_bg": "#16312a",
    "warn": "#f0c05a", "warn_bg": "#332b16",
    "bad": "#f09098", "bad_bg": "#3a2023",
    "urgent": "#e8b04a", "send": "#45b5c0", "transit": "#4fc4bb",
    "livred": "#6ea4d2", "done": "#69c99c", "cancel": "#8b9a9d",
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
