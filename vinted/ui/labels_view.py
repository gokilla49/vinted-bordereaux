"""Liste des bordereaux en natif : catégories, groupes par article, recherche, tri et actions.

Vue virtualisée (`QListView` + délégué de peinture) : seules les lignes visibles sont dessinées,
la recherche, le tri et le filtre restent instantanés même avec des milliers de bordereaux.
Chaque ligne garde ses actions (ouvrir, suivi, marquer envoyé, supprimer) et les groupes d'un
même article proposent « Fusionner le groupe ».
"""
import email.utils
import math
from datetime import datetime
from html import escape as _esc

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QPointF, QRect, QRectF, QSize, Qt,
                            QTimer, QUrl)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPalette, QPen,
                           QPolygonF, QTextDocument)
from PySide6.QtWidgets import QAbstractItemView, QFrame, QListView, QStyledItemDelegate

from vinted import sales
from vinted.parsing import norm_key
from vinted.storage import PDFS
from vinted.ui import actions, theme
from vinted.ui.photos import photo_cache, rounded_pixmap
from vinted.ui.tracking_dialog import TrackingDialog


def _sort_key(name):
    keys = {
        "urgence": lambda r: r.get("deadline") or "9999",
        "recent": lambda r: -_ts(r.get("mail_date")),
        "ancien": lambda r: _ts(r.get("mail_date")),
        "article": lambda r: norm_key(r.get("article") or ""),
        "transporteur": lambda r: norm_key(r.get("carrier_label") or ""),
        "montant": lambda r: -(float(r.get("amount") or 0)),
    }
    return keys.get(name, keys["urgence"])


def _ts(value):
    """Horodatage approximatif depuis une date RFC ou ISO (0 si inconnue)."""
    if not value:
        return 0
    try:
        if "," in value:  # « Mon, 30 Nov 2026 21:27:41 +0000 »
            return email.utils.parsedate_to_datetime(value).timestamp()
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0


def _day(value):
    """Date ISO → « jj/mm/aaaa » (comme l'ancienne interface), texte brut sinon."""
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)[:10]


# ---------- contenus HTML d'une ligne (fonctions pures, testables) ----------
def _track_html(row, c):
    """Ligne « N° suivi … · transporteur · transaction · poids » (n° cliquable si URL)."""
    if not row.get("tracking"):
        return f'<span style="color:{c["muted"]}">pas de n° de suivi</span>'
    num = _esc(str(row["tracking"]))
    url = row.get("tracking_url")
    if url:
        num_html = (f'<a href="{_esc(str(url), quote=True)}" style="color:{c["accent"]}; '
                    f'text-decoration:none;">{num}</a>')
    else:
        num_html = f'<b style="color:{c["text"]}">{num}</b>'
    bits = [f"N° suivi {num_html}"]
    carrier = row.get("carrier")
    if carrier and carrier != "inconnu":
        bits.append(_esc(str(row.get("carrier_label") or "")))
    if row.get("transaction"):
        bits.append("transaction " + _esc(str(row["transaction"])))
    if row.get("weight"):
        bits.append(_esc(str(row["weight"])))
    return f'<span style="color:{c["muted"]}">{" · ".join(bits)}</span>'


def _chip(row, now, c):
    """Chip « expiré » / « bientôt » : mêmes règles que l'ancienne interface web."""
    cat, src = row.get("category"), row.get("sent_source")
    if (src and src != "delai") or cat in (sales.LAB_FINISHED, sales.LAB_CANCELLED):
        return ""
    deadline = row.get("deadline")
    if not deadline:
        return ""
    try:
        hours = (datetime.fromisoformat(deadline) - now).total_seconds() / 3600
    except (TypeError, ValueError):
        return ""
    if hours < 0:
        return (f'<span style="background-color:{c["bad_bg"]}; color:{c["bad"]}; font-weight:600;">'
                f'&nbsp;expiré&nbsp;</span>')
    if hours < 48:
        return (f'<span style="background-color:{c["warn_bg"]}; color:{c["warn"]}; font-weight:600;">'
                f'&nbsp;bientôt&nbsp;</span>')
    return ""


def _sent_html(row, c):
    """Ce qui a fait passer le bordereau plus loin : toi, le transporteur, l'échéance."""
    cat, src = row.get("category"), row.get("sent_source")

    def tag(text, col, bg):
        return (f'<span style="background-color:{c[bg]}; color:{c[col]}; '
                f'font-weight:600;">&nbsp;{text}&nbsp;</span>')

    if cat == sales.LAB_FINISHED:
        return f"finalisée le {_day(row.get('since'))}" if row.get("since") else ""
    if src == "manuel":
        return f'{tag("envoyé", "ok", "ok_bg")} marqué à la main le {_day(row.get("sent_at"))}'
    if src == "suivi":
        when = f" le {_day(row.get('sent_at'))}" if row.get("sent_at") else ""
        return f'{tag("envoyé", "ok", "ok_bg")} {_esc(str(row.get("tracking_state_label") or "suivi"))}{when}'
    if src == "delai":
        return f'{tag("envoyé", "warn", "warn_bg")} échéance dépassée le {_day(row.get("sent_at"))}'
    track = row.get("tracking_state") or {}
    if track.get("state"):
        date = f" ({_day(track.get('date'))})" if track.get("date") else ""
        label = row.get("tracking_state_label") or track.get("state")
        return f"suivi : {_esc(str(label))}{date}"
    return ""


def _detail_html(row, c, now):
    """Seconde ligne riche : échéance + chip + preuve d'envoi (couleur de texte par défaut)."""
    parts = []
    if row.get("deadline_raw"):
        when = f'<b style="color:{c["text"]}">{_esc(str(row["deadline_raw"]))}</b>'
        if row.get("category") == sales.LAB_TO_SEND:
            parts.append(f"à envoyer avant le {when}")
        else:
            parts.append(f"échéance d'envoi : {when}")
    chip = _chip(row, now, c)
    if chip:
        parts.append(chip)
    sent = _sent_html(row, c)
    if sent:
        parts.append(sent)
    if not parts:
        return ""
    return f'<span style="color:{c["text"]}">' + " · ".join(parts) + "</span>"


# ---------- documents riches (texte multi-style) ----------
def _make_doc(html, width, font):
    doc = QTextDocument()
    doc.setDefaultFont(font)
    doc.setDocumentMargin(0)
    doc.setHtml(html)
    doc.setTextWidth(max(40, int(width)))
    return doc


def _doc_height(html, width, font):
    if not html:
        return 0
    return int(math.ceil(_make_doc(html, width, font).size().height())) + 1


def _doc_paint(painter, html, rect, font):
    if not html or rect.height() <= 0:
        return
    doc = _make_doc(html, rect.width(), font)
    painter.save()
    painter.translate(rect.topLeft())
    doc.drawContents(painter)
    painter.restore()


# ---------- modèle plat (catégorie → groupe → ligne) ----------
class _LabelsModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.items)):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self.items[index.row()]
        return None

    def reset_items(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()


# ---------- peinture et détection des clics ----------
class LabelDelegate(QStyledItemDelegate):
    """Peinture et hit-test des lignes : mode large (1 ligne) ou carte 2 étages (étroit)."""

    WIDE_MIN = 760       # au-dessus : texte à gauche, boutons à droite sur une ligne
    ICON_ONLY_MIN = 520  # en dessous : boutons en icônes seules dans la rangée du bas
    BTN_H = 30

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.colors = theme.palette()
        self.hover = None

    # ----- polices -----
    @staticmethod
    def _small(base):
        f = QFont(base)
        f.setPointSizeF(max(8.0, base.pointSizeF() * 0.87))
        return f

    @staticmethod
    def _bold(base, delta=0.0):
        f = QFont(base)
        f.setBold(True)
        if delta:
            f.setPointSizeF(f.pointSizeF() + delta)
        return f

    # ----- boutons d'action -----
    @staticmethod
    def _button_specs(row):
        specs = [("open", "Ouvrir"), ("tracking", "Suivi")]
        if row.get("category") != sales.LAB_FINISHED:
            specs.append(("sent", "Annuler l'envoi" if row.get("manual_sent_at") else "Marquer envoyé"))
        specs.append(("delete", ""))
        return specs

    @staticmethod
    def _action_icon(row, action):
        if action == "open":
            return "external"
        if action == "tracking":
            return "truck"
        if action == "sent":
            return "close" if row.get("manual_sent_at") else "check"
        return "trash"

    @staticmethod
    def _action_text(row, action):
        if action == "open":
            return "Ouvrir"
        if action == "tracking":
            return "Suivi"
        if action == "sent":
            return "Annuler l'envoi" if row.get("manual_sent_at") else "Marquer envoyé"
        return ""

    @staticmethod
    def _button_width(fm, text, icon_only):
        if icon_only or not text:
            return 34
        return 10 + 15 + 6 + fm.horizontalAdvance(text) + 10

    # ----- géométrie d'une ligne -----
    def _row_metrics(self, row, width, left=0, top=0):
        base = self.view.font()
        small = self._small(base)
        bold = self._bold(base)
        compact = self.view.compact
        c = self.colors
        tall = width < self.WIDE_MIN
        icon_only = width < self.ICON_ONLY_MIN
        pad_right = 12
        pad_y = 8 if compact else 10
        fm = QFontMetrics(base)
        accent_col = c[theme.CATEGORY_COLORS.get(row.get("category"), "cancel")]
        inner_left = left + 17          # place pour le liseré de catégorie (x = left+5..9)
        check = QRect(inner_left, top + pad_y + 2, 18, 18)
        text_x = inner_left + 18 + 9
        specs = self._button_specs(row)
        buttons = {}

        if not tall:
            # ----- mode large : boutons à droite sur la même ligne -----
            x = left + width - pad_right
            for action, text in reversed(specs):
                bw = self._button_width(fm, text, False)
                x -= bw
                buttons[action] = QRect(x, top + pad_y, bw, self.BTN_H)
                x -= 6
            buttons_left = x + 6
            chip = QRect()
            if self.view._multi_account and row.get("account_label"):
                txt = str(row["account_label"])
                cw = QFontMetrics(small).horizontalAdvance(txt) + 16
                chip = QRect(buttons_left - cw - 8, top + pad_y + 2, cw, 20)
            text_right = (chip.left() - 8) if not chip.isNull() else (buttons_left - 8)
            text_w = max(150, text_right - text_x)
            y = top + pad_y
            thumb = QRect()
            title = QRect()
            if compact:
                title_x, title_w = text_x, text_w
                if row.get("photo"):
                    thumb = QRect(text_x, y, 30, 30)
                    title_x = text_x + 30 + 8
                    title_w = max(80, text_w - 38)
                title = QRect(title_x, y, title_w, 30)
                y += 30 + 2
            track_html = _track_html(row, c)
            detail_html = _detail_html(row, c, self.view._now)
            track_rect = QRect(text_x, y, text_w, max(16, _doc_height(track_html, text_w, base)))
            y += track_rect.height() + 1
            detail_rect = QRect(text_x, y, text_w, _doc_height(detail_html, text_w, base))
            if detail_rect.height():
                y += detail_rect.height()
            card_h = max(y + pad_y, top + pad_y + self.BTN_H + pad_y) - top
            card = QRect(left, top, width, card_h)
            return dict(card=card, check=check, buttons=buttons, chip=chip, text_w=text_w,
                        track_rect=track_rect, track_html=track_html, detail_rect=detail_rect,
                        detail_html=detail_html, title=title, thumb=thumb, base=base, small=small,
                        bold=bold, tall=False, icon_only=False, accent=accent_col,
                        height=card_h + 6)

        # ----- mode étroit : carte sur 2 étages (texte puis rangée de boutons) -----
        chip = QRect()
        if self.view._multi_account and row.get("account_label"):
            txt = str(row["account_label"])
            cw = QFontMetrics(small).horizontalAdvance(txt) + 16
            chip = QRect(left + width - pad_right - cw, top + pad_y + 1, cw, 20)
        text_right = (chip.left() - 8) if not chip.isNull() else (left + width - pad_right)
        text_w = max(140, text_right - text_x)
        y = top + pad_y
        thumb = QRect()
        title = QRect()
        if compact:
            title_x, title_w = text_x, text_w
            if row.get("photo"):
                thumb = QRect(text_x, y, 30, 30)
                title_x = text_x + 30 + 8
                title_w = max(80, text_w - 38)
            title = QRect(title_x, y, title_w, 30)
            y += 30 + 2
        track_html = _track_html(row, c)
        detail_html = _detail_html(row, c, self.view._now)
        track_rect = QRect(text_x, y, text_w, max(16, _doc_height(track_html, text_w, base)))
        y += track_rect.height() + 1
        detail_rect = QRect(text_x, y, text_w, _doc_height(detail_html, text_w, base))
        if detail_rect.height():
            y += detail_rect.height()

        btn_top = y + 6
        x = left + width - pad_right
        for action, text in reversed(specs):
            bw = self._button_width(fm, text, icon_only)
            x -= bw
            buttons[action] = QRect(x, btn_top, bw, self.BTN_H)
            x -= 6
        card_h = (btn_top + self.BTN_H + pad_y) - top
        card = QRect(left, top, width, card_h)
        return dict(card=card, check=check, buttons=buttons, chip=chip, text_w=text_w,
                    track_rect=track_rect, track_html=track_html, detail_rect=detail_rect,
                    detail_html=detail_html, title=title, thumb=thumb, base=base, small=small,
                    bold=bold, tall=True, icon_only=icon_only, accent=accent_col,
                    height=card_h + 6)

    def _group_metrics(self, item, width, left=0, top=0):
        base = self.view.font()
        bold = self._bold(base, 0.5)
        fm = QFontMetrics(base)
        pad_x, pad_y = 12, 8
        x_right = left + width - pad_x
        merge = QRect()
        badge = QRect()
        badge_text = f"{item['count']} bordereaux"
        merge_text = "Fusionner le groupe" if width >= 600 else "Fusionner"
        if item["count"] > 1:
            bw = fm.horizontalAdvance(merge_text) + 42
            merge = QRect(x_right - bw, top + pad_y, bw, 32)
            x_right -= bw + 10
            tw = fm.horizontalAdvance(badge_text) + 18
            badge = QRect(x_right - tw, top + pad_y + 4, tw, 22)
            x_right -= tw + 8
        has_photo = bool(item.get("photo"))
        thumb = QRect(left + pad_x, top + pad_y, 48, 48) if has_photo else QRect()
        name_x = left + pad_x + (48 + 12 if has_photo else 2)
        name_w = max(80, x_right - name_x - 6)
        name_y = top + pad_y + ((48 - 26) // 2 if has_photo else 0)
        height = max(48 if has_photo else 26, 32) + pad_y * 2
        return dict(merge=merge, merge_text=merge_text, badge=badge, badge_text=badge_text,
                    thumb=thumb, name_x=name_x, name_y=name_y, name_w=name_w, height=height + 2,
                    base=base, bold=bold)

    def _category_metrics(self, item, width, left=0, top=0):
        base = self.view.font()
        small = self._small(base)
        bold = self._bold(base, 1.5)
        fm = QFontMetrics(small)
        hint = "" if self.view.compact else (item.get("hint") or "")
        pad_top = 8 if item.get("first") else 20
        line_h = 22
        hint_rect = QRect()
        hint_h = 0
        if hint:
            r = fm.boundingRect(QRect(0, 0, max(100, width - 4), 200),
                                int(Qt.TextFlag.TextWordWrap), hint)
            hint_h = r.height() + 2
            hint_rect = QRect(left + 2, top + pad_top + line_h, width - 4, hint_h)
        title_w = QFontMetrics(bold).horizontalAdvance(item.get("title") or "")
        count_w = QFontMetrics(self._bold(base)).horizontalAdvance(str(item.get("count", 0))) + 20
        count_rect = QRect(left + 13 + title_w + 9, top + pad_top, count_w, 20)
        height = pad_top + line_h + hint_h + 8
        return dict(height=height, hint_rect=hint_rect, hint=hint, pad_top=pad_top, line_h=line_h,
                    bold=bold, small=small, count_rect=count_rect)

    def _empty_metrics(self, item, width, left=0, top=0):
        return dict(height=270)

    # ----- tailles -----
    def sizeHint(self, option, index):
        item = index.data(Qt.ItemDataRole.UserRole)
        w = max(300, self.view.viewport().width())
        if not item:
            return QSize(w, 0)
        kind = item["type"]
        if kind == "row":
            return QSize(w, self._row_metrics(item["row"], w)["height"])
        if kind == "group":
            return QSize(w, self._group_metrics(item, w)["height"])
        if kind == "category":
            return QSize(w, self._category_metrics(item, w)["height"])
        return QSize(w, 270)

    # ----- peinture -----
    def paint(self, painter, option, index):
        item = index.data(Qt.ItemDataRole.UserRole)
        rect = option.rect
        c = self.colors
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.fillRect(rect, QColor(c["bg"]))
        if item:
            kind = item["type"]
            if kind == "row":
                self._paint_row(painter, item["row"], rect)
            elif kind == "group":
                self._paint_group(painter, item, rect)
            elif kind == "category":
                self._paint_category(painter, item, rect)
            else:
                self._paint_empty(painter, item, rect)
        painter.restore()

    def _paint_thumb(self, painter, rect, url, radius):
        c = self.colors
        pix = photo_cache().get(url)
        if pix is not None:
            thumb = rounded_pixmap(pix, rect.width(), radius)
            if thumb is not None:
                painter.drawPixmap(rect.topLeft(), thumb)
                return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c["line_soft"]))
        painter.drawRoundedRect(QRectF(rect), radius, radius)

    def _paint_button(self, painter, row, action, btn, hovered, icon_only):
        c = self.colors
        danger = action == "delete"
        icon_name = self._action_icon(row, action)
        text = "" if icon_only else self._action_text(row, action)
        if hovered:
            tint = c["bad"] if danger else c["accent"]
            border = tint
            bg = theme._mix(c["card"], tint, 0.10)
            fg = c["bad"] if danger else c["text"]
            icon_col = c["bad"] if danger else c["accent"]
        else:
            border = c["line"]
            bg = c["card"]
            fg = c["muted"] if danger else c["text"]
            icon_col = c["muted"] if danger else c["text"]
        painter.setPen(QPen(QColor(border), 1))
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(QRectF(btn).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        pix = theme.icon_pixmap(icon_name, icon_col, 15)
        if text:
            fm = QFontMetrics(painter.font())
            total_w = 15 + 6 + fm.horizontalAdvance(text)
            sx = btn.left() + (btn.width() - total_w) / 2
            painter.drawPixmap(QPointF(sx, btn.top() + (btn.height() - 15) / 2), pix)
            painter.setPen(QPen(QColor(fg)))
            painter.drawText(QRect(int(sx + 21), btn.top(), btn.width(), btn.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
        else:
            painter.drawPixmap(QPointF(btn.left() + (btn.width() - 15) / 2,
                                       btn.top() + (btn.height() - 15) / 2), pix)

    def _paint_row(self, painter, row, rect):
        c = self.colors
        lay = self._row_metrics(row, rect.width(), rect.left(), rect.top())
        card = lay["card"]
        painter.setPen(QPen(QColor(c["line"]), 1))
        painter.setBrush(QColor(c["card"]))
        painter.drawRoundedRect(QRectF(card).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)

        # liseré de catégorie à gauche
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(lay["accent"]))
        painter.drawRoundedRect(QRectF(card.left() + 5, card.top() + 9, 4, card.height() - 18), 2, 2)

        # case à cocher
        chk = lay["check"]
        hovered = self.hover == ("toggle", row["id"])
        if row["id"] in self.view.selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c["accent"]))
            painter.drawRoundedRect(QRectF(chk), 5, 5)
            pen = QPen(QColor(c["accent_ink"]))
            pen.setWidthF(1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF([
                QPointF(chk.left() + 4.2, chk.top() + 9.2),
                QPointF(chk.left() + 7.6, chk.top() + 12.6),
                QPointF(chk.left() + 13.8, chk.top() + 5.2)]))
        else:
            painter.setPen(QPen(QColor(c["accent"] if hovered else c["line"]), 1.2))
            painter.setBrush(QColor(c["card"]))
            painter.drawRoundedRect(QRectF(chk).adjusted(0.6, 0.6, -0.6, -0.6), 5, 5)

        # vue compacte : vignette + titre dans la ligne
        if self.view.compact:
            if not lay["thumb"].isNull():
                self._paint_thumb(painter, lay["thumb"], row.get("photo"), 7)
            painter.setFont(lay["bold"])
            painter.setPen(QPen(QColor(c["text"])))
            fm = QFontMetrics(lay["bold"])
            title = fm.elidedText(row.get("article") or "Article", Qt.TextElideMode.ElideRight,
                                  lay["title"].width())
            painter.drawText(lay["title"], int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)

        _doc_paint(painter, lay["track_html"], lay["track_rect"], lay["base"])
        if lay["detail_html"]:
            _doc_paint(painter, lay["detail_html"], lay["detail_rect"], lay["base"])

        # étiquette de la boîte d'origine (seulement s'il y a plusieurs boîtes)
        if not lay["chip"].isNull():
            chip = lay["chip"]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme._mix(c["card"], c["accent"], 0.14)))
            painter.drawRoundedRect(QRectF(chip), 10, 10)
            painter.setFont(lay["small"])
            painter.setPen(QPen(QColor(c["text"])))
            painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), str(row.get("account_label")))

        # boutons d'action (icône + libellé, ou icône seule en très étroit)
        painter.setFont(lay["base"])
        for action, btn in lay["buttons"].items():
            self._paint_button(painter, row, action, btn,
                               self.hover == ("action", action, row["id"]), lay["icon_only"])

    def _paint_group(self, painter, item, rect):
        c = self.colors
        lay = self._group_metrics(item, rect.width(), rect.left(), rect.top())
        if not lay["thumb"].isNull():
            self._paint_thumb(painter, lay["thumb"], item.get("photo"), 10)
        painter.setFont(lay["bold"])
        painter.setPen(QPen(QColor(c["text"])))
        fm = QFontMetrics(lay["bold"])
        name = fm.elidedText(item.get("article") or "", Qt.TextElideMode.ElideRight, lay["name_w"])
        painter.drawText(QRect(lay["name_x"], lay["name_y"], lay["name_w"], 26),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), name)
        if item["count"] > 1:
            dark = QColor(c["bg"]).lightness() < 128
            badge = lay["badge"]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme._mix(c["card"], c["accent"], 0.16 if not dark else 0.24)))
            painter.drawRoundedRect(QRectF(badge), 11, 11)
            painter.setFont(lay["base"])
            painter.setPen(QPen(QColor(c["text"])))
            painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), lay["badge_text"])

            btn = lay["merge"]
            payload = ",".join(item["ids"])
            hovered = self.hover == ("action", "merge", payload)
            fill = theme._mix(c["accent"], "#ffffff" if dark else "#000000", 0.12 if hovered else 0.0)
            painter.setPen(QPen(QColor(c["accent"]), 1))
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(QRectF(btn).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
            pix = theme.icon_pixmap("layers", c["accent_ink"], 15)
            painter.setFont(lay["base"])
            bfm = QFontMetrics(lay["base"])
            tw = bfm.horizontalAdvance(lay["merge_text"])
            total = 15 + 6 + tw
            sx = btn.left() + (btn.width() - total) / 2
            painter.drawPixmap(QPointF(sx, btn.top() + (btn.height() - 15) / 2), pix)
            painter.setPen(QPen(QColor(c["accent_ink"])))
            painter.drawText(QRect(int(sx + 21), btn.top(), btn.width(), btn.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), lay["merge_text"])

    def _paint_category(self, painter, item, rect):
        c = self.colors
        lay = self._category_metrics(item, rect.width(), rect.left(), rect.top())
        line_y = rect.top() + lay["pad_top"]
        dark = QColor(c["bg"]).lightness() < 128
        col = c[theme.CATEGORY_COLORS.get(item["cat"], "cancel")]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(col))
        painter.drawRoundedRect(QRectF(rect.left() + 2, line_y + 3, 4, 16), 2, 2)
        painter.setFont(lay["bold"])
        fm = QFontMetrics(lay["bold"])
        title = item["title"]
        tw = fm.horizontalAdvance(title)
        painter.setPen(QPen(QColor(c["text"])))
        painter.drawText(QRect(rect.left() + 13, line_y, tw + 6, lay["line_h"]),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)
        # pastille de comptage teintée par catégorie
        cr = lay["count_rect"]
        pill = QRect(cr.left(), line_y + 1, cr.width(), 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme._mix(c["card"], col, 0.20 if not dark else 0.30)))
        painter.drawRoundedRect(QRectF(pill), 10, 10)
        painter.setFont(self._bold(self.view.font()))
        painter.setPen(QPen(QColor(c["text"])))
        painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), str(item["count"]))
        if lay["hint"]:
            painter.setFont(lay["small"])
            painter.setPen(QPen(QColor(c["muted"])))
            painter.drawText(lay["hint_rect"],
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                             lay["hint"])

    def _paint_empty(self, painter, item, rect):
        c = self.colors
        cx = rect.center().x()
        top = rect.top() + 40
        diameter = 78
        soft = theme._mix(c["card"], c["accent"], 0.12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(soft))
        painter.drawEllipse(QRectF(cx - diameter / 2, top, diameter, diameter))
        icon_name = item.get("icon") or "inbox"
        pix = theme.icon_pixmap(icon_name, c["accent"], 38)
        painter.drawPixmap(QPointF(cx - 19, top + (diameter - 38) / 2), pix)
        painter.setFont(self._bold(self.view.font(), 3.0))
        painter.setPen(QPen(QColor(c["text"])))
        painter.drawText(QRect(int(rect.left() + 20), int(top + diameter + 18),
                               int(rect.width() - 40), 30),
                         int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                         item.get("title") or "")
        painter.setFont(self._small(self.view.font()))
        painter.setPen(QPen(QColor(c["muted"])))
        body_w = int(min(max(200, rect.width() - 60), 440))
        painter.drawText(QRect(int(cx - body_w / 2), int(top + diameter + 54), body_w, 48),
                         int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                         item.get("text") or "")

    # ----- clics -----
    def hit_test(self, item, rect, pos):
        if not item:
            return None
        kind = item["type"]
        if kind == "row":
            row = item["row"]
            lay = self._row_metrics(row, rect.width(), rect.left(), rect.top())
            if lay["check"].contains(pos):
                return ("toggle", row["id"])
            for action, btn in lay["buttons"].items():
                if btn.contains(pos):
                    return ("action", action, row["id"])
            if lay["track_rect"].contains(pos) and lay["track_html"]:
                doc = _make_doc(lay["track_html"], lay["track_rect"].width(), lay["base"])
                anchor = doc.documentLayout().anchorAt(
                    QPointF(pos.x() - lay["track_rect"].x(), pos.y() - lay["track_rect"].y()))
                if anchor:
                    return ("link", anchor)
            return None
        if kind == "group" and item["count"] > 1:
            lay = self._group_metrics(item, rect.width(), rect.left(), rect.top())
            if lay["merge"].contains(pos):
                return ("action", "merge", ",".join(item["ids"]))
        return None


# ---------- la vue ----------
class LabelsView(QListView):
    """Liste défilante virtualisée des bordereaux, rangée par catégorie puis par article."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.colors = theme.palette()
        self.sort = "urgence"
        self.query = ""
        self.account = ""
        self.category = ""          # filtre par catégorie (chip active), "" = toutes
        self.compact = False
        self.rows = []
        self.selected = set()
        self.on_changed = None          # callback fourni par MainWindow
        self.on_selection = None        # callback (nombre sélectionné)
        self.on_merge = None            # callback (liste d'ids) pour fusionner un groupe
        self.on_toast = None            # callback (message, tone, icon) pour les toasts
        self.imap_configured = False    # au moins une boîte mail utilisable
        self._now = datetime.now()
        self._multi_account = False
        self._by_id = {}
        self._model = _LabelsModel(self)
        self.setModel(self._model)
        self._delegate = LabelDelegate(self)
        self.setItemDelegate(self._delegate)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor(self.colors["bg"]))
        pal.setColor(QPalette.ColorRole.Window, QColor(self.colors["bg"]))
        self.setPalette(pal)
        self.setStyleSheet("QListView { background: %s; border: 0; }" % self.colors["bg"])
        photo_cache().loaded.connect(lambda *_: self.viewport().update())

    # ---------- signaux internes ----------
    def notify_changed(self):
        self.selected.clear()
        if self.on_changed:
            self.on_changed()

    def _toggle_id(self, label_id):
        if label_id in self.selected:
            self.selected.discard(label_id)
        else:
            self.selected.add(label_id)
        self.viewport().update()
        if self.on_selection:
            self.on_selection(len(self.selected))

    def selected_ids(self):
        return list(self.selected)

    # ---------- données ----------
    def set_rows(self, rows):
        self.rows = rows or []
        self._by_id = {r["id"]: r for r in self.rows}
        self._now = datetime.now()
        self._multi_account = len({r.get("account") for r in self.rows if r.get("account")}) > 1
        self.selected &= set(self._by_id)
        if self.on_selection:
            self.on_selection(len(self.selected))
        value = self.verticalScrollBar().value()
        self.rebuild()
        QTimer.singleShot(0, lambda v=value: self.verticalScrollBar().setValue(
            min(v, self.verticalScrollBar().maximum())))

    def set_sort(self, name):
        self.sort = name
        self.rebuild()

    def set_query(self, text):
        self.query = text or ""
        self.rebuild()

    def set_account(self, account):
        self.account = account or ""
        self.rebuild()

    def set_category(self, category):
        self.category = category or ""
        self.rebuild()

    def set_compact(self, compact):
        self.compact = bool(compact)
        self.rebuild()

    def _matches(self, row):
        if self.category and row.get("category") != self.category:
            return False
        if self.account and row.get("account") != self.account:
            return False
        q = norm_key(self.query)
        if not q:
            return True
        hay = " ".join(str(row.get(k) or "") for k in
                       ("article", "transaction", "tracking", "carrier_label", "account_label", "weight"))
        return q in norm_key(hay)

    def _empty_item(self):
        """État vide illustré : icône, titre, texte d'aide (selon le filtre actif)."""
        if self.query:
            return {"type": "empty", "icon": "search", "title": "Aucun résultat",
                    "text": f"Aucun bordereau ne correspond à « {self.query.strip()} »."}
        if self.category and self.rows:
            return {"type": "empty", "icon": "layers", "title": "Rien dans cette catégorie",
                    "text": "Aucun bordereau dans cette catégorie."}
        if self.rows and self.account:
            return {"type": "empty", "icon": "inbox", "title": "Rien dans cette boîte",
                    "text": "Aucun bordereau dans cette boîte pour l'instant."}
        help_text = ("Clique sur « Synchroniser les boîtes mail » pour récupérer tes bordereaux."
                     if self.imap_configured
                     else "Clique sur « Réglages » pour ajouter ta première boîte mail.")
        return {"type": "empty", "icon": "inbox", "title": "Aucun bordereau pour l'instant",
                "text": help_text}

    @staticmethod
    def _group_by_article(rows):
        groups = {}
        for r in rows:
            g = r.get("group") or r.get("article") or ""
            groups.setdefault(g, []).append(r)
        return sorted(groups.items(), key=lambda kv: norm_key(kv[1][0].get("article") or kv[0]))

    def rebuild(self):
        """Reconstruit le modèle plat (catégorie → groupe → ligne) : aucune création de widget."""
        key = _sort_key(self.sort)
        items = []
        any_row = False
        for cat, title, hint in sales.LAB_CATEGORIES:
            rows = [r for r in self.rows if r.get("category") == cat and self._matches(r)]
            if not rows:
                continue
            any_row = True
            rows.sort(key=key)
            items.append({"type": "category", "cat": cat, "title": title, "hint": hint,
                          "count": len(rows), "first": not items})
            for group, group_rows in self._group_by_article(rows):
                if not self.compact:
                    items.append({"type": "group", "key": group,
                                  "article": group_rows[0].get("article") or group,
                                  "photo": group_rows[0].get("photo"),
                                  "ids": [r["id"] for r in group_rows], "count": len(group_rows)})
                for r in group_rows:
                    items.append({"type": "row", "row": r})
        if not any_row:
            items.append(self._empty_item())
        self._delegate.hover = None
        self._model.reset_items(items)

    # ---------- actions ----------
    def _open_pdf(self, row):
        pdf = PDFS / (row.get("pdf") or "")
        if pdf.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf)))

    def _on_action(self, action, payload):
        if action == "merge":
            ids = [i for i in payload.split(",") if i]
            if self.on_merge:
                self.on_merge(ids)
            return
        row = self._by_id.get(payload)
        if not row:
            return
        if action == "open":
            self._open_pdf(row)
        elif action == "tracking":
            dialog = TrackingDialog(row, self.window())
            dialog.exec()
            if dialog.changed:
                self.notify_changed()
        elif action == "sent":
            if row.get("manual_sent_at"):
                ok, message = actions.unmark_sent(row["id"])
                self._toast(message if ok else "Action impossible", tone="info", icon="close")
            else:
                ok, message = actions.mark_sent(row["id"])
                self._toast(message if ok else "Action impossible", tone="ok", icon="check")
            self.notify_changed()
        elif action == "delete":
            ok, message = actions.delete_label(row["id"])
            if ok:
                self.selected.discard(row["id"])
                self._toast(message, tone="info", icon="trash")
                self.notify_changed()

    def _toast(self, message, tone="ok", icon="check"):
        if self.on_toast:
            self.on_toast(message, tone=tone, icon=icon)

    # ---------- souris ----------
    def _hit(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None
        item = self._model.items[idx.row()]
        return self._delegate.hit_test(item, self.visualRect(idx), pos)

    def _activate(self, hit):
        if not hit:
            return False
        kind = hit[0]
        if kind == "toggle":
            self._toggle_id(hit[1])
            return True
        if kind == "link":
            QDesktopServices.openUrl(QUrl(hit[1]))
            return True
        if kind == "action":
            self._on_action(hit[1], hit[2])
            return True
        return False

    def mouseMoveEvent(self, event):
        key = self._hit(event.position().toPoint())
        if key != self._delegate.hover:
            self._delegate.hover = key
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._delegate.hover is not None:
            self._delegate.hover = None
            self.viewport().update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._activate(self._hit(event.position().toPoint())):
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()
