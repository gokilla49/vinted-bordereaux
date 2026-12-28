"""Thème de l'interface native : palette Vinted affirmée (clair/sombre), tokens et icônes.

Un seul endroit pour les couleurs, les rayons, les espacements et les icônes : les écrans
n'écrivent jamais une couleur en dur. Les icônes sont dessinées par code (QPainter) et mises
en cache en PNG dans `data/cache/icones/` selon la palette.
"""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPalette, QPen,
                           QPixmap, QPolygonF)
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect

# ----- tokens de forme -----
RADIUS = 14          # cartes, panneaux
RADIUS_CTRL = 11     # boutons, champs, listes déroulantes
SPACE = 12

# Palette « Vinted affirmé » : teal #007782, aqua #00BFAE, ambre #FFB000, corail, fond de page
# légèrement teinté pour détacher les cartes blanches. Thème sombre : pétrole/anthracite + aqua.
LIGHT = {
    "bg": "#eef5f5", "card": "#ffffff", "text": "#0e2226", "muted": "#42565a",
    "line": "#dbe7e8", "line_soft": "#eaf2f2",
    "accent": "#007782", "accent_ink": "#ffffff",
    "accent2": "#00bfae", "accent2_ink": "#00312f",
    "highlight": "#ffb000", "highlight_ink": "#3a2800",
    "ok": "#1e9e6a", "ok_bg": "#dff5ec",
    "warn": "#a86500", "warn_bg": "#fff1cf",
    "bad": "#d9434f", "bad_bg": "#fde8ea",
    "urgent": "#e59a17", "send": "#008a96", "transit": "#00a89c",
    "livred": "#2f86c4", "done": "#1e9e6a", "cancel": "#93a2a5",
    # Style « Éditorial » : neutres ardoise + un seul accent teal Vinted (G1 retenu)
    "chart_ca": "#6e8b99", "chart_profit": "#007782", "chart_cost": "#2f4858",
    "chart_cost2": "#6e8b99", "chart_other": "#b7cdd2",
    "sidebar": "#006b75", "sidebar_top": "#00808c", "sidebar_soft": "#127c87",
    "sidebar_ink": "#ffffff", "sidebar_muted": "#e3f5f6",
}
DARK = {
    "bg": "#0f1a1c", "card": "#162528", "text": "#f0f7f7", "muted": "#abc2c4",
    "line": "#263a3e", "line_soft": "#1c2f33",
    "accent": "#3fc5d0", "accent_ink": "#04252a",
    "accent2": "#42d6c2", "accent2_ink": "#032a26",
    "highlight": "#ffc24a", "highlight_ink": "#33240a",
    "ok": "#5fd0a8", "ok_bg": "#12332a",
    "warn": "#f2c05a", "warn_bg": "#332b16",
    "bad": "#f28a93", "bad_bg": "#3a1f24",
    "urgent": "#f0b24a", "send": "#4fc5d0", "transit": "#52d3c4",
    "livred": "#6fa8d6", "done": "#5fd0a8", "cancel": "#8ea4a7",
    "chart_ca": "#8fa9b8", "chart_profit": "#3fc5d0", "chart_cost": "#5f8194",
    "chart_cost2": "#8fa9b8", "chart_other": "#c2d4da",
    "sidebar": "#0f2629", "sidebar_top": "#133034", "sidebar_soft": "#17383c",
    "sidebar_ink": "#f0f7f7", "sidebar_muted": "#b9d2d4",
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
    """Segoe UI Variable si présent, sinon Segoe UI : 11 pt (≈ 15 px) pour la lisibilité."""
    font = QFont("Segoe UI Variable Text")
    if not font.exactMatch():
        font = QFont("Segoe UI")
    font.setPointSizeF(11.0)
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
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors["muted"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(colors["card"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(colors["accent"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(colors["accent_ink"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["card"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text"]))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(colors))
    return colors


def add_shadow(widget, blur=30, dy=6, alpha=None):
    """Ombre douce sous une carte (QGraphicsDropShadowEffect). alpha dépend du thème."""
    if alpha is None:
        alpha = 90 if QColor(palette()["bg"]).lightness() < 128 else 34
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    effect.setColor(QColor(8, 40, 44, alpha))
    widget.setGraphicsEffect(effect)
    return effect


# ---------- icônes dessinées (mises en cache PNG dans data/cache/icones/) ----------
def _mix(color_a, color_b, ratio):
    """Mélange deux couleurs (ratio 0 → color_a, 1 → color_b)."""
    a, b = QColor(color_a), QColor(color_b)
    blend = lambda x, y: int(round(x + (y - x) * ratio))  # noqa: E731
    return QColor(blend(a.red(), b.red()), blend(a.green(), b.green()), blend(a.blue(), b.blue())).name()


def _draw_icon(painter, name, size, color):
    """Dessine une icône au trait (coordonnées normalisées 0..1) dans un carré `size` px."""
    s = float(size)
    color = QColor(color)
    pen = QPen(color)
    pen.setWidthF(max(1.3, s * 0.085))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def pt(x, y):
        return QPointF(x * s, y * s)

    def poly(points, closed=False):
        pts = [pt(x, y) for x, y in points]
        if closed:
            pts.append(pts[0])
        painter.drawPolyline(QPolygonF(pts))

    def line(x1, y1, x2, y2):
        painter.drawLine(pt(x1, y1), pt(x2, y2))

    def circle(cx, cy, r):
        painter.drawEllipse(pt(cx, cy), r * s, r * s)

    def rect(x, y, w, h, r=0.07):
        painter.drawRoundedRect(QRectF(x * s, y * s, w * s, h * s), r * s, r * s)

    def arc(cx, cy, r, a0, a1, steps=20):
        pts = []
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append(QPointF((cx + r * math.cos(a)) * s, (cy - r * math.sin(a)) * s))
        painter.drawPolyline(QPolygonF(pts))
        return pts

    def head(p_from, p_to, length=0.11, spread=0.62):
        ang = math.atan2(p_to.y() - p_from.y(), p_to.x() - p_from.x())
        for da in (-spread, spread):
            painter.drawLine(p_to, QPointF(p_to.x() + length * s * math.cos(ang + da),
                                           p_to.y() + length * s * math.sin(ang + da)))

    if name == "chevron-down":
        poly([(0.24, 0.38), (0.5, 0.64), (0.76, 0.38)])
    elif name == "chevron-up":
        poly([(0.24, 0.62), (0.5, 0.36), (0.76, 0.62)])
    elif name == "chevron-left":
        poly([(0.62, 0.24), (0.36, 0.5), (0.62, 0.76)])
    elif name == "chevron-right":
        poly([(0.38, 0.24), (0.64, 0.5), (0.38, 0.76)])
    elif name == "check":
        poly([(0.2, 0.52), (0.42, 0.74), (0.8, 0.28)])
    elif name == "close":
        line(0.24, 0.24, 0.76, 0.76)
        line(0.76, 0.24, 0.24, 0.76)
    elif name == "search":
        circle(0.44, 0.44, 0.26)
        line(0.64, 0.64, 0.83, 0.83)
    elif name == "plus":
        line(0.5, 0.22, 0.5, 0.78)
        line(0.22, 0.5, 0.78, 0.5)
    elif name == "refresh":
        a = arc(0.5, 0.5, 0.3, 30, 170)
        head(a[-2], a[-1])
        b = arc(0.5, 0.5, 0.3, 210, 350)
        head(b[-2], b[-1])
    elif name == "settings":
        circle(0.5, 0.5, 0.16)
        for k in range(8):
            ang = math.radians(k * 45)
            line(0.5 + 0.27 * math.cos(ang), 0.5 + 0.27 * math.sin(ang),
                 0.5 + 0.4 * math.cos(ang), 0.5 + 0.4 * math.sin(ang))
    elif name == "upload":
        poly([(0.2, 0.62), (0.2, 0.82), (0.8, 0.82), (0.8, 0.62)])
        line(0.5, 0.7, 0.5, 0.22)
        poly([(0.34, 0.38), (0.5, 0.22), (0.66, 0.38)])
    elif name == "shield-check":
        poly([(0.5, 0.13), (0.8, 0.24), (0.8, 0.5), (0.5, 0.87), (0.2, 0.5), (0.2, 0.24)], closed=True)
        poly([(0.36, 0.5), (0.47, 0.61), (0.67, 0.39)])
    elif name == "copy":
        rect(0.34, 0.36, 0.46, 0.5)
        poly([(0.26, 0.62), (0.18, 0.62), (0.18, 0.16), (0.62, 0.16), (0.62, 0.26)])
    elif name == "external":
        poly([(0.18, 0.34), (0.18, 0.82), (0.66, 0.82), (0.66, 0.66)])
        line(0.42, 0.58, 0.82, 0.18)
        poly([(0.58, 0.18), (0.82, 0.18), (0.82, 0.42)])
    elif name == "layers":
        poly([(0.5, 0.15), (0.85, 0.37), (0.5, 0.59), (0.15, 0.37)], closed=True)
        poly([(0.15, 0.58), (0.5, 0.8), (0.85, 0.58)])
    elif name == "printer":
        poly([(0.28, 0.36), (0.28, 0.16), (0.72, 0.16), (0.72, 0.36)])
        rect(0.14, 0.36, 0.72, 0.32)
        poly([(0.3, 0.68), (0.3, 0.84), (0.7, 0.84), (0.7, 0.68)])
        circle(0.7, 0.46, 0.028)
    elif name == "truck":
        rect(0.12, 0.34, 0.5, 0.36, 0.05)
        poly([(0.62, 0.44), (0.78, 0.44), (0.88, 0.56), (0.88, 0.7), (0.62, 0.7)])
        circle(0.31, 0.77, 0.075)
        circle(0.74, 0.77, 0.075)
    elif name == "trash":
        line(0.2, 0.3, 0.8, 0.3)
        poly([(0.4, 0.3), (0.42, 0.17), (0.58, 0.17), (0.6, 0.3)])
        poly([(0.28, 0.3), (0.32, 0.85), (0.68, 0.85), (0.72, 0.3)])
        line(0.43, 0.44, 0.45, 0.72)
        line(0.57, 0.44, 0.55, 0.72)
    elif name == "calendar":
        rect(0.16, 0.27, 0.68, 0.57)
        line(0.34, 0.16, 0.34, 0.34)
        line(0.66, 0.16, 0.66, 0.34)
        line(0.16, 0.45, 0.84, 0.45)
    elif name == "tag":
        poly([(0.16, 0.46), (0.46, 0.16), (0.84, 0.16), (0.84, 0.54), (0.54, 0.84)], closed=True)
        circle(0.64, 0.36, 0.055)
    elif name == "chart":
        line(0.26, 0.78, 0.26, 0.5)
        line(0.5, 0.78, 0.5, 0.28)
        line(0.74, 0.78, 0.74, 0.42)
        line(0.14, 0.82, 0.86, 0.82)
    elif name == "trend":
        poly([(0.15, 0.68), (0.4, 0.45), (0.56, 0.6), (0.84, 0.3)])
        poly([(0.66, 0.3), (0.84, 0.3), (0.84, 0.48)])
    elif name == "wallet":
        rect(0.14, 0.3, 0.72, 0.5)
        poly([(0.14, 0.3), (0.7, 0.2), (0.7, 0.3)])
        circle(0.68, 0.55, 0.06)
    elif name == "cart":
        poly([(0.18, 0.34), (0.82, 0.34), (0.74, 0.82), (0.26, 0.82)], closed=True)
        poly([(0.36, 0.34), (0.38, 0.22), (0.62, 0.22), (0.64, 0.34)])
    elif name == "clock":
        circle(0.5, 0.5, 0.34)
        poly([(0.5, 0.31), (0.5, 0.5), (0.64, 0.58)])
    elif name == "percent":
        line(0.24, 0.76, 0.76, 0.24)
        circle(0.32, 0.32, 0.075)
        circle(0.68, 0.68, 0.075)
    elif name == "ban":
        circle(0.5, 0.5, 0.34)
        line(0.26, 0.26, 0.74, 0.74)
    elif name == "inbox":
        poly([(0.15, 0.58), (0.15, 0.83), (0.85, 0.83), (0.85, 0.58)])
        poly([(0.15, 0.58), (0.32, 0.28), (0.68, 0.28), (0.85, 0.58)])
        line(0.36, 0.6, 0.64, 0.6)
    elif name == "user":
        circle(0.5, 0.32, 0.15)
        arc(0.5, 0.62, 0.28, 180, 360)
    elif name == "more":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for cx in (0.24, 0.5, 0.76):
            painter.drawEllipse(pt(cx, 0.5), 0.068 * s, 0.068 * s)
    elif name == "list":
        for y in (0.28, 0.5, 0.72):
            line(0.36, y, 0.84, y)
            circle(0.17, y, 0.035)
    elif name in ("euro", "euro-sign"):
        # glyphe € dessiné en texte (net et simple)
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(int(s * 0.62))
        painter.setFont(font)
        painter.setPen(QPen(color))
        painter.drawText(QRectF(0, 0, s, s), int(Qt.AlignmentFlag.AlignCenter), "€")
    else:  # icône inconnue : petit disque
        circle(0.5, 0.5, 0.3)


_ICON_MEMORY = {}


def icon_pixmap(name, color=None, size=20, dark=None):
    """QPixmap d'une icône dessinée (cache mémoire + fichier PNG 2x dans data/cache/icones/)."""
    c = palette(dark)
    color = (color or c["text"]).lstrip("#")
    key = (name, color, int(size))
    if key in _ICON_MEMORY:
        return _ICON_MEMORY[key]
    pix = QPixmap(int(size) * 2, int(size) * 2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(2, 2)
    _draw_icon(p, name, size, "#" + color)
    p.end()
    pix.setDevicePixelRatio(2.0)
    _ICON_MEMORY[key] = pix
    return pix


def icon(name, color=None, size=20, dark=None):
    """QIcon prêt à l'emploi (boutons, menus, barre latérale)."""
    return QIcon(icon_pixmap(name, color=color, size=size, dark=dark))


def _write_icon(folder, name, color, size):
    """Génère un PNG exact (pour les sous-contrôles QSS : chevrons, coche)."""
    path = folder / f"{name}-{color.lstrip('#')}.png"
    if path.exists():
        return path.as_posix()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        img = QImage(size, size, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _draw_icon(painter, name, size, color)
        painter.end()
        img.save(str(path), "PNG")
        return path.as_posix()
    except Exception:
        return ""


def _icons(c):
    from vinted.storage import DATA

    folder = DATA / "cache" / "icones"
    return {
        "chevron_down": _write_icon(folder, "chevron-down", c["muted"], 14),
        "chevron_up": _write_icon(folder, "chevron-up", c["muted"], 14),
        "check": _write_icon(folder, "check", c["accent_ink"], 16),
    }


def stylesheet(c):
    """QSS global v2 : cartes arrondies, boutons dégradés, champs et listes modernes."""
    dark = QColor(c["bg"]).lightness() < 128
    accent = c["accent"]
    accent_fg = c["accent_ink"]
    lighten_target = "#ffffff" if dark else "#000000"
    accent_hover = _mix(accent, lighten_target, 0.14)
    accent_pressed = _mix(accent, lighten_target, 0.24)
    accent_top = _mix(accent, "#ffffff", 0.12 if not dark else 0.18)
    hover_bg = _mix(c["card"], accent, 0.10)
    pressed_bg = _mix(c["card"], accent, 0.18)
    soft = _mix(c["card"], accent, 0.12)
    field_hover = c["cancel"]
    radius = RADIUS
    ctrl = RADIUS_CTRL
    icons = _icons(c)

    def img(key):
        return f'image: url("{icons[key]}");' if icons.get(key) else ""

    return f"""
    QWidget {{ background: {c['bg']}; color: {c['text']}; }}
    QLabel {{ background: transparent; }}
    QLabel#muted, QLabel.muted {{ color: {c['muted']}; }}
    QLabel#thumb {{ background: {c['line_soft']}; border-radius: 8px; }}
    QFrame#card {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: {radius}px; }}
    QFrame#header {{ background: {c['card']}; border-bottom: 1px solid {c['line']}; }}
    QFrame#panel {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: {radius}px; }}
    QFrame#badge-soft {{ background: {soft}; border-radius: 9px; }}

    /* ----- barre latérale (navigation) ----- */
    QFrame#sidebar {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c['sidebar_top']}, stop:1 {c['sidebar']});
        border: 0;
    }}
    QLabel#side-brand {{ color: {c['sidebar_ink']}; font-size: 20px; font-weight: 800; }}
    QLabel#side-sub {{ color: {c['sidebar_muted']}; font-size: 12px; font-weight: 500; }}
    QPushButton#nav {{
        background: transparent; color: {c['sidebar_muted']}; border: 0; border-radius: 11px;
        padding: 10px 12px; text-align: left; font-weight: 600; font-size: 14px;
    }}
    QPushButton#nav:hover {{ background: {c['sidebar_soft']}; color: {c['sidebar_ink']}; }}
    QPushButton#nav:checked {{ background: {c['card']}; color: {c['accent']}; }}
    QPushButton#nav:disabled {{ color: {c['sidebar_muted']}; }}
    QPushButton#nav {{ font-size: 14px; }}
    QPushButton#nav[collapsed="true"] {{ padding: 10px; text-align: center; }}

    /* ----- barre supérieure de contenu ----- */
    QFrame#topbar {{ background: transparent; border: 0; }}
    QLabel#page-title {{ font-size: 21px; font-weight: 800; color: {c['text']}; background: transparent; }}
    QLabel#page-sub {{ font-size: 12px; color: {c['muted']}; background: transparent; }}
    QPushButton#iconbtn {{ padding: 8px 11px; }}
    QPushButton::menu-indicator {{ image: none; width: 0px; }}

    /* ----- boutons ----- */
    QPushButton {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: {ctrl}px; padding: 8px 14px; min-height: 19px; font-weight: 500;
    }}
    QPushButton:hover {{ background: {hover_bg}; border-color: {accent}; }}
    QPushButton:pressed {{ background: {pressed_bg}; border-color: {accent_pressed}; }}
    QPushButton:focus {{ border-color: {accent}; }}
    QPushButton:disabled {{ color: {c['muted']}; background: {c['line_soft']}; border-color: {c['line']}; }}
    QPushButton#primary {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_top}, stop:1 {accent});
        color: {accent_fg}; border: 1px solid {accent}; font-weight: 600;
    }}
    QPushButton#primary:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
    QPushButton#primary:pressed {{ background: {accent_pressed}; border-color: {accent_pressed}; }}
    QPushButton#primary:disabled {{
        background: {c['line_soft']}; color: {c['muted']}; border-color: {c['line']};
    }}
    QPushButton[seg="true"] {{ border-radius: {ctrl}px; padding: 7px 13px; min-height: 18px; }}
    QPushButton[seg="true"]:hover {{ background: {hover_bg}; border-color: {accent}; }}
    QPushButton[seg="true"]:checked {{
        background: {accent}; color: {accent_fg}; border-color: {accent}; font-weight: 600;
    }}
    QPushButton[seg="true"]:checked:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
    QPushButton[seg="true"]:checked:pressed {{ background: {accent_pressed}; border-color: {accent_pressed}; }}

    /* ----- champs, listes déroulantes, compteurs ----- */
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
        background: {c['card']}; color: {c['text']}; border: 1px solid {c['line']};
        border-radius: {ctrl}px; padding: 8px 12px; min-height: 19px;
        selection-background-color: {accent}; selection-color: {accent_fg};
    }}
    QLineEdit#search {{ padding-left: 34px; }}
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
        background: {soft}; border-top-right-radius: {ctrl - 1}px; border-bottom-right-radius: {ctrl - 1}px;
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
    QListWidget#accountList {{ background: transparent; }}
    QListWidget#accountList::item {{
        background: {c['card']}; border: 1px solid {c['line']}; border-radius: 10px;
        padding: 7px 10px; margin: 3px 0;
    }}
    QListWidget#accountList::item:hover {{ border-color: {accent}; background: {c['card']}; }}
    QListWidget#accountList::item:selected {{ background: {soft}; border: 1px solid {accent}; color: {c['text']}; }}
    QPlainTextEdit#events {{
        background: {c['bg']}; border: 1px solid {c['line_soft']}; border-radius: 8px;
        padding: 8px; color: {c['text']};
    }}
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
