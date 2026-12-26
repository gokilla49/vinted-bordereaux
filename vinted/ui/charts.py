"""Graphiques natifs (QPainter) pour la page Ventes & bénéfices.

Remplace Chart.js de l'ancienne interface web : barres groupées, courbes cumulées et
anneau « où va l'argent ? », sans aucune dépendance supplémentaire.
"""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from vinted.ui import theme


def nice_max(value):
    """Borne haute « ronde » de l'axe Y (1, 2, 2.5, 5 × 10^n)."""
    if value <= 0:
        return 1.0
    exp = math.floor(math.log10(value))
    base = 10 ** exp
    for m in (1, 2, 2.5, 5, 10):
        if value <= m * base:
            return m * base
    return 10 * base


class _Base(QWidget):
    def __init__(self, parent=None, min_height=220):
        super().__init__(parent)
        self.setMinimumHeight(min_height)
        self.colors = theme.palette()
        self.empty_text = "Pas encore de données."

    def _frame(self, p):
        c = self.colors
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(c["card"]))
        return c

    def _empty(self, p, c):
        p.setPen(QPen(QColor(c["muted"])))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.empty_text)

    def _fonts(self, p):
        base = self.font()
        small = type(base)(base)
        small.setPointSizeF(max(7.5, base.pointSizeF() * 0.8))
        p.setFont(small)
        return small, QFontMetrics(small)


def _draw_legend(p, c, fm, series):
    lx = 64.0
    for name, _values, col in series:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.get(col, col)))
        p.drawRoundedRect(QRectF(lx, 8, 10, 10), 2, 2)
        p.setPen(QPen(QColor(c["muted"])))
        p.drawText(QPointF(lx + 14, 17), name)
        lx += 14 + fm.horizontalAdvance(name) + 16


def _x_labels(p, c, fm, labels, ml, group, mt, h):
    n = len(labels)
    w = group * n
    step = max(1, int(math.ceil(n / max(1.0, w / 56.0))))
    p.setPen(QPen(QColor(c["muted"])))
    for gi in range(0, n, step):
        cx = ml + (gi + 0.5) * group
        txt = fm.elidedText(str(labels[gi]), Qt.TextElideMode.ElideRight, 58)
        p.drawText(QRectF(cx - 32, mt + h + 6, 64, 16), Qt.AlignmentFlag.AlignHCenter, txt)


class BarChart(_Base):
    """Barres verticales, une ou plusieurs séries par étiquette."""

    def __init__(self, fmt=None, parent=None):
        super().__init__(parent)
        self.labels = []
        self.series = []  # [(nom, valeurs, couleur)]
        self.fmt = fmt or (lambda v: f"{v:.0f}")

    def set_data(self, labels, series):
        self.labels = list(labels)
        self.series = [(name, list(values), col) for name, values, col in series]
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        c = self._frame(p)
        if not self.labels or not self.series:
            self._empty(p, c)
            p.end()
            return
        n = len(self.labels)
        peak = nice_max(max((v for _, values, _ in self.series for v in values), default=0))
        legend = len(self.series) > 1
        ml, mr, mt, mb = 64, 12, 26 if legend else 12, 30
        w, h = self.width() - ml - mr, self.height() - mt - mb
        if w < 20 or h < 20:
            p.end()
            return
        _small, fm = self._fonts(p)
        if legend:
            _draw_legend(p, c, fm, self.series)
        for i in range(5):
            y = mt + h - h * i / 4
            p.setPen(QPen(QColor(c["line_soft"]), 1))
            p.drawLine(QPointF(ml, y), QPointF(ml + w, y))
            p.setPen(QPen(QColor(c["muted"])))
            p.drawText(QRectF(0, y - 9, ml - 8, 18),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       self.fmt(peak * i / 4))
        group = w / n
        bar_w = max(2.0, min(18.0, group / (len(self.series) + 0.6)))
        gap = 2.0
        for gi in range(n):
            gx = ml + gi * group
            total = bar_w * len(self.series) + gap * (len(self.series) - 1)
            x0 = gx + (group - total) / 2
            for si, (_name, values, col) in enumerate(self.series):
                v = values[gi] if gi < len(values) else 0
                bh = h * max(0.0, float(v)) / peak
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c.get(col, col)))
                p.drawRoundedRect(QRectF(x0 + si * (bar_w + gap), mt + h - bh, bar_w, max(1.0, bh)), 3, 3)
        _x_labels(p, c, fm, self.labels, ml, group, mt, h)
        p.end()


class LineChart(_Base):
    """Courbes (valeurs déjà cumulées par l'appelant)."""

    def __init__(self, fmt=None, parent=None):
        super().__init__(parent)
        self.labels = []
        self.series = []
        self.fmt = fmt or (lambda v: f"{v:.0f}")

    def set_data(self, labels, series):
        self.labels = list(labels)
        self.series = [(name, list(values), col) for name, values, col in series]
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        c = self._frame(p)
        if not self.labels or not self.series:
            self._empty(p, c)
            p.end()
            return
        n = len(self.labels)
        peak = nice_max(max((v for _, values, _ in self.series for v in values), default=0))
        legend = len(self.series) > 1
        ml, mr, mt, mb = 64, 12, 26 if legend else 12, 30
        w, h = self.width() - ml - mr, self.height() - mt - mb
        if w < 20 or h < 20:
            p.end()
            return
        _small, fm = self._fonts(p)
        if legend:
            _draw_legend(p, c, fm, self.series)
        for i in range(5):
            y = mt + h - h * i / 4
            p.setPen(QPen(QColor(c["line_soft"]), 1))
            p.drawLine(QPointF(ml, y), QPointF(ml + w, y))
            p.setPen(QPen(QColor(c["muted"])))
            p.drawText(QRectF(0, y - 9, ml - 8, 18),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       self.fmt(peak * i / 4))
        group = w / n
        for _name, values, col in self.series:
            pen = QPen(QColor(c.get(col, col)))
            pen.setWidthF(2.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            points = []
            for gi, v in enumerate(values[:n]):
                x = ml + (gi + 0.5) * group
                y = mt + h - h * max(0.0, float(v)) / peak
                points.append((x, y))
                if gi == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.drawPath(path)
            if len(points) == 1:
                p.setBrush(QColor(c.get(col, col)))
                p.drawEllipse(QPointF(*points[0]), 3.5, 3.5)
        _x_labels(p, c, fm, self.labels, ml, group, mt, h)
        p.end()


class DonutChart(_Base):
    """Anneau « où va l'argent ? » : parts colorées + légende (libellé et montant)."""

    def __init__(self, fmt=None, parent=None):
        super().__init__(parent)
        self.parts = []  # [(libellé, valeur, couleur)]
        self.fmt = fmt or (lambda v: f"{v:.2f}")

    def set_data(self, parts):
        self.parts = [(label, float(value or 0), col) for label, value, col in parts]
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        c = self._frame(p)
        parts = [(label, value, col) for label, value, col in self.parts if value > 0]
        total = sum(value for _, value, _ in parts)
        if total <= 0:
            self._empty(p, c)
            p.end()
            return
        h = self.height()
        size = min(h - 20, self.width() * 0.42)
        if size < 20:
            p.end()
            return
        rect = QRectF(14, (h - size) / 2, size, size)
        start = 90 * 16
        gap_pen = QPen(QColor(c["card"]))
        gap_pen.setWidthF(3.0)
        for _label, value, col in parts:
            span = int(round(360 * 16 * value / total))
            base = QColor(c.get(col, col))
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0, base.lighter(112))
            grad.setColorAt(1, base)
            if len(parts) > 1:
                p.setPen(gap_pen)  # fin filet de séparation entre les parts
            else:
                p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(grad))
            p.drawPie(rect, start, -span)
            start -= span
        inner = rect.adjusted(size * 0.22, size * 0.22, -size * 0.22, -size * 0.22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["card"]))
        p.drawEllipse(inner)

        # total au centre de l'anneau (masqué si le trou est trop petit pour le texte)
        base_font = self.font()
        _small, fm = self._fonts(p)
        p.setPen(QPen(QColor(c["muted"])))
        p.drawText(QRectF(inner.left(), inner.top() + inner.height() * 0.24, inner.width(), inner.height() * 0.22),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), "Total")
        bold = QFont(base_font)
        bold.setBold(True)
        bold.setPointSizeF(base_font.pointSizeF() + 0.5)
        total_txt = self.fmt(total)
        if QFontMetrics(bold).horizontalAdvance(total_txt) <= inner.width() * 0.9:
            p.setFont(bold)
            p.setPen(QPen(QColor(c["text"])))
            p.drawText(QRectF(inner.left(), inner.top() + inner.height() * 0.45, inner.width(), inner.height() * 0.30),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), total_txt)

        p.setFont(_small)
        line_h = fm.height() + 2
        step = line_h * 2 + 8
        lx = rect.right() + 20
        y = max(6.0, (h - step * len(parts)) / 2)
        for label, value, col in parts:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.get(col, col)))
            p.drawRoundedRect(QRectF(lx, y + 3, 10, 10), 2, 2)
            p.setPen(QPen(QColor(c["text"])))
            p.drawText(QPointF(lx + 16, y + 12), str(label))
            p.setPen(QPen(QColor(c["muted"])))
            p.drawText(QPointF(lx + 16, y + 12 + line_h), self.fmt(value))
            y += step
        p.end()
