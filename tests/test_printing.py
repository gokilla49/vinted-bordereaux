"""Tests de l'impression des bordereaux : rendu 10 × 15 cm, filigrane, choix d'imprimante.

Les impressions réelles ne sont jamais lancées : la sortie est dirigée vers un PDF temporaire
(`output_path`) dont on vérifie le format des pages et le contenu.
"""
from PySide6.QtCore import QRect, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPageSize, QPainter, QPdfWriter, QPen
from pypdf import PdfReader

from tests.helpers import add_account, make_label
from vinted import printing, storage
from vinted.ui import actions


def _make_label_pdf(path, width_mm=210, height_mm=297, dpi=150):
    """PDF synthétique : un faux bordereau (cadre, barres noires, texte) dans le coin d'une page."""
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QSizeF(width_mm, height_mm), QPageSize.Unit.Millimeter))
    writer.setResolution(dpi)
    painter = QPainter(writer)
    w, h = writer.width(), writer.height()
    painter.fillRect(0, 0, w, h, QColor("white"))
    lw, lh = int(w * 0.62), int(h * 0.40)
    painter.setPen(QColor("black"))
    painter.drawRect(30, 30, lw, lh)
    painter.fillRect(60, 60, lw - 60, max(8, int(lh * 0.12)), QColor("black"))
    painter.fillRect(60, 30 + lh - max(10, int(lh * 0.2)), max(40, int(lw * 0.4)),
                     max(8, int(lh * 0.14)), QColor("black"))
    painter.end()
    return path


def _page_pdf(path, width_mm=210, height_mm=297, dpi=150):
    """Page PDF blanche prête à dessiner ; renvoie (writer, painter, pixels par mm)."""
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QSizeF(width_mm, height_mm), QPageSize.Unit.Millimeter))
    writer.setResolution(dpi)
    painter = QPainter(writer)
    painter.fillRect(0, 0, writer.width(), writer.height(), QColor("white"))
    return writer, painter, dpi / 25.4


def _diff_bbox(a, b, top=0, bottom=None):
    """Boîte englobante des pixels qui diffèrent entre deux images (utile pour le filigrane)."""
    ga = a.convertToFormat(QImage.Format.Format_Grayscale8)
    gb = b.convertToFormat(QImage.Format.Format_Grayscale8)
    w = min(ga.width(), gb.width())
    h = min(ga.height(), gb.height())
    bpl_a, bpl_b = ga.bytesPerLine(), gb.bytesPerLine()
    data_a, data_b = bytes(ga.constBits()), bytes(gb.constBits())
    end = h if bottom is None else min(bottom, h)
    x0, x1, y0, y1 = w, -1, h, -1
    for y in range(max(0, top), end):
        ra = data_a[y * bpl_a:y * bpl_a + w]
        rb = data_b[y * bpl_b:y * bpl_b + w]
        if ra == rb:
            continue
        for x in range(w):
            if ra[x] != rb[x]:
                x0, x1 = min(x0, x), max(x1, x)
        y0, y1 = min(y0, y), max(y1, y)
    if x1 < 0:
        return None
    return QRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1)


def test_resolve_printer_prefers_stored_then_labels(monkeypatch):
    monkeypatch.setattr(printing, "available_printers",
                        lambda: ["Microsoft Print to PDF", "Y41BT Label"])
    monkeypatch.setattr(printing, "default_printer_name", lambda: "Microsoft Print to PDF")
    assert printing.resolve_printer("") == "Y41BT Label"
    assert printing.resolve_printer("Microsoft Print to PDF") == "Microsoft Print to PDF"
    assert printing.resolve_printer("y41bt label") == "Y41BT Label"
    assert printing.resolve_printer("Imprimante disparue") == "Y41BT Label"

    monkeypatch.setattr(printing, "available_printers", lambda: ["HP LaserJet"])
    monkeypatch.setattr(printing, "default_printer_name", lambda: "HP LaserJet")
    assert printing.resolve_printer("") == "HP LaserJet"

    monkeypatch.setattr(printing, "available_printers", lambda: [])
    assert printing.resolve_printer("Y41BT Label") == ""

    assert printing.is_label_printer("Y41BT Label")
    assert printing.is_label_printer("Étiquettes Dymo")
    assert not printing.is_label_printer("Microsoft Print to PDF")


def test_label_page_is_10x15_and_watermark_is_discreet(qapp, tmp_path):
    src = _make_label_pdf(tmp_path / "a4.pdf")
    pages = printing.label_pages(src, article="Robe fleurie taille M", dpi=300)
    assert len(pages) == 1
    img = pages[0]
    assert (img.width(), img.height()) == (1181, 1772)  # 100 × 150 mm à 300 dpi

    plain = printing.label_pages(src, article="", dpi=300)[0]
    box = printing.content_bbox(plain)
    assert box is not None
    # le bordereau recadré de ses marges blanches remplit la largeur de l'étiquette
    assert box.width() >= int(img.width() * 0.97)

    # le filigrane n'apparaît que dans la bande du bas, côté gauche
    strip_top = img.height() - 160
    diff = _diff_bbox(img, plain, top=strip_top)
    assert diff is not None
    assert diff.left() < img.width() // 2
    assert diff.top() >= strip_top - 1
    # tout ce qui est au-dessus de la bande du bas est identique
    assert _diff_bbox(img, plain, bottom=strip_top - 2) is None


def test_watermark_elides_long_names_and_skips_empty_article(qapp):
    blank = QImage(1181, 1772, QImage.Format.Format_RGB32)
    blank.fill(QColor("white"))
    printing.draw_watermark(blank, "   ", dpi=300)
    assert printing.content_bbox(blank) is None

    long_img = blank.copy()
    printing.draw_watermark(long_img, "Un nom d'article extrêmement long " * 10, dpi=300)
    box = printing.content_bbox(long_img)
    assert box is not None
    margin = int(round(300 * printing.WATERMARK_MARGIN_MM / 25.4))
    pad = max(2, int(round(0.012 * max(blank.width(), blank.height()))))
    # content_bbox élargit la boîte d'une marge de sécurité : le texte reste dans les marges
    assert box.left() >= margin - pad - 2
    assert box.right() <= blank.width() - margin + pad + 2
    assert box.top() > blank.height() - 200


def test_watermark_never_covers_ink_and_finds_empty_space(qapp):
    img = QImage(1181, 1772, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.fillRect(0, 0, 1181, 1400, QColor("black"))          # toute la moitié haute est occupée
    p.fillRect(400, 1500, 400, 200, QColor("black"))        # bloc noir au milieu du bas
    p.fillRect(0, 1650, 300, 122, QColor("black"))          # coin bas gauche occupé
    p.end()
    before = img.copy()
    printing.draw_watermark(img, "Robe fleurie taille M", dpi=300)
    assert img != before
    diff = _diff_bbox(img, before)
    assert diff is not None
    # chaque pixel modifié par le filigrane était blanc avant : aucune encre n'est recouverte
    gb = before.convertToFormat(QImage.Format.Format_Grayscale8)
    ga = img.convertToFormat(QImage.Format.Format_Grayscale8)
    bpl_b, bpl_a = gb.bytesPerLine(), ga.bytesPerLine()
    db, da = bytes(gb.constBits()), bytes(ga.constBits())
    changed = 0
    for y in range(diff.top(), diff.bottom() + 1):
        for x in range(diff.left(), diff.right() + 1):
            if db[y * bpl_b + x] != da[y * bpl_a + x]:
                assert db[y * bpl_b + x] >= 245, (x, y, db[y * bpl_b + x])
                changed += 1
    assert changed > 0
    assert img.pixelColor(100, 1700) == QColor("black")


def test_watermark_skips_when_no_empty_space(qapp):
    img = QImage(320, 480, QImage.Format.Format_RGB32)
    img.fill(QColor("black"))
    before = img.copy()
    printing.draw_watermark(img, "Robe fleurie", dpi=300)
    assert img == before  # mieux vaut pas de filigrane que d'écrire sur l'imprimé


def test_print_rendering_uses_high_resolution(qapp, tmp_path):
    src = _make_label_pdf(tmp_path / "a4.pdf")
    pages = printing.label_pages(src, watermark=False)  # résolution par défaut = impression
    assert printing.LABEL_DPI >= 600
    cw, ch = printing._canvas_size(printing.LABEL_DPI)
    assert (cw, ch) == (2362, 3543)  # 100 × 150 mm à 600 dpi
    assert (pages[0].width(), pages[0].height()) == (cw, ch)


def test_print_labels_writes_10x15_pdf_pages(qapp, tmp_path, monkeypatch):
    p1 = _make_label_pdf(tmp_path / "a.pdf", 210, 297)
    p2 = _make_label_pdf(tmp_path / "b.pdf", 100, 150)
    # même sans imprimante installée, la sortie PDF (tests / vérification) fonctionne
    monkeypatch.setattr(printing, "available_printers", lambda: [])

    out = tmp_path / "out.pdf"
    ok, msg, pages = printing.print_labels(
        [(p1, "Robe fleurie"), (p2, "Chaussures")], output_path=out)
    assert ok and pages == 2 and "2 bordereau(x)" in msg
    reader = PdfReader(str(out))
    assert len(reader.pages) == 2
    for page in reader.pages:
        w_mm = float(page.mediabox.width) / 72 * 25.4
        h_mm = float(page.mediabox.height) / 72 * 25.4
        assert abs(w_mm - 100) < 1.5, w_mm
        assert abs(h_mm - 150) < 1.5, h_mm

    out_no_wm = tmp_path / "nowm.pdf"
    ok, _, pages = printing.print_labels([(p1, "Robe fleurie")], output_path=out_no_wm,
                                         watermark=False)
    assert ok and pages == 1
    assert out.read_bytes() != out_no_wm.read_bytes()  # le filigrane modifie bien la page

    ok, msg, pages = printing.print_labels(
        [(p1, "Robe"), (tmp_path / "absent.pdf", "X")], output_path=tmp_path / "part.pdf")
    assert ok and pages == 1 and "1 PDF illisible" in msg

    ok, msg, pages = printing.print_labels([(tmp_path / "absent.pdf", "X")],
                                           output_path=tmp_path / "none.pdf")
    assert not ok and pages == 0
    ok, msg, pages = printing.print_labels([], output_path=tmp_path / "x.pdf")
    assert not ok and pages == 0
    # sans sortie PDF et sans imprimante : message clair, aucune page
    ok, msg, pages = printing.print_labels([(p1, "Robe")], printer_name="", output_path=None)
    assert not ok and pages == 0 and "Aucune imprimante" in msg


def test_actions_print_labels_uses_pdf_and_article(qapp, tmp_path):
    db = storage.db_load()
    add_account(db)
    storage.PDFS.mkdir(parents=True, exist_ok=True)
    _make_label_pdf(storage.PDFS / "l1.pdf")
    _make_label_pdf(storage.PDFS / "l2.pdf")
    db["labels"]["l1"] = make_label("l1", article="Robe fleurie", pdf="l1.pdf")
    db["labels"]["l2"] = make_label("l2", article="Chaussures", pdf="l2.pdf")
    db["labels"]["l3"] = make_label("l3", article="Sans PDF", pdf="absent.pdf")
    storage.db_save(db)

    out = tmp_path / "sel.pdf"
    ok, msg, pages = actions.print_labels(["l1", "l2"], output_path=out)
    assert ok and pages == 2 and "2 bordereau(x)" in msg
    assert len(PdfReader(str(out)).pages) == 2

    out_no_wm = tmp_path / "sel-nowm.pdf"
    ok, _, _ = actions.print_labels(["l1", "l2"], watermark=False, output_path=out_no_wm)
    assert ok and out.read_bytes() != out_no_wm.read_bytes()

    ok, msg, pages = actions.print_labels(["l3"], output_path=tmp_path / "x.pdf")
    assert not ok and pages == 0 and "Aucun PDF" in msg
    ok, msg, pages = actions.print_labels([], output_path=tmp_path / "y.pdf")
    assert not ok and pages == 0


def test_label_region_extraction_mondial_relay_like(qapp, tmp_path):
    """A4 portrait : étiquette 100 × 150 mm en haut à gauche + fiche destinataire à droite."""
    path = tmp_path / "mondial-relay.pdf"
    writer, p, k = _page_pdf(path, 210, 297, 150)
    p.setPen(QPen(QColor("black"), 2))
    p.drawRect(QRectF(7 * k, 7 * k, 100 * k, 150 * k))            # cadre du bordereau à garder
    p.fillRect(QRectF(20 * k, 20 * k, 70 * k, 15 * k), QColor("black"))
    p.setFont(QFont("Segoe UI", 14))
    p.drawText(QRectF(15 * k, 45 * k, 80 * k, 20 * k),
               Qt.AlignmentFlag.AlignLeft, "BORDEREAU TEST")
    p.drawRect(QRectF(122 * k, 30 * k, 78 * k, 45 * k))           # fiche destinataire (à écarter)
    p.fillRect(QRectF(130 * k, 100 * k, 60 * k, 60 * k), QColor("black"))
    p.end()

    pages = printing.label_pages(path, dpi=300, watermark=False)
    assert len(pages) == 1
    img = pages[0]
    assert (img.width(), img.height()) == (1181, 1772)
    box = printing.content_bbox(img)
    # le bordereau 100 × 150 remplit l'étiquette ; la fiche de droite ne doit pas rétrécir le rendu
    assert box is None or (box.width() >= int(img.width() * 0.97)
                           and box.height() >= int(img.height() * 0.92))


def test_label_region_extraction_colissimo_like(qapp, tmp_path):
    """A4 paysage : grands panneaux 135 × 188 mm, étiquette utile 100,5 × 120,5 mm à gauche."""
    path = tmp_path / "colissimo.pdf"
    writer, p, k = _page_pdf(path, 297, 210, 150)
    p.setPen(QPen(QColor("black"), 2))
    p.drawRect(QRectF(5.5 * k, 10 * k, 135 * k, 188 * k))         # pochette (trop grande)
    p.drawRect(QRectF(153.5 * k, 10 * k, 135 * k, 188 * k))       # notice (trop grande)
    p.drawRect(QRectF(19.8 * k, 31.8 * k, 100.5 * k, 120.5 * k))  # cadre du bordereau
    p.fillRect(QRectF(30 * k, 45 * k, 70 * k, 15 * k), QColor("black"))
    p.setFont(QFont("Segoe UI", 14))
    p.drawText(QRectF(28 * k, 80 * k, 85 * k, 12 * k),
               Qt.AlignmentFlag.AlignLeft, "COLISSIMO TEST")
    p.fillRect(QRectF(170 * k, 60 * k, 90 * k, 90 * k), QColor("black"))  # gros bloc dans la notice
    p.end()

    pages = printing.label_pages(path, dpi=300, watermark=False)
    assert len(pages) == 1
    img = pages[0]
    box = printing.content_bbox(img)
    assert box is not None
    # étiquette 100,5 × 120,5 mm : pleine largeur, ~80 % de la hauteur, centrée verticalement
    assert box.width() >= int(img.width() * 0.97)
    assert int(img.height() * 0.75) <= box.height() <= int(img.height() * 0.86)


def test_label_region_extraction_rotates_landscape_label(qapp, tmp_path):
    """A4 portrait type Chronopost : cadre paysage en bas, contenu tourné d'un quart de tour."""
    path = tmp_path / "chronopost.pdf"
    writer, p, k = _page_pdf(path, 210, 297, 150)
    p.setPen(QPen(QColor("black"), 2))
    p.drawRect(QRectF(20 * k, 20 * k, 95 * k, 72 * k))            # notice en haut (plus petite)
    p.setFont(QFont("Segoe UI", 14))
    p.drawText(QRectF(25 * k, 26 * k, 80 * k, 12 * k),
               Qt.AlignmentFlag.AlignLeft, "AIDE-MEMOIRE")
    rx, ry, rw = 32 * k, 181 * k, 145 * k
    lw, lh = 109 * k, 143 * k
    p.save()
    p.translate(rx + rw, ry)
    p.rotate(90)                                                   # contenu tourné dans la page
    p.drawRect(QRectF(0, 0, lw, lh))
    p.fillRect(QRectF(2 * k, 2 * k, 18 * k, 18 * k), QColor("black"))  # repère en haut à gauche
    p.setFont(QFont("Segoe UI", 16))
    p.drawText(QRectF(20 * k, 80 * k, 85 * k, 15 * k),
               Qt.AlignmentFlag.AlignLeft, "BORDEREAU CHRONO")
    p.restore()
    p.end()

    pages = printing.label_pages(path, dpi=300, watermark=False)
    assert len(pages) == 1
    img = pages[0]
    assert (img.width(), img.height()) == (1181, 1772)
    # après remise en portrait, le repère est en haut à gauche (et pas en haut à droite)
    assert _dark(img, 100, 230)
    assert not _dark(img, img.width() - 100, 230)
    # la notice du haut de page n'est pas imprimée
    assert not _dark(img, img.width() // 2, 30)


def _dark(image, x, y):
    c = image.pixelColor(x, y)
    return c.red() < 100 and c.green() < 100 and c.blue() < 100


def test_label_region_extraction_multiple_labels_on_one_page(qapp, tmp_path):
    """Deux étiquettes 90 × 135 mm côte à côte sur une page A4 : deux pages 10 × 15 cm."""
    path = tmp_path / "multi.pdf"
    writer, p, k = _page_pdf(path, 297, 210, 150)
    p.setPen(QPen(QColor("black"), 2))
    for i, x in enumerate((10, 120)):
        p.drawRect(QRectF(x * k, 20 * k, 90 * k, 135 * k))
        p.fillRect(QRectF((x + 8) * k, 30 * k, 60 * k, 12 * k), QColor("black"))
        p.setFont(QFont("Segoe UI", 14))
        p.drawText(QRectF((x + 8) * k, 60 * k, 75 * k, 12 * k),
                   Qt.AlignmentFlag.AlignLeft, f"ETIQUETTE {i + 1}")
    p.end()

    pages = printing.label_pages(path, dpi=300, watermark=False)
    assert len(pages) == 2
    for img in pages:
        assert (img.width(), img.height()) == (1181, 1772)
        box = printing.content_bbox(img)
        assert box is None or (box.width() >= int(img.width() * 0.97)
                               and box.height() >= int(img.height() * 0.92))


def test_preview_labels_returns_cropped_10x15_pages(qapp, tmp_path):
    db = storage.db_load()
    add_account(db)
    storage.PDFS.mkdir(parents=True, exist_ok=True)
    _make_label_pdf(storage.PDFS / "l1.pdf")
    _make_label_pdf(storage.PDFS / "l2.pdf")
    db["labels"]["l1"] = make_label("l1", article="Robe fleurie", pdf="l1.pdf")
    db["labels"]["l2"] = make_label("l2", article="Chaussures", pdf="l2.pdf")
    db["labels"]["l3"] = make_label("l3", article="Sans PDF", pdf="absent.pdf")
    storage.db_save(db)
    expected = (int(round(100 / 25.4 * 120)), int(round(150 / 25.4 * 120)))

    # l'aperçu rend les mêmes pages recadrées que l'impression, à la résolution demandée
    ok, msg, images = actions.preview_labels(["l1", "l2"], watermark=True, dpi=120)
    assert ok and len(images) == 2 and "2 page(s) prête(s)" in msg
    for img in images:
        assert (img.width(), img.height()) == expected

    ok, _, plain = actions.preview_labels(["l1", "l2"], watermark=False, dpi=120)
    assert ok and plain[0] != images[0]  # le nom de l'article est bien dans l'aperçu
    ok, _, hd = actions.preview_labels(["l1", "l2"])  # résolution par défaut de l'aperçu
    assert ok and (hd[0].width(), hd[0].height()) == (1181, 1772)  # 300 dpi, aperçu net

    ok, msg, images = actions.preview_labels(["l1", "l3"], watermark=True, dpi=120)
    assert ok and len(images) == 1 and "1 bordereau(x) sans PDF lisible ignoré(s)" in msg

    ok, msg, images = actions.preview_labels(["l3"], watermark=True, dpi=120)
    assert not ok and images == [] and "Aucun PDF" in msg
    ok, msg, images = actions.preview_labels([], watermark=True, dpi=120)
    assert not ok and images == []
