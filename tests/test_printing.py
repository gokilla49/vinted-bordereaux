"""Tests de l'impression des bordereaux : rendu 10 × 15 cm, filigrane, choix d'imprimante.

Les impressions réelles ne sont jamais lancées : la sortie est dirigée vers un PDF temporaire
(`output_path`) dont on vérifie le format des pages et le contenu.
"""
from PySide6.QtCore import QRect, QSizeF
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter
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
