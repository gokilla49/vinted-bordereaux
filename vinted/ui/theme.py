"""Thème de l'interface native : palette douce, densité confortable, clair/sombre.

Un seul endroit pour les couleurs et les espacements : les écrans ne codent jamais une
couleur en dur, ils utilisent les constantes ci-dessous ou les feuilles de style.
Les petites icônes vectorielles dessinées (chevrons des listes déroulantes et compteurs,
coche des cases à cocher) sont générées en PNG dans `data/cache/icones/` selon la palette.
"""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (QColor, QFont, QImage, QPainter, QPalette, QPen, QPolygonF)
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


# ---------- petites icônes dessinées (PNG mis en cache dans data/cache/icones/) ----------
def _mix(color_a, color_b, ratio):
    """Mélange deux couleurs (ratio 0 → color_a, 1 → color_b)."""
    a, b = QColor(color_a), QColor(color_b)
    blend = lambda x, y: int(round(x + (y - x) * ratio))  # noqa: E731
    return QColor(blend(a.red(), b.red()), blend(a.green(), b.green()), blend(a.blue(), b.blue())).name()


def _write_icon(folder, name, color, size, points, width):
    """Dessine une polyligne (coordonnées 0..1) en PNG ; renvoie son chemin POSIX ou ""."""
    path = folder / f"{name}-{color.lstrip('#')}.png"
    if path.exists():
        return path.as_posix()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        img = QImage(size, size, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color))
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(x * size, y * size) for x, y in points]))
        painter.end()
        img.save(str(path), "PNG")
        return path.as_posix()
    except Exception:
        return ""


def _icons(c):
    from vinted.storage import DATA

    folder = DATA / "cache" / "icones"
    chevron_down = [(0.24, 0.38), (0.50, 0.64), (0.76, 0.38)]
    chevron_up = [(0.24, 0.62), (0.50, 0.36), (0.76, 0.62)]
    check = [(0.20, 0.52), (0.42, 0.74), (0.80, 0.28)]
    return {
        "chevron_down": _write_icon(folder, "chevron-down", c["muted"], 14, chevron_down, 1.8),
        "chevron_up": _write_icon(folder, "chevron-up", c["muted"], 14, chevron_up, 1.8),
        "check": _write_icon(folder, "check", c["accent_ink"], 16, check, 2.4),
    }


def stylesheet(c):
    """QSS global : formes douces, boutons et champs modernes (survol, appui, focus)."""
    dark = QColor(c["bg"]).lightness() < 128
    accent = c["accent"]
    accent_fg = c["accent_ink"]
    lighten_target = "#ffffff" if dark else "#000000"
    accent_hover = _mix(accent, lighten_target, 0.14)
    accent_pressed = _mix(accent, lighten_target, 0.24)
    hover_bg = _mix(c["card"], accent, 0.10)
    pressed_bg = _mix(c["card"], accent, 0.18)
    soft = _mix(c["card"], accent, 0.12)          # surfaces teintées (sélection, survol)
    field_hover = c["cancel"]
    icons = _icons(c)

    def img(key, prop="image"):
        return f'{prop}: url("{icons[key]}");' if icons.get(key) else ""

    return f"""
    QWidget {{ background: {c['bg']}; color: {c['text']}; }}
    QLabel {{ background: transparent; }}
    QLabel#muted, QLabel.muted {{ color: {c['muted']}; }}
    QLabel#thumb {{ background: {c['line_soft']}; border-radius: 8px; }}
    QFrame#card {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: 10px; }}
    QFrame#header {{ background: {c['card']}; border-bottom: 1px solid {c['line']}; }}

    /* ----- boutons ----- */
    QPushButton {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: 10px; padding: 8px 14px; min-height: 19px; font-weight: 500;
    }}
    QPushButton:hover {{ background: {hover_bg}; border-color: {accent}; }}
    QPushButton:pressed {{ background: {pressed_bg}; border-color: {accent_pressed}; }}
    QPushButton:focus {{ border-color: {accent}; }}
    QPushButton:disabled {{ color: {c['muted']}; background: {c['line_soft']}; border-color: {c['line']}; }}
    QPushButton#primary {{
        background: {accent}; color: {accent_fg}; border: 1px solid {accent}; font-weight: 600;
    }}
    QPushButton#primary:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
    QPushButton#primary:pressed {{ background: {accent_pressed}; border-color: {accent_pressed}; }}
    QPushButton#primary:disabled {{
        background: {c['line_soft']}; color: {c['muted']}; border-color: {c['line']};
    }}
    QPushButton[seg="true"] {{ border-radius: 10px; padding: 7px 13px; min-height: 18px; }}
    QPushButton[seg="true"]:hover {{ background: {hover_bg}; border-color: {accent}; }}
    QPushButton[seg="true"]:checked {{
        background: {accent}; color: {accent_fg}; border-color: {accent}; font-weight: 600;
    }}
    QPushButton[seg="true"]:checked:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
    QPushButton[seg="true"]:checked:pressed {{ background: {accent_pressed}; border-color: {accent_pressed}; }}

    /* ----- champs, listes déroulantes, compteurs ----- */
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: 10px; padding: 8px 12px; min-height: 19px;
        selection-background-color: {accent}; selection-color: {accent_fg};
    }}
    QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
    QPlainTextEdit:hover, QTextEdit:hover {{ border-color: {field_hover}; }}
    QLineEdit:focus, QComboBox:focus, QComboBox:on, QSpinBox:focus, QDoubleSpinBox:focus,
    QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {accent}; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {c['muted']}; background: {c['line_soft']};
    }}

    QComboBox {{ padding-right: 36px; }}
    QComboBox::drop-down {{
        subcontrol-origin: padding; subcontrol-position: center right;
        width: 32px; border: 0; background: transparent;
    }}
    QComboBox::drop-down:hover {{
        background: {soft}; border-top-right-radius: 9px; border-bottom-right-radius: 9px;
    }}
    QComboBox::down-arrow {{ {img('chevron_down')} width: 14px; height: 14px; }}
    QComboBox::down-arrow:on {{ {img('chevron_up')} }}
    QComboBox QAbstractItemView {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: 10px; padding: 5px; outline: 0;
        selection-background-color: {soft}; selection-color: {c['text']};
    }}
    QComboBox QAbstractItemView::item {{ padding: 7px 10px; border-radius: 7px; min-height: 22px; }}
    QComboBox QAbstractItemView::item:hover {{ background: {soft}; }}
    QComboBox QAbstractItemView::item:selected {{ background: {soft}; color: {c['text']}; }}

    QSpinBox, QDoubleSpinBox {{ padding-right: 34px; }}
    /* hauteur en pixels : « height: 50% » donne des boutons qui se chevauchent (Qt calcule
       le pourcentage sur une base de 100 px) et rendaient les deux flèches inversées */
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border; subcontrol-position: top right; width: 28px; height: 20px;
        border: 0; border-left: 1px solid {c['line']}; background: transparent;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border; subcontrol-position: bottom right; width: 28px; height: 20px;
        border: 0; border-left: 1px solid {c['line']}; background: transparent;
    }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover,
    QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {soft}; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ {img('chevron_up')} width: 12px; height: 12px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ {img('chevron_down')} width: 12px; height: 12px; }}

    QCheckBox {{ spacing: 8px; background: transparent; }}
    QCheckBox::indicator {{
        width: 18px; height: 18px; border-radius: 5px; border: 1px solid {c['line']};
        background: {c['card']};
    }}
    QCheckBox::indicator:hover {{ border-color: {accent}; }}
    QCheckBox::indicator:checked {{
        background: {accent}; border-color: {accent}; {img('check')}
    }}
    QCheckBox::indicator:checked:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
    QCheckBox::indicator:disabled {{ background: {c['line_soft']}; border-color: {c['line']}; }}

    /* ----- tableaux, listes ----- */
    QTableWidget {{
        background: {c['card']}; border: 0; gridline-color: {c['line_soft']};
        alternate-background-color: {c['line_soft']};
    }}
    QTableWidget::item {{ padding: 4px 6px; }}
    QTableWidget::item:selected {{ background: {soft}; color: {c['text']}; }}
    QHeaderView::section {{
        background: {c['card']}; color: {c['muted']}; border: 0; border-bottom: 1px solid {c['line']};
        padding: 6px 8px; font-size: 12px; font-weight: 600;
    }}
    QListWidget, QTreeWidget, QTableView, QListView {{
        background: {c['bg']}; border: 0; outline: 0;
    }}
    QListWidget::item {{ border: 0; padding: 7px 9px; border-radius: 8px; margin: 1px 2px; }}
    QListWidget::item:hover {{ background: {c['line_soft']}; }}
    QListWidget::item:selected {{ background: {soft}; color: {c['text']}; }}
    QTreeWidget::item {{ border: 0; padding: 0; }}
    QTreeWidget::item:selected {{ background: {soft}; color: {c['text']}; }}

    /* ----- barres de défilement ----- */
    QScrollBar:vertical {{ background: transparent; width: 11px; margin: 3px; }}
    QScrollBar::handle:vertical {{
        background: {c['line']}; border-radius: 4px; min-height: 30px; margin: 0 2px;
    }}
    QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 3px; }}
    QScrollBar::handle:horizontal {{
        background: {c['line']}; border-radius: 4px; min-width: 30px; margin: 2px 0;
    }}
    QScrollBar::handle:hover {{ background: {c['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* ----- menus, info-bulles ----- */
    QMenu {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: 10px; padding: 6px; }}
    QMenu::item {{ padding: 7px 18px; border-radius: 7px; }}
    QMenu::item:selected {{ background: {soft}; }}
    QMenu::separator {{ height: 1px; background: {c['line']}; margin: 5px 8px; }}
    QToolTip {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: 6px; padding: 6px 8px;
    }}
    """
