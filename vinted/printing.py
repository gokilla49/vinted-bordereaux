"""Impression des bordereaux Vinted sur une imprimante d'étiquettes 10 × 15 cm.

Chaque bordereau (PDF) est rendu en image avec pdfium. Sur les PDF Vinted réels, la page A4
contient plusieurs éléments (notice, preuve de dépôt, fiche destinataire, points de proximité) :
seul le cadre de l'étiquette de transport est à imprimer. Ce module détecte donc le (ou les)
cadre(s) vectoriel(s) de taille « étiquette » (70 à 175 mm de côté ; les grands panneaux A4 de
135 × 188 mm sont écartés), coupe la page sur ce cadre, remet en portrait une étiquette dont
le cadre est en paysage (Chronopost : cadre en bas de page, étiquette tournée d'un quart de
tour), puis l'ajuste — sans la déformer — sur une page de 100 × 150 mm. Sans cadre détecté,
il retombe sur le recadrage des marges blanches (contenu non blanc). Le nom de l'article est
ajouté en tout petit, en bas à gauche, comme un filigrane gris clair : il ne gêne ni les
codes-barres ni les mentions du transporteur.

L'impression passe par QPrinter (QtPrintSupport) : le pilote Windows de l'imprimante (par
exemple « Y41BT Label », associé au pilote Label Printer) reçoit une page au format exact
100 × 150 mm, un bordereau par page. `output_path` permet d'écrire le résultat dans un PDF
(utilisé par les tests et pour vérifier la mise en page sans consommer d'étiquette).
"""
import math
from pathlib import Path
import unicodedata

from PySide6.QtCore import QPointF, QRect, QSizeF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QPageLayout, QPageSize, QPainter,
                           QTransform)
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

LABEL_WIDTH_MM = 100.0
LABEL_HEIGHT_MM = 150.0
LABEL_DPI = 600            # rendu d'impression (l'imprimante en reprend 203 dpi) ; aperçu : 300
FALLBACK_DPI = 400         # repli sans cadre : page entière rendue à 400 dpi maxi (mémoire)
WATERMARK_DPI_PT = 7.0     # taille du filigrane (points typographiques)
WATERMARK_MARGIN_MM = 2.5  # distance du filigrane au bord de l'étiquette
WATERMARK_PAD_Y_MM = 1.0   # marge verticale autour du filigrane
WATERMARK_MIN_WIDTH_MM = 12.0  # largeur minimale utile pour placer le filigrane
WATERMARK_SIZES_PT = (WATERMARK_DPI_PT, 6.0, 5.0)  # tailles essayées (on reste dans un espace vide)
WATERMARK_ANALYSIS_WIDTH = 480  # largeur d'analyse de l'image (rapide) pour trouver une zone vide
WATERMARK_WHITE_THRESHOLD = 245  # en dessous : encre (texte, code-barres, cadre…)
LABEL_MIN_SIDE_MM = 70.0   # plus petit côté d'un cadre « étiquette » candidat
LABEL_MAX_SIDE_MM = 175.0  # plus grand côté (exclut les panneaux A4 de 135 × 188 mm)
LABEL_REGION_PAD_MM = 0.5  # marge gardée autour du cadre détecté (trait de bordure)
SAME_LABEL_AREA_RATIO = 0.85  # cadres de surface équivalente = plusieurs étiquettes sur la page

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


def _find_watermark_spot(canvas, needed_w, line_h, min_w):
    """Cherche une bande blanche libre (aucune encre) pour une ligne de texte de hauteur `line_h`.

    Parcourt l'image de bas en haut, sur une réduction rapide : une colonne est libre sur une
    bande si aucun pixel plus sombre que WATERMARK_WHITE_THRESHOLD n'y a été vu depuis
    `line_h`. Retourne (x, y_bas, largeur_plage, largeur_analyse, hauteur_analyse, lignes)
    pour la bande la plus basse contenant une plage d'au moins `needed_w` ; à défaut, la plus
    large plage libre rencontrée (si elle atteint `min_w`) ; None si aucun espace ne convient.
    """
    cw, ch = canvas.width(), canvas.height()
    if cw < 8 or ch < 8:
        return None
    aw = min(cw, WATERMARK_ANALYSIS_WIDTH)
    ah = max(1, int(round(ch * aw / cw)))
    small = canvas.scaled(aw, ah, Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
    gray = small.convertToFormat(QImage.Format.Format_Grayscale8)
    data = bytes(gray.constBits())
    bpl = gray.bytesPerLine()
    rows = max(2, int(math.ceil(line_h * ah / ch)))
    if rows > ah:
        return None
    full_w = max(8, int(math.ceil(needed_w * aw / cw)))
    min_w_a = max(4, int(math.ceil(min_w * aw / cw)))
    last_ink = [-1] * aw
    widest = None
    for y in range(ah - 1, rows - 2, -1):
        row = data[y * bpl:y * bpl + aw]
        for x, v in enumerate(row):
            if v < WATERMARK_WHITE_THRESHOLD:
                last_ink[x] = y
        x = 0
        best_run = None
        while x < aw:
            if y - last_ink[x] < rows:
                x += 1
                continue
            start = x
            while x < aw and y - last_ink[x] >= rows:
                x += 1
            run = x - start
            if run >= min_w_a and (best_run is None or run > best_run[1]):
                best_run = (start, run)
        if best_run is None:
            continue
        if best_run[1] >= full_w:
            return (best_run[0], y, best_run[1], aw, ah, rows)
        if widest is None or best_run[1] > widest[2]:
            widest = (best_run[0], y, best_run[1], aw, ah, rows)
    return widest


def draw_watermark(image, article, dpi=LABEL_DPI):
    """Ajoute le nom de l'article en filigrane gris clair, toujours dans une zone vide.

    La zone est cherchée de préférence vers le bas de l'étiquette, puis centrée dedans : le
    texte ne recouvre jamais une mention, un code-barres, un cadre ou une bande noire. Si la
    place manque, la police est réduite (7 → 6 → 5 pt) puis, à défaut, aucun filigrane n'est
    ajouté plutôt que d'écrire sur l'imprimé.
    """
    text = " ".join(str(article or "").split())
    if not text:
        return image
    margin = max(4, int(round(dpi * WATERMARK_MARGIN_MM / 25.4)))
    pad_y = max(2, int(round(dpi * WATERMARK_PAD_Y_MM / 25.4)))
    min_w = max(8, int(round(dpi * WATERMARK_MIN_WIDTH_MM / 25.4)))
    for size_pt in WATERMARK_SIZES_PT:
        font = QFont("Segoe UI")
        font.setPixelSize(max(8, int(round(dpi * size_pt / 72.0))))
        font.setWeight(QFont.Weight.Normal)
        metrics = QFontMetrics(font)
        line_h = metrics.ascent() + metrics.descent() + 2 * pad_y
        full_text = metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                       max(10, image.width() - 2 * margin))
        needed_w = metrics.horizontalAdvance(full_text) + 2 * margin
        spot = _find_watermark_spot(image, needed_w, line_h, min_w)
        if spot is None:
            continue
        x_a, y_b, run_a, aw, ah, rows = spot
        run_full = run_a * image.width() / float(aw)
        avail = run_full - 2 * margin
        if avail < max(10, int(round(dpi * 6 / 25.4))):
            continue
        shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(avail))
        if not shown:
            continue
        band_bottom = (y_b + 1) * image.height() / float(ah)
        text_x = x_a * image.width() / float(aw) + (run_full - metrics.horizontalAdvance(shown)) / 2.0
        baseline = band_bottom - pad_y - metrics.descent()
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            painter.setFont(font)
            painter.setPen(QColor(95, 95, 95, 105))  # gris clair, semi-transparent
            painter.drawText(QPointF(text_x, baseline), shown)
        finally:
            painter.end()
        return image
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


def _overlap_ratio(a, b):
    """Part du plus petit rectangle couverte par l'intersection de a et b."""
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (ix1 - ix0) * (iy1 - iy0) / smaller if smaller > 0 else 0.0


def _label_candidate_regions(page):
    """Cadres (objets vectoriels ou images) de taille étiquette sur une page pdfium.

    Renvoie des rectangles (x0, y0, x1, y1) en points PDF, sans doublons ni cadres imbriqués,
    en gardant les cadres de même taille (plusieurs étiquettes sur une page). Les grands
    panneaux A4 (pochettes, notices) et les petites cases (adresse, mentions) sont écartés.
    """
    found = []
    for obj in page.get_objects():
        if "Text" in type(obj).__name__:
            continue
        try:
            x0, y0, x1, y1 = obj.get_bounds()
        except Exception:
            continue
        w_mm = abs(x1 - x0) / 72.0 * 25.4
        h_mm = abs(y1 - y0) / 72.0 * 25.4
        short, long_ = sorted((w_mm, h_mm))
        if short < LABEL_MIN_SIDE_MM or long_ > LABEL_MAX_SIDE_MM:
            continue
        found.append((w_mm * h_mm, (float(min(x0, x1)), float(min(y0, y1)),
                                    float(max(x0, x1)), float(max(y0, y1)))))
    if not found:
        return []
    found.sort(key=lambda item: -item[0])
    largest = found[0][0]
    kept = []
    for area, rect in found:
        if area < largest * SAME_LABEL_AREA_RATIO:
            continue
        if any(_overlap_ratio(rect, other) > 0.5 for other in kept):
            continue
        kept.append(rect)
    return kept


def _reading_order(rects):
    """Trie les étiquettes d'une page de haut en bas puis de gauche à droite (coordonnées PDF)."""
    return sorted(rects, key=lambda r: (-round(((r[1] + r[3]) / 2.0) / 10.0), r[0]))


def _fit_on_canvas(content, dpi=LABEL_DPI):
    """Centre `content` sur une page blanche 100 × 150 mm en conservant ses proportions."""
    cw, ch = _canvas_size(dpi)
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


def _sheet_to_canvas(image, dpi=LABEL_DPI, crop=True):
    """Repli : recadre les marges blanches de la page et l'ajuste au centre de l'étiquette."""
    content = image
    if crop:
        box = content_bbox(image)
        if box is not None:
            content = image.copy(box)
    return _fit_on_canvas(content, dpi)


def _render_region(page, rect, page_w, page_h, dpi=LABEL_DPI):
    """Rend directement le cadre détecté (+ 0,5 mm) à `dpi`, sans rasteriser toute la page A4."""
    pad = LABEL_REGION_PAD_MM / 25.4 * 72.0
    x0 = max(0.0, rect[0] - pad)
    y0 = max(0.0, rect[1] - pad)
    x1 = min(float(page_w), rect[2] + pad)
    y1 = min(float(page_h), rect[3] + pad)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    crop = (x0, y0, max(0.0, page_w - x1), max(0.0, page_h - y1))
    bitmap = page.render(scale=dpi / 72.0, crop=crop)
    try:
        return _bitmap_to_image(bitmap)
    finally:
        bitmap.close()


def _region_image_to_canvas(image, angle, dpi=LABEL_DPI):
    """Pivote éventuellement l'image du cadre puis l'ajuste sur la page 100 × 150 mm."""
    content = image
    if angle:
        content = content.transformed(QTransform().rotate(angle),
                                      Qt.TransformationMode.SmoothTransformation)
    return _fit_on_canvas(content, dpi)


def label_pages(pdf_path, article="", dpi=LABEL_DPI, crop=True, watermark=True):
    """Retourne les images 10 × 15 cm d'un PDF de bordereau (une par étiquette du PDF).

    Avec crop=True (défaut), seul le cadre de chaque étiquette est rendu (directement à `dpi`,
    sans rasteriser toute la page A4) ; une page contenant plusieurs étiquettes produit
    plusieurs images. Sans cadre détecté, la page est rendue à FALLBACK_DPI au plus puis
    recadrée de ses marges blanches. Avec crop=False, la page entière est ajustée telle quelle.
    Lève une exception si le PDF est illisible (l'appelant décide de l'ignorer).
    """
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    pages = []
    try:
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                page_w, page_h = page.get_size()
                try:
                    rotation = int(page.get_rotation()) % 360
                except Exception:
                    rotation = 0
                regions = []
                angles = {}
                if crop and rotation == 0:
                    regions = _reading_order(_label_candidate_regions(page))
                    for rect in regions:
                        # cadre en paysage (Chronopost) : quart de tour pour le remettre en portrait
                        angles[rect] = -90 if (rect[2] - rect[0]) > (rect[3] - rect[1]) else 0
                canvases = []
                for rect in regions:
                    image = _render_region(page, rect, page_w, page_h, dpi)
                    if image is not None:
                        canvases.append(_region_image_to_canvas(image, angles[rect], dpi))
                if not canvases:
                    # repli : la page entière, à une résolution plafonnée pour limiter la mémoire
                    fb_dpi = min(dpi, FALLBACK_DPI)
                    bitmap = page.render(scale=fb_dpi / 72.0)
                    try:
                        rendered = _bitmap_to_image(bitmap)
                    finally:
                        bitmap.close()
                    canvases = [_sheet_to_canvas(rendered, dpi=dpi, crop=crop)]
            finally:
                page.close()
            for canvas in canvases:
                if watermark:
                    draw_watermark(canvas, article, dpi=dpi)
                pages.append(canvas)
    finally:
        pdf.close()
    return pages


def render_labels(jobs, watermark=True, dpi=LABEL_DPI, crop=True):
    """Rend des bordereaux en images 10 × 15 cm sans rien imprimer (aperçu avant impression).

    `jobs` : couples (chemin du PDF, nom de l'article). Renvoie (images, nombre de PDF
    illisibles). Chaque PDF peut produire plusieurs images (plusieurs pages ou plusieurs
    étiquettes sur une page) ; les transformations sont les mêmes que pour l'impression.
    """
    images = []
    ignored = 0
    for path, article in jobs or []:
        if not path:
            continue
        try:
            pages = label_pages(path, article, dpi=dpi, crop=crop, watermark=watermark)
        except Exception:
            ignored += 1
            continue
        images.extend(pages)
    return images, ignored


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
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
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
                view = painter.viewport()
                page_img = canvas
                if canvas.size() != view.size():
                    # réduction soignée (600 dpi → 203 dpi du pilote Y41BT, ou PDF de contrôle)
                    page_img = canvas.scaled(view.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation)
                painter.drawImage(view.topLeft(), page_img)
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
