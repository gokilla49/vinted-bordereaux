"""Impression des bordereaux Vinted sur une imprimante d'étiquettes 10 × 15 cm.

Chaque bordereau (PDF) est rendu en image avec pdfium, recadré de ses marges blanches, puis
ajusté sur une page de 100 × 150 mm. Le nom de l'article est ajouté en tout petit, en bas à
gauche, comme un filigrane gris clair : il ne gêne ni les codes-barres ni les mentions du
transporteur.

L'impression passe par QPrinter (QtPrintSupport) : le pilote Windows de l'imprimante (par
exemple « Y41BT Label », associé au pilote Label Printer) reçoit une page au format exact
100 × 150 mm, un bordereau par page. `output_path` permet d'écrire le résultat dans un PDF
(utilisé par les tests et pour vérifier la mise en page sans consommer d'étiquette).
"""
from pathlib import Path
import unicodedata

from PySide6.QtCore import QRect, QSizeF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QPageLayout, QPageSize, QPainter)
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

LABEL_WIDTH_MM = 100.0
LABEL_HEIGHT_MM = 150.0
LABEL_DPI = 300            # résolution de rendu des PDF (l'imprimante en reprend 203 dpi)
WATERMARK_DPI_PT = 7.0     # taille du filigrane (points typographiques)
WATERMARK_MARGIN_MM = 2.5  # distance du filigrane au bord de l'étiquette

# Mots-clés des imprimantes d'étiquettes (détection automatique quand rien n'est choisi).
PRINTER_HINTS = (
    "y41", "label", "etiquette", "imprimante d'etiquettes", "niimbot", "phomemo", "zebra",
    "brother", "dymo", "xprinter", "gprinter", "hprt", "munbyn", "rollo", "thermal",
    "10x15", "4x6",
)


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return text.lower()


def is_label_printer(name):
    """Vrai si le nom de la file Windows évoque une imprimante d'étiquettes."""
    n = _norm(name)
    return any(hint in n for hint in PRINTER_HINTS)


def available_printers():
    """Noms des imprimantes Windows installées (liste vide si Qt n'en voit aucune)."""
    try:
        names = [info.printerName() for info in QPrinterInfo.availablePrinters()]
    except Exception:
        return []
    out = []
    for name in names:
        if name and name not in out:
            out.append(name)
    return out


def default_printer_name():
    """Imprimante par défaut de Windows (chaîne vide si aucune)."""
    try:
        return QPrinterInfo.defaultPrinterName() or ""
    except Exception:
        return ""


def resolve_printer(stored=""):
    """Choisit la file à utiliser : choix enregistré, sinon imprimante d'étiquettes, sinon défaut.

    Renvoie le nom exact de la file Windows, ou "" si aucune imprimante n'est installée.
    """
    names = available_printers()
    wanted = str(stored or "").strip()
    if wanted:
        for name in names:
            if name.casefold() == wanted.casefold():
                return name
    default = default_printer_name()
    if default and is_label_printer(default) and default in names:
        return default
    for name in names:
        if is_label_printer(name):
            return name
    if default and default in names:
        return default
    return names[0] if names else ""


def page_size():
    """Format d'étiquette 100 × 150 mm."""
    return QPageSize(QSizeF(LABEL_WIDTH_MM, LABEL_HEIGHT_MM), QPageSize.Unit.Millimeter,
                     "Etiquette 10 x 15 cm")


def content_bbox(image, threshold=245):
    """Boîte englobante (pixels) du contenu non blanc, ou None si la page est blanche/pleine.

    L'analyse se fait sur une réduction (rapide) puis la boîte est ramenée aux dimensions
    d'origine et élargie d'une petite marge de sécurité.
    """
    w, h = image.width(), image.height()
    if w < 8 or h < 8:
        return None
    sw = min(w, 320)
    sh = max(1, int(round(h * sw / w)))
    small = image.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    gray = small.convertToFormat(QImage.Format.Format_Grayscale8)
    data = bytes(gray.constBits())
    bpl = gray.bytesPerLine()
    x0, y0, x1, y1 = sw, sh, -1, -1
    for y in range(sh):
        row = data[y * bpl: y * bpl + sw]
        first = -1
        for x in range(sw):
            if row[x] < threshold:
                first = x
                break
        if first < 0:
            continue
        last = first
        for x in range(sw - 1, first - 1, -1):
            if row[x] < threshold:
                last = x
                break
        if first < x0:
            x0 = first
        if last > x1:
            x1 = last
        if y < y0:
            y0 = y
        y1 = y
    if x1 < 0 or y1 < 0:
        return None
    left = int(x0 * w / sw)
    right = int((x1 + 1) * w / sw)
    top = int(y0 * h / sh)
    bottom = int((y1 + 1) * h / sh)
    pad = max(2, int(round(0.012 * max(w, h))))
    left, top = max(0, left - pad), max(0, top - pad)
    right, bottom = min(w, right + pad), min(h, bottom + pad)
    if right - left < 8 or bottom - top < 8:
        return None
    if left <= 0 and top <= 0 and right >= w and bottom >= h:
        return None  # rien à rogner : page déjà pleine
    return QRect(left, top, right - left, bottom - top)


def _canvas_size(dpi):
    return (max(1, int(round(LABEL_WIDTH_MM / 25.4 * dpi))),
            max(1, int(round(LABEL_HEIGHT_MM / 25.4 * dpi))))


def draw_watermark(image, article, dpi=LABEL_DPI):
    """Ajoute le nom de l'article en bas à gauche, petit et gris clair (filigrane)."""
    text = " ".join(str(article or "").split())
    if not text:
        return image
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        font = QFont("Segoe UI")
        font.setPixelSize(max(8, int(round(dpi * WATERMARK_DPI_PT / 72.0))))
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(95, 95, 95, 105))  # gris clair, semi-transparent
        margin = max(4, int(round(dpi * WATERMARK_MARGIN_MM / 25.4)))
        metrics = QFontMetrics(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                  max(10, image.width() - 2 * margin))
        painter.drawText(margin, image.height() - margin, text)
    finally:
        painter.end()
    return image


def _bitmap_to_image(bitmap):
    raw = bytes(bitmap.buffer)
    mode = str(getattr(bitmap, "mode", "BGR") or "BGR")
    if mode == "BGR":
        fmt = QImage.Format.Format_BGR888
    elif mode in ("BGRA", "BGRX"):
        fmt = QImage.Format.Format_BGRA8888
    else:
        raise ValueError(f"format d'image pdfium non géré : {mode}")
    return QImage(raw, bitmap.width, bitmap.height, bitmap.stride, fmt).copy()


def _sheet_to_canvas(image, dpi=LABEL_DPI, crop=True):
    """Recadre la page (marges blanches) et l'ajuste au centre de l'étiquette 100 × 150 mm."""
    cw, ch = _canvas_size(dpi)
    content = image
    if crop:
        box = content_bbox(image)
        if box is not None:
            content = image.copy(box)
    canvas = QImage(cw, ch, QImage.Format.Format_RGB32)
    canvas.fill(QColor("white"))
    scaled = content.scaled(cw, ch, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(canvas)
    try:
        painter.drawImage((cw - scaled.width()) // 2, (ch - scaled.height()) // 2, scaled)
    finally:
        painter.end()
    return canvas


def label_pages(pdf_path, article="", dpi=LABEL_DPI, crop=True, watermark=True):
    """Retourne les images 10 × 15 cm (une par page) d'un PDF de bordereau.

    Lève une exception si le PDF est illisible (l'appelant décide de l'ignorer).
    """
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    pages = []
    try:
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                bitmap = page.render(scale=dpi / 72.0)
            finally:
                page.close()
            try:
                rendered = _bitmap_to_image(bitmap)
            finally:
                bitmap.close()
            canvas = _sheet_to_canvas(rendered, dpi=dpi, crop=crop)
            if watermark:
                draw_watermark(canvas, article, dpi=dpi)
            pages.append(canvas)
    finally:
        pdf.close()
    return pages


def print_labels(jobs, printer_name="", watermark=True, output_path=None, dpi=LABEL_DPI,
                 crop=True):
    """Imprime des bordereaux (un PDF par bordereau) et renvoie (ok, message, pages).

    `jobs` : suite de couples (chemin du PDF, nom de l'article). Si `output_path` est fourni,
    le résultat est écrit dans ce PDF (une page 10 × 15 cm par page de bordereau) au lieu
    d'être envoyé à l'imprimante.
    """
    jobs = [(Path(path), " ".join(str(article or "").split()))
            for path, article in (jobs or []) if path]
    if not jobs:
        return False, "Aucun bordereau à imprimer.", 0

    target = ""
    if output_path is None:
        target = resolve_printer(printer_name)
        if not target:
            return False, ("Aucune imprimante disponible. Branche l'imprimante d'étiquettes puis "
                           "choisis-la dans Réglages → Impression."), 0
        info = QPrinterInfo.printerInfo(target)
        if info is None or info.isNull():
            return False, f"Imprimante introuvable : {target}.", 0
        printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
    else:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(output_path))
    printer.setPageSize(page_size())
    printer.setPageOrientation(QPageLayout.Orientation.Portrait)
    printer.setFullPage(True)
    printer.setDocName("Bordereaux Vinted")

    painter = QPainter()
    if not painter.begin(printer):
        return False, "Impossible de démarrer l'impression (imprimante occupée ou inaccessible).", 0
    printed_pages = printed_labels = 0
    ignored = 0
    try:
        for path, article in jobs:
            try:
                pages = label_pages(path, article, dpi=dpi, crop=crop, watermark=watermark)
            except Exception:
                ignored += 1
                continue
            for canvas in pages:
                if printed_pages and not printer.newPage():
                    raise RuntimeError("la nouvelle page a été refusée par le pilote")
                painter.drawImage(painter.viewport(), canvas)
                printed_pages += 1
            if pages:
                printed_labels += 1
    except Exception as exc:
        try:
            painter.end()
        except Exception:
            pass
        return False, f"Impression interrompue : {exc}", printed_pages
    painter.end()

    if not printed_pages:
        return False, "Aucun PDF de bordereau lisible dans la sélection.", 0

    suffix = f" {ignored} PDF illisible(s) ignoré(s)." if ignored else ""
    if output_path is not None:
        return True, f"{printed_labels} bordereau(x) → {Path(output_path).name}.{suffix}", printed_pages

    state = printer.printerState()
    if state in (QPrinter.PrinterState.Error, QPrinter.PrinterState.Aborted):
        return False, f"L'imprimante « {target} » a signalé une erreur.", printed_pages
    return True, f"{printed_labels} bordereau(x) envoyé(s) à « {target} ».{suffix}", printed_pages
