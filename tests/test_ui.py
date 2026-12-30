"""Tests d'interface native (Qt hors écran) : liste virtualisée, ventes, réglages, suivi, tray."""
import json
import time
from datetime import datetime, timedelta
from unittest import mock

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFormLayout, QLineEdit,
                               QSpinBox)

from tests.helpers import add_account, make_completed, make_label, make_sale
from vinted import APP_VERSION, accounts, autosync, services, storage, updates, vinted_api
from vinted.ui import theme


@pytest.fixture()
def ui_app(qapp):
    theme.apply(qapp)
    yield qapp


def wait_until(app, cond, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class DummyTray:
    def __init__(self):
        self.msgs = []

    def showMessage(self, *args):
        self.msgs.append(args)


def test_labels_view_flat_model_and_clicks(ui_app):
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    deadline=now + timedelta(hours=20))
    db["labels"]["l2"] = make_label("l2", article="PULL ROUGE", transaction="t2",
                                    deadline=now + timedelta(hours=21))
    db["labels"]["l3"] = make_label("l3", article="CHAUSSURES", transaction="t3",
                                    deadline=now + timedelta(days=5))
    storage.db_save(db)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win.resize(1100, 700)
    win.show()
    ui_app.processEvents()
    view = win.view
    view.doItemsLayout()
    ui_app.processEvents()
    items = view._model.items
    kinds = [it["type"] for it in items]
    assert kinds.count("category") == 2 and kinds.count("row") == 3
    grp = next(it for it in items if it["type"] == "group" and it["count"] == 2)
    gi = items.index(grp)
    grect = view.visualRect(view._model.index(gi))
    glay = view._delegate._group_metrics(grp, grect.width(), grect.left(), grect.top())
    captured = []
    view.on_merge = lambda ids: captured.append(ids)
    assert view._activate(view._hit(glay["merge"].center()))
    assert captured == [["l1", "l2"]]

    ri = next(i for i, it in enumerate(items) if it["type"] == "row" and it["row"]["id"] == "l1")
    rrect = view.visualRect(view._model.index(ri))
    rlay = view._delegate._row_metrics(items[ri]["row"], rrect.width(), rrect.left(), rrect.top())
    assert view._activate(view._hit(rlay["check"].center()))
    ui_app.processEvents()
    assert "l1" in view.selected and win.sel_label.text() == "1 bordereau sélectionné"
    win._force_quit = True
    win.close()


def test_sidebar_navigation_responsive_and_category_filter(ui_app):
    now = datetime.now()
    db = storage.db_load()
    add_account(db, "demo_a", label="Vinted A")
    add_account(db, "demo_b", label="Vinted B", user="b@example.fr")
    db["labels"]["urgent"] = make_label("urgent", article="PULL", account="demo_a", transaction="t1",
                                        deadline=now + timedelta(hours=20))
    db["labels"]["send"] = make_label("send", article="ROBE", account="demo_b", transaction="t2",
                                      deadline=now + timedelta(days=5))
    db["labels"]["done"] = make_label("done", article="VESTE", account="demo_a", transaction="t3",
                                      mail_date=now - timedelta(hours=1))
    make_completed(db, "t3", 30.0, when=now - timedelta(hours=1))
    storage.db_save(db)

    import vinted.ui.main_window as mw
    from vinted import sales as vinted_sales
    from vinted.ui import sidebar as sidebar_mod

    win = mw.MainWindow()
    win.resize(1280, 800)
    win.show()
    ui_app.processEvents()
    assert win.minimumWidth() == 760 and win.minimumHeight() == 560
    assert win.sidebar.collapsed is False and win.sidebar.width() == sidebar_mod.EXPANDED_WIDTH
    assert not win.import_btn.isHidden() and not win.track_btn.isHidden() and win.more_btn.isHidden()
    assert win.page_title.text() == "Bordereaux"
    # « & » doublé dans le bouton de navigation (sinon Qt le transforme en raccourci clavier)
    assert win.sidebar._nav[1][0].text() == "Ventes && bénéfices"
    assert win.account_box.minimumWidth() >= 180 and win.sort.minimumWidth() >= 180

    # navigation par la barre latérale
    win.sidebar._nav[1][0].click()
    ui_app.processEvents()
    assert win.stack.currentIndex() == 1 and win.page_title.text() == "Ventes & bénéfices"
    assert not win.sync_days.isHidden() and win.toolbar.isHidden() and win.strip.isHidden()
    assert win.sort.currentText() == "Plus urgent"
    assert win.sync_btn.text() == "Synchroniser les mails"

    # 1100 px : barre latérale déjà repliée, sinon le titre et les actions se chevauchent
    win.resize(1100, 700)
    ui_app.processEvents()
    assert win.sidebar.collapsed is True and win.sidebar.width() == sidebar_mod.COLLAPSED_WIDTH
    assert win.sync_btn.text() == "Synchroniser"

    # repli en fenêtre étroite : barre latérale en icônes, actions secondaires dans ⋯
    win.resize(860, 700)
    ui_app.processEvents()
    assert win.sidebar.collapsed is True and win.sidebar.width() == sidebar_mod.COLLAPSED_WIDTH
    assert win.sidebar._nav[1][0].text() == ""
    assert win.import_btn.isHidden() and win.track_btn.isHidden() and not win.more_btn.isHidden()
    assert win.page_sub.isHidden() and win.sel_label.isHidden()

    # retour Bordereaux + filtre par chip de catégorie
    win.sidebar._nav[0][0].click()
    ui_app.processEvents()
    assert win.stack.currentIndex() == 0 and win.page_title.text() == "Bordereaux"
    assert win.sync_days.isHidden() and not win.toolbar.isHidden()
    assert sum(1 for it in win.view._model.items if it["type"] == "row") == 3
    win.strip._buttons[vinted_sales.LAB_FINISHED].click()
    ui_app.processEvents()
    assert win.view.category == vinted_sales.LAB_FINISHED
    ids = [it["row"]["id"] for it in win.view._model.items if it["type"] == "row"]
    assert ids == ["done"], ids
    win.strip._buttons[vinted_sales.LAB_FINISHED].click()
    ui_app.processEvents()
    assert win.view.category == ""
    assert sum(1 for it in win.view._model.items if it["type"] == "row") == 3

    # re-agrandir : la barre latérale se déploie et les boutons reviennent
    win.resize(1280, 800)
    ui_app.processEvents()
    assert win.sidebar.collapsed is False
    assert not win.import_btn.isHidden() and win.more_btn.isHidden()
    win._force_quit = True
    win.close()


def test_sales_page_kpi_filters_and_cost_edit(ui_app):
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    mail_date=now - timedelta(days=1), deadline=now + timedelta(days=3))
    make_completed(db, "t1", 20.0, when=now - timedelta(days=1))
    db["sales"]["s1"] = make_sale("s1", article="PULL ROUGE", price=20.0,
                                  sold_at=now - timedelta(days=2), cost_purchase=5.0)
    db["sales"]["s2"] = make_sale("s2", article="ROBE", price=30.0, sold_at=now - timedelta(days=1))
    db["sales"]["s3"] = make_sale("s3", article="MANTEAU", price=40.0, sold_at=now - timedelta(days=20))
    storage.db_save(db)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    ui_app.processEvents()
    page = win.sales_page
    assert page.kpi["ca"][2].text() == "20,00\u00a0€"
    assert page.kpi["costs"][2].text() == "5,00\u00a0€"
    assert page.kpi["profit"][2].text() == "15,00\u00a0€"
    assert page.kpi["count"][2].text() == "1"
    assert page.kpi["pending"][2].text() == "1"
    assert page.kpi["cancelled"][2].text() == "1"

    ids = [r["id"] for r in page._visible]
    assert ids == ["s2", "s1"]
    i1 = ids.index("s1")
    page.table.item(i1, 5).setText("7,5")  # livraison
    ui_app.processEvents()
    assert storage.db_load()["sales"]["s1"]["cost_shipping"] == 7.5
    assert page.kpi["profit"][2].text() == "7,50\u00a0€"
    page.table.item(i1, 5).setText("-3")  # refusée
    assert storage.db_load()["sales"]["s1"]["cost_shipping"] == 7.5
    assert "invalide" in page.info.text().lower()

    page._set_filter("cancel")
    assert [r["id"] for r in page._visible] == ["s3"]
    win._force_quit = True
    win.close()


def test_sales_table_editable_cells_visible_when_row_selected(ui_app):
    """Sur une ligne sélectionnée, les cases coût/date restent visibles et cliquables."""
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    mail_date=now - timedelta(days=1), deadline=now + timedelta(days=3))
    make_completed(db, "t1", 20.0, when=now - timedelta(days=1))
    db["sales"]["s1"] = make_sale("s1", article="PULL ROUGE", price=20.0,
                                  sold_at=now - timedelta(days=2))
    storage.db_save(db)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win.resize(1320, 900)
    win.show()
    win._show_page(1)
    for _ in range(6):
        ui_app.processEvents()
    page = win.sales_page
    page.table.selectRow(0)
    for _ in range(4):
        ui_app.processEvents()

    # La case « Coût d'achat » garde le fond de la carte (champ visible) malgré la sélection.
    rect = page.table.visualRect(page.table.model().index(0, 4))
    field = rect.adjusted(5, 7, -5, -7)
    img = page.table.viewport().grab().toImage()
    ratio = img.devicePixelRatio()
    pt = QPoint(field.left() + 10, field.center().y())
    color = img.pixelColor(int(pt.x() * ratio), int(pt.y() * ratio)).name().lower()
    assert color == page.colors["card"].lower(), (color, page.colors["card"])

    # Un simple clic dans la case ouvre directement l'éditeur.
    QTest.mouseClick(page.table.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, rect.center())
    for _ in range(4):
        ui_app.processEvents()
    assert page.table.state() == QAbstractItemView.State.EditingState
    editor = page.table.focusWidget()
    assert isinstance(editor, QLineEdit)
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    ui_app.processEvents()
    win._force_quit = True
    win.close()


def test_sales_top_card_uses_card_background(ui_app):
    """La carte « Meilleurs articles » ne doit pas laisser apparaître un fond carré du thème."""
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    mail_date=now - timedelta(days=1), deadline=now + timedelta(days=3))
    make_completed(db, "t1", 20.0, when=now - timedelta(days=1))
    db["sales"]["s1"] = make_sale("s1", article="PULL ROUGE", price=20.0,
                                  sold_at=now - timedelta(days=2), cost_purchase=5.0)
    storage.db_save(db)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win.resize(1320, 900)
    win.show()
    win._show_page(1)
    for _ in range(8):
        ui_app.processEvents()
    page = win.sales_page
    card = page._low_cards[0]
    top = page.top_box
    assert top.layout().count() >= 2  # un article + le ressort
    point = top.mapTo(card, QPoint(max(4, top.width() - 8), max(4, top.height() - 8)))
    img = card.grab().toImage()
    ratio = img.devicePixelRatio()
    color = img.pixelColor(int(point.x() * ratio), int(point.y() * ratio)).name().lower()
    assert color == page.colors["card"].lower(), (color, page.colors["card"], page.colors["bg"])
    assert color != page.colors["bg"].lower()
    win._force_quit = True
    win.close()


def test_labels_list_tall_layout_and_empty_state(ui_app):
    """Liste : mode 2 étages en fenêtre étroite, boutons à icônes cliquables, états vides illustrés."""
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    deadline=now + timedelta(hours=20))
    db["labels"]["l2"] = make_label("l2", article="CHAUSSURES", transaction="t2",
                                    deadline=now + timedelta(days=5))
    storage.db_save(db)

    import vinted.ui.main_window as mw
    from vinted import sales as vinted_sales

    win = mw.MainWindow()
    win.resize(800, 720)  # étroit : barre latérale repliée, lignes en carte 2 étages
    win.show()
    ui_app.processEvents()
    view = win.view
    view.doItemsLayout()
    ui_app.processEvents()

    def first_row():
        for i, it in enumerate(view._model.items):
            if it["type"] == "row":
                return i, it
        raise AssertionError("aucune ligne")

    ri, item = first_row()
    rect = view.visualRect(view._model.index(ri))
    lay = view._delegate._row_metrics(item["row"], rect.width(), rect.left(), rect.top())
    assert lay["tall"] is True, "fenêtre étroite : carte sur 2 étages attendue"
    assert lay["buttons"]["open"].top() > lay["track_rect"].top()
    assert lay["buttons"]["sent"].bottom() <= lay["card"].bottom()
    hit = view._hit(lay["buttons"]["sent"].center())
    assert hit == ("action", "sent", item["row"]["id"]), hit
    view._activate(hit)
    ui_app.processEvents()
    assert storage.db_load()["labels"][item["row"]["id"]].get("manual_sent_at")

    # fenêtre large : retour au mode « une ligne », boutons à droite du texte
    win.resize(1280, 820)
    ui_app.processEvents()
    view.doItemsLayout()
    ui_app.processEvents()
    ri, item = first_row()
    rect = view.visualRect(view._model.index(ri))
    lay = view._delegate._row_metrics(item["row"], rect.width(), rect.left(), rect.top())
    assert lay["tall"] is False
    assert lay["buttons"]["open"].left() > lay["track_rect"].left()
    assert view._hit(lay["check"].center()) == ("toggle", item["row"]["id"])

    # états vides illustrés
    view.set_category(vinted_sales.LAB_CANCELLED)
    empties = [it for it in view._model.items if it["type"] == "empty"]
    assert empties and empties[0]["icon"] == "layers" and "catégorie" in empties[0]["title"].lower()
    view.set_category("")
    view.set_query("introuvable-xyz")
    empties = [it for it in view._model.items if it["type"] == "empty"]
    assert empties and empties[0]["icon"] == "search" and empties[0]["title"] == "Aucun résultat"
    view.set_query("")
    win._force_quit = True
    win.close()


def test_spinbox_up_increments_and_down_decrements(ui_app):
    """Les boutons du compteur ne doivent pas être inversés ni se chevaucher (thème QSS)."""
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setValue(10)
    spin.setMinimumWidth(150)
    spin.show()
    ui_app.processEvents()
    h = spin.height()
    QTest.mouseClick(spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(spin.width() - 12, 8))
    ui_app.processEvents()
    assert spin.value() == 11, "le bouton du haut doit augmenter"
    QTest.mouseClick(spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(spin.width() - 12, h - 8))
    ui_app.processEvents()
    assert spin.value() == 10, "le bouton du bas doit diminuer"
    assert h >= 36
    spin.close()


def test_sales_page_responsive_layouts_and_table(ui_app):
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    mail_date=now - timedelta(days=1), deadline=now + timedelta(days=3))
    make_completed(db, "t1", 20.0, when=now - timedelta(days=1))
    db["sales"]["s1"] = make_sale("s1", article="PULL ROUGE", price=20.0,
                                  sold_at=now - timedelta(days=2), cost_purchase=5.0)
    db["sales"]["s2"] = make_sale("s2", article="ROBE", price=30.0, sold_at=now - timedelta(days=1))
    db["sales"]["s3"] = make_sale("s3", article="MANTEAU", price=40.0, sold_at=now - timedelta(days=20))
    storage.db_save(db)

    import vinted.ui.main_window as mw

    def settle():
        for _ in range(4):
            ui_app.processEvents()

    def pos(grid, widget):
        return grid.getItemPosition(grid.indexOf(widget))[:2]

    win = mw.MainWindow()
    win.resize(1320, 900)
    win.show()
    win._show_page(1)
    settle()
    page = win.sales_page
    assert page._bp["kpi"] == 5 and page._bp["charts"] == 2
    assert page._bp["insights"] == 2 and page._bp["table_narrow"] is False
    assert pos(page.kpi_grid, page.kpi["ca"][0]) == (0, 0)
    assert pos(page.kpi_grid, page.kpi["count"][0]) == (0, 4)
    assert pos(page.kpi_grid, page.kpi["avg"][0]) == (1, 0)
    assert pos(page.charts_grid, page._chart_cards[1]) == (0, 1)
    assert not page.table.isColumnHidden(8) and not page.table.isColumnHidden(9)

    # medium (1020) : barre latérale repliée, 3 colonnes KPI, 2 graphiques
    win.resize(1020, 900)
    win._show_page(1)
    settle()
    assert page._bp["kpi"] == 3 and page._bp["charts"] == 2 and page._bp["insights"] == 2
    assert pos(page.kpi_grid, page.kpi["count"][0]) == (1, 1)
    assert pos(page.kpi_grid, page.kpi["avg"][0]) == (1, 2)

    # narrow (800) : 2 colonnes KPI, 1 graphique par ligne, 1 insight par ligne,
    # colonnes secondaires du tableau masquées
    win.resize(800, 900)
    win._show_page(1)
    settle()
    assert page._bp["kpi"] == 2 and page._bp["charts"] == 1
    assert page._bp["insights"] == 1 and page._bp["table_narrow"] is True
    assert pos(page.kpi_grid, page.kpi["avg"][0]) == (2, 1)
    assert pos(page.charts_grid, page._chart_cards[1]) == (1, 0)
    assert page.table.isColumnHidden(8) and page.table.isColumnHidden(9)
    assert not page.table.isColumnHidden(0)
    cards = [page.insights_grid.itemAt(i).widget() for i in range(page.insights_grid.count())]
    assert cards and pos(page.insights_grid, cards[0]) == (0, 0)
    if len(cards) > 1:
        assert pos(page.insights_grid, cards[1]) == (1, 0)

    # retour large : tout se remet en place
    win.resize(1320, 900)
    win._show_page(1)
    settle()
    assert page._bp["kpi"] == 5 and page._bp["charts"] == 2
    assert not page.table.isColumnHidden(8)
    win._force_quit = True
    win.close()


def test_settings_dialog_auto_sync_and_tracking(ui_app):
    db = storage.db_load()
    accounts.upsert_account(db, {"label": "Vinted A", "host": "mail.infomaniak.com", "port": 993,
                                 "user": "a@b.fr", "password": "secret", "folder": "INBOX",
                                 "days": 90, "active": True})
    storage.db_save(db)

    import vinted.ui.settings_dialog as sd

    dlg = sd.SettingsDialog()
    assert not dlg.sync_auto.isChecked()
    assert dlg.sync_interval.value() == autosync.DEFAULT_INTERVAL and not dlg.sync_interval.isEnabled()
    dlg.sync_auto.setChecked(True)
    dlg.sync_interval.setValue(45)
    conf = json.loads(storage.SETTINGS_FILE.read_text(encoding="utf-8"))
    assert conf["mail_sync"] == {"auto": True, "interval_min": 45}
    assert "45 min" in dlg.message.text()

    dlg.track_interval.setValue(30)
    conf = json.loads(storage.SETTINGS_FILE.read_text(encoding="utf-8"))
    assert conf["tracking"] == {"auto": True, "interval_min": 30}
    assert accounts.secret_get(dlg.editing) == "secret"  # mot de passe chiffré relu
    dlg.close()


def test_settings_dialog_responsive_cards(ui_app):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QBoxLayout

    import vinted.ui.settings_dialog as sd

    db = storage.db_load()
    accounts.upsert_account(db, {"label": "Vinted A — boîte principale très longue",
                                 "host": "mail.infomaniak.com", "port": 993,
                                 "user": "a@b.fr", "password": "secret", "folder": "INBOX",
                                 "days": 90, "active": True})
    accounts.upsert_account(db, {"label": "Vinted B", "host": "imap.gmail.com", "port": 993,
                                 "user": "b@gmail.com", "password": "secret2", "folder": "INBOX",
                                 "days": 30, "active": False})
    # longue erreur (cas iCloud réel) : elle doit rester lisible en entier dans la carte
    db["accounts"][accounts.account_id("mail.infomaniak.com", "a@b.fr")]["last_error"] = (
        "'NoneType' object has no attribute 'split'")
    storage.db_save(db)

    def assert_no_horizontal_clip():
        ui_app.processEvents()
        vp = dlg.right_scroll.viewport()
        for widget in (dlg.test_btn, dlg.delete_btn, dlg.save_btn, dlg.form_title, dlg.label,
                       dlg.host, dlg.user, dlg.password, dlg.folder, dlg.port, dlg.days,
                       dlg.track_auto, dlg.track_interval, dlg.sync_auto, dlg.sync_interval,
                       dlg.printer_box, dlg.watermark_check, dlg.active,
                       dlg.vinted_token, dlg.vinted_connect_btn, dlg.vinted_forget_btn,
                       dlg.vinted_status):
            if widget.isHidden():
                continue
            right = widget.mapTo(vp, QPoint(widget.width(), 0)).x()
            assert widget.width() > 0
            assert right <= vp.width() + 1, (widget, right, vp.width())

    def assert_texts_complete():
        """Texte replié : la hauteur allouée couvre tout le libellé (aucune troncature)."""
        ui_app.processEvents()
        for check in (dlg.active, dlg.track_auto, dlg.sync_auto, dlg.watermark_check):
            label = check._label
            if label.isHidden():
                continue
            assert label.width() > 0 and label.text()
            assert label.height() >= label.heightForWidth(label.width()) - 1, (
                label.text(), label.height(), label.heightForWidth(label.width()))
        for _item, row in dlg.liste._rows:
            for label in (row.title, row.subtitle):
                assert label.width() > 0 and label.text()
                assert label.height() >= label.heightForWidth(label.width()) - 1, (
                    label.text(), label.height(), label.heightForWidth(label.width()))

    def assert_close_always_visible():
        ui_app.processEvents()
        assert dlg.close_btn.isVisible()
        assert not dlg.right_scroll.isAncestorOf(dlg.close_btn)
        bottom = dlg.close_btn.mapTo(dlg, QPoint(0, dlg.close_btn.height())).y()
        assert bottom <= dlg.height() + 1

    dlg = sd.SettingsDialog()
    avail = ui_app.primaryScreen().availableGeometry()
    assert dlg.width() <= avail.width() and dlg.height() <= avail.height()
    dlg.show()
    ui_app.processEvents()
    initial_narrow = dlg.width() < sd.NARROW_WIDTH
    assert dlg._narrow is initial_narrow
    assert dlg.root.direction() == (QBoxLayout.Direction.TopToBottom if initial_narrow
                                    else QBoxLayout.Direction.LeftToRight)
    assert dlg.liste.count() == 2
    row0 = dlg.liste.itemWidget(dlg.liste.item(0))
    assert "Vinted A" in row0.title.text() and "boîte principale très longue" in row0.title.text()
    assert "NoneType" in row0.subtitle.text()
    assert dlg.intro.isHidden() is initial_narrow
    assert_no_horizontal_clip()
    assert_texts_complete()
    assert_close_always_visible()

    # grand format : deux colonnes, aucun débordement horizontal du formulaire
    dlg.resize(980, 830)
    ui_app.processEvents()
    assert dlg._narrow is False
    assert dlg.root.direction() == QBoxLayout.Direction.LeftToRight
    assert not dlg.intro.isHidden()
    assert dlg.form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.DontWrapRows
    assert_no_horizontal_clip()
    assert_texts_complete()
    assert_close_always_visible()

    # fenêtre étroite : liste des boîtes au-dessus, formulaire en dessous
    dlg.resize(700, 760)
    ui_app.processEvents()
    assert dlg._narrow is True
    assert dlg.root.direction() == QBoxLayout.Direction.TopToBottom
    assert dlg.liste.maximumHeight() == max(96, min(170, int(dlg.height() * 0.24)))
    assert dlg.intro.isHidden()
    assert dlg.form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.WrapLongRows
    assert_no_horizontal_clip()
    assert_texts_complete()
    assert_close_always_visible()

    # largeur minimale : toujours utilisable, rien de coupé à droite
    dlg.resize(600, 620)
    ui_app.processEvents()
    assert dlg._narrow is True
    assert_no_horizontal_clip()
    assert_texts_complete()
    assert_close_always_visible()

    # tout petit (écran réduit / 760 × 560 de la fenêtre principale) : une colonne, rien coupé
    dlg.resize(400, 400)
    ui_app.processEvents()
    assert dlg._narrow is True
    assert int(dlg.height()) == 400 and dlg.width() == 400
    assert dlg.liste.maximumHeight() == max(96, min(170, int(dlg.height() * 0.24)))
    assert_no_horizontal_clip()
    assert_texts_complete()
    assert_close_always_visible()

    dlg.resize(960, 820)
    ui_app.processEvents()
    assert dlg._narrow is False and dlg.root.direction() == QBoxLayout.Direction.LeftToRight
    assert_no_horizontal_clip()
    assert_texts_complete()
    assert_close_always_visible()
    dlg.close()


def test_settings_dialog_provider_preset_and_port(ui_app):
    """Fournisseur réellement affiché + serveur et port attribués ensemble (iCloud)."""
    import vinted.ui.settings_dialog as sd

    db = storage.db_load()
    accounts.upsert_account(db, {"label": "A perso", "host": "imap.exemple.fr", "port": 143,
                                 "user": "perso@exemple.fr", "password": "secret", "folder": "INBOX",
                                 "days": 90, "active": True})
    accounts.upsert_account(db, {"label": "B iCloud", "host": "imap.mail.me.com", "port": 993,
                                 "user": "alice@icloud.com", "password": "secret2", "folder": "INBOX",
                                 "days": 90, "active": True})
    storage.db_save(db)

    dlg = sd.SettingsDialog()
    # serveur personnalisé : « Autre serveur », port enregistré conservé
    assert dlg.preset.currentText() == "Autre serveur"
    assert dlg.host.text() == "imap.exemple.fr" and dlg.port.value() == 143
    # boîte iCloud : le fournisseur affiché est iCloud (et non Infomaniak), serveur + port exacts
    dlg._select_by_id(accounts.account_id("imap.mail.me.com", "alice@icloud.com"))
    assert dlg.preset.currentText() == "iCloud"
    assert dlg.host.text() == "imap.mail.me.com" and dlg.port.value() == 993
    assert "iCloud" in dlg.help.text()

    # nouvelle boîte : taper une adresse iCloud choisit le fournisseur, le serveur et le port
    dlg.new_account()
    assert dlg.preset.currentText() == "Infomaniak"
    assert dlg.host.text() == "mail.infomaniak.com" and dlg.port.value() == 993
    dlg.user.setText("alice@icloud.com")
    assert dlg.preset.currentText() == "iCloud"
    assert dlg.host.text() == "imap.mail.me.com" and dlg.port.value() == 993
    # même adresse en .me / .mac : iCloud aussi
    dlg.user.setText("alice@me.com")
    assert dlg.preset.currentText() == "iCloud" and dlg.host.text() == "imap.mail.me.com"

    # changer de fournisseur réattribue le serveur ET le port (jamais un port laissé de côté)
    dlg.port.setValue(143)
    dlg.preset.setCurrentIndex(dlg.preset.findText("Gmail"))
    assert dlg.host.text() == "imap.gmail.com" and dlg.port.value() == 993
    dlg.preset.setCurrentIndex(dlg.preset.findText("Infomaniak"))
    assert dlg.host.text() == "mail.infomaniak.com" and dlg.port.value() == 993

    # un serveur saisi à la main n'est pas écrasé par le domaine de l'adresse
    dlg.preset.setCurrentIndex(dlg.preset.findText("Autre serveur"))
    dlg.host.setText("imap.exemple.fr")
    dlg.port.setValue(143)
    dlg.user.setText("bob@icloud.com")
    assert dlg.host.text() == "imap.exemple.fr" and dlg.port.value() == 143

    # enregistrement : le serveur et le port affichés sont bien ceux stockés
    dlg.save()
    saved = accounts.get_account(storage.db_load(), dlg.editing)
    assert saved["host"] == "imap.exemple.fr" and saved["port"] == 143
    dlg.close()


def test_toast_and_page_fade(ui_app):
    db = storage.db_load()
    add_account(db)
    storage.db_save(db)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win.show()
    ui_app.processEvents()
    win.show_toast("Bordereau marqué envoyé.", tone="ok", icon="check")
    assert win.toast.text() == "Bordereau marqué envoyé."
    assert not win.toast.isHidden()
    # un message trop long est tronqué proprement
    win.show_toast("x" * 200, tone="info", icon="inbox")
    assert win.toast.text().endswith("…") and len(win.toast.text()) <= 110

    # fondu à l'arrivée sur une autre page, puis effet retiré (aucun surcoût)
    win._show_page(1)
    assert win.stack.currentIndex() == 1 and win.page_title.text() == "Ventes & bénéfices"
    assert win._page_effect is not None
    assert wait_until(ui_app, lambda: win._page_effect is None, timeout=2.0)
    assert win.stack.graphicsEffect() is None
    win._force_quit = True
    win.close()


def test_tracking_dialog_mondial_relay(ui_app):
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["mr"] = make_label("mr", article="PULL", transaction="t1", tracking="74713732",
                                    deadline=now + timedelta(days=3))
    storage.db_save(db)
    row = services.label_rows()[0]
    assert row["carrier"] == "mondial_relay"

    import vinted.ui.tracking_dialog as td

    dlg = td.TrackingDialog(dict(row))
    dlg.show()
    ui_app.processEvents()
    assert not dlg.quick_btn.isHidden() and dlg.check_btn.isHidden() and dlg.link_btn.isHidden()
    dlg.copy_number()
    assert QApplication.clipboard().text() == "74713732" and "copié" in dlg.msg.text()
    with mock.patch.object(td.QDesktopServices, "openUrl") as open_url:
        dlg.open_and_mark_sent()
        assert open_url.called and "mondialrelay.fr" in open_url.call_args[0][0].toString()
    ui_app.processEvents()
    assert storage.db_load()["labels"]["mr"].get("manual_sent_at")
    assert dlg.sent_btn.text() == "Annuler l'envoi" and dlg.changed
    dlg.close()


def test_tray_close_and_shortcuts(ui_app):
    db = storage.db_load()
    add_account(db)
    storage.db_save(db)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win._tray = DummyTray()
    win.show()
    ui_app.processEvents()
    assert [sc.key().toString() for sc in win._shortcuts] == ["F5", "Ctrl+F", "Esc", "Ctrl+Q"]
    win._show_page(1)
    win._shortcuts[1].activated.emit()  # Ctrl+F
    ui_app.processEvents()
    assert win.stack.currentIndex() == 0 and win.search.hasFocus()
    win.search.setText("pull")
    win._shortcuts[2].activated.emit()  # Échap
    assert win.search.text() == ""

    win.close()  # croix -> masquée dans la zone de notification
    ui_app.processEvents()
    assert not win.isVisible()
    assert len(win._tray.msgs) == 1 and "zone de notification" in win._tray.msgs[0][1]
    win.show_from_tray()
    ui_app.processEvents()
    assert win.isVisible()
    win.close()
    assert len(win._tray.msgs) == 1, "la notification ne se répète pas"
    win._force_quit = True
    win.close()
    ui_app.processEvents()


def test_auto_sync_cycle_and_update_banner(ui_app):
    db = storage.db_load()
    add_account(db)
    storage.db_save(db)
    assert autosync.auto_sync_config_set(True, 30)
    fake_result = {"ok": True, "message": "2 bordereau(x), 1 vente(s), 0 finalisation(s)",
                   "labels": 2, "sales": 1, "completed": 0,
                   "accounts": {"default": {"labels": 2, "sales": 1, "completed": 0}}}
    import vinted.ui.main_window as mw

    with mock.patch.object(mw, "sync_all", return_value=fake_result) as fake_sync:
        win = mw.MainWindow()
        win._tray = DummyTray()
        win.show()
        autosync.AUTO_SYNC["last_check"] = None
        assert win._maybe_auto_sync() is True
        assert wait_until(ui_app, lambda: not win._sync_busy()), "la synchro auto ne s'est pas terminée"
        ui_app.processEvents()
        assert fake_sync.call_args.kwargs == {"days": None}
        assert "Synchronisation automatique" in win.status.currentMessage()
        assert win._tray.msgs and win._tray.msgs[-1][0] == "Nouveautés Vinted"
        assert autosync.AUTO_SYNC["last_result"]["labels"] == 2
        saved = json.loads(autosync.AUTO_SYNC_FILE.read_text(encoding="utf-8"))
        assert saved["last_result"]["sales"] == 1
        assert win._maybe_auto_sync() is False

        # bannière « mise à jour disponible »
        assert win.update_banner.isHidden()
        win._on_update_found({"version": "9.9", "url": "https://example.test/release"})
        assert not win.update_banner.isHidden()
        assert "9.9" in win.update_label.text() and APP_VERSION in win.update_label.text()
        assert not win.update_now_btn.isEnabled(), "pas d'installeur joint : bouton désactivé"
        with mock.patch.object(mw.QDesktopServices, "openUrl") as open_url:
            win._open_update_page()
            assert open_url.call_args[0][0] == QUrl("https://example.test/release")
        win._dismiss_update()
        assert win.update_banner.isHidden() and win.settings.value("updates/dismissed") == "9.9"
        win._on_update_found({"version": "9.9", "url": "https://example.test/release"})
        assert win.update_banner.isHidden()
        win._force_quit = True
        win.close()


def test_update_button_downloads_and_launches_installer(ui_app, tmp_path):
    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win._tray = DummyTray()
    win.show()
    setup = tmp_path / "BordereauxVentes-Setup-9.9.exe"
    setup.write_bytes(b"stub")
    rel = {"version": "9.9", "url": "https://example.test/release",
           "assets": [{"name": setup.name, "url": "https://api.github.test/assets/9",
                       "size": 4, "digest": "sha256:" + "0" * 64}]}
    win._on_update_found(rel)
    assert win.update_now_btn.isEnabled() and not win.update_banner.isHidden()
    with mock.patch.object(updates, "download_update", return_value=str(setup)) as download, \
            mock.patch.object(updates, "launch_installer",
                              return_value=(True, "Installation lancée (pid 1).")) as launch, \
            mock.patch.object(mw.QTimer, "singleShot") as single_shot:
        win._start_update_install()
        assert not win.update_now_btn.isEnabled()
        assert wait_until(ui_app, lambda: launch.called), "l'installeur n'a pas été lancé"
        ui_app.processEvents()
    assert download.call_args.args[0] is rel
    assert launch.call_args.args[0] == str(setup)
    assert "Installation de la version 9.9" in win.update_label.text()
    assert "relancer" in win.update_label.text()
    assert not win.update_now_btn.isEnabled()
    single_shot.assert_any_call(800, win.request_quit)
    win._force_quit = True
    win.close()


def test_update_button_failure_shows_message_and_reenables(ui_app, tmp_path):
    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win._tray = DummyTray()
    win.show()
    setup = tmp_path / "BordereauxVentes-Setup-9.9.exe"
    setup.write_bytes(b"stub")
    rel = {"version": "9.9", "url": "https://example.test/release",
           "assets": [{"name": setup.name, "url": "https://api.github.test/assets/9",
                       "size": 4}]}
    win._on_update_found(rel)
    with mock.patch.object(updates, "download_update",
                           side_effect=updates.UpdateError("réseau coupé")):
        win._start_update_install()
        assert wait_until(ui_app, lambda: "impossible" in win.update_label.text())
        ui_app.processEvents()
    assert "réseau coupé" in win.update_label.text()
    assert win.update_now_btn.isEnabled() and not win.update_banner.isHidden()
    with mock.patch.object(updates, "download_update", return_value=str(setup)), \
            mock.patch.object(updates, "launch_installer",
                              return_value=(False, "Lancement de l'installeur impossible : refusé")):
        win._start_update_install()
        assert wait_until(ui_app, lambda: "refusé" in win.update_label.text())
        ui_app.processEvents()
    assert "impossible" in win.update_label.text()
    assert win.update_now_btn.isEnabled() and not win.update_banner.isHidden()
    win._force_quit = True
    win.close()


def test_print_button_preview_then_print_or_cancel(ui_app):
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["p1"] = make_label("p1", article="Robe fleurie", transaction="t1",
                                    deadline=now + timedelta(days=2))
    db["labels"]["p2"] = make_label("p2", article="Chaussures", transaction="t2",
                                    deadline=now + timedelta(days=2))
    storage.db_save(db)
    QSettings().setValue("printing/printer", "Y41BT Label")
    QSettings().setValue("printing/watermark", False)

    import vinted.ui.main_window as mw

    win = mw.MainWindow()
    win.resize(1100, 700)
    win.show()
    ui_app.processEvents()
    assert not win.print_btn.isEnabled() and win.print_btn.text() == "Imprimer"

    win.view._toggle_id("p1")
    win.view._toggle_id("p2")
    ui_app.processEvents()
    assert win.print_btn.isEnabled()
    assert win.print_btn.text() == "Imprimer (2)"

    preview_calls = []
    preview_img = QImage(60, 90, QImage.Format.Format_RGB32)
    preview_img.fill(QColor("white"))

    def fake_preview(ids, watermark=True, dpi=150):
        preview_calls.append((list(ids), watermark, dpi))
        return True, "2 page(s) prête(s) à imprimer.", [preview_img, preview_img.copy()]

    dialogs = []

    class FakeDialog:
        result = QDialog.DialogCode.Accepted

        def __init__(self, pages, printer_name="", message="", parent=None):
            self.pages = pages
            self.printer_name = printer_name
            self.message = message
            dialogs.append(self)

        def exec(self):
            return FakeDialog.result

    print_calls = []

    def fake_print(ids, printer_name="", watermark=True):
        print_calls.append((list(ids), printer_name, watermark))
        return True, "2 bordereau(x) envoyé(s) à « Y41BT Label ».", 2

    # Aperçu puis confirmation : l'impression part avec les mêmes bordereaux et réglages
    with mock.patch.object(mw, "actions_preview", side_effect=fake_preview), \
            mock.patch.object(mw, "PrintPreviewDialog", FakeDialog), \
            mock.patch.object(mw.printing, "resolve_printer", return_value="Y41BT Label"), \
            mock.patch.object(mw, "actions_print", side_effect=fake_print):
        win.print_btn.click()
        ui_app.processEvents()
    assert preview_calls and set(preview_calls[0][0]) == {"p1", "p2"}
    assert preview_calls[0][1] is False and preview_calls[0][2] == 150
    assert dialogs and len(dialogs[0].pages) == 2
    assert dialogs[0].printer_name == "Y41BT Label"
    assert len(print_calls) == 1 and set(print_calls[0][0]) == {"p1", "p2"}
    assert print_calls[0][1] == "Y41BT Label" and print_calls[0][2] is False
    assert "Y41BT Label" in win.status.currentMessage()

    # Annuler dans l'aperçu : rien n'est imprimé
    FakeDialog.result = QDialog.DialogCode.Rejected
    with mock.patch.object(mw, "actions_preview", side_effect=fake_preview), \
            mock.patch.object(mw, "PrintPreviewDialog", FakeDialog), \
            mock.patch.object(mw.printing, "resolve_printer", return_value="Y41BT Label"), \
            mock.patch.object(mw, "actions_print") as print_mock:
        win.print_btn.click()
        ui_app.processEvents()
    assert not print_mock.called
    assert "annulée" in win.status.currentMessage().lower()

    # Aperçu impossible (aucun PDF) : pas de dialogue, pas d'impression, message affiché
    FakeDialog.result = QDialog.DialogCode.Accepted
    with mock.patch.object(mw, "actions_preview",
                           return_value=(False, "Aucun PDF à imprimer pour cette sélection.", [])), \
            mock.patch.object(mw, "PrintPreviewDialog") as dlg_cls, \
            mock.patch.object(mw, "actions_print") as print_mock:
        win.print_btn.click()
        ui_app.processEvents()
    assert not dlg_cls.called and not print_mock.called
    assert "Aucun PDF" in win.status.currentMessage()

    # Refus de l'imprimante après confirmation : message d'échec
    with mock.patch.object(mw, "actions_preview", side_effect=fake_preview), \
            mock.patch.object(mw, "PrintPreviewDialog", FakeDialog), \
            mock.patch.object(mw.printing, "resolve_printer", return_value="Y41BT Label"), \
            mock.patch.object(mw, "actions_print",
                              return_value=(False, "Aucune imprimante disponible.", 0)):
        win.print_btn.click()
        ui_app.processEvents()
    assert "Aucune imprimante" in win.status.currentMessage()
    win._force_quit = True
    win.close()


def test_print_preview_dialog_shows_pages_and_blocks_without_printer(ui_app):
    from vinted.ui.print_preview import PrintPreviewDialog

    pages = []
    for i in range(3):
        img = QImage(120, 180, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        img.setPixelColor(10 + i, 10, QColor("black"))
        pages.append(img)
    dlg = PrintPreviewDialog(pages, printer_name="Y41BT Label",
                             message="3 page(s) prête(s) à imprimer.")
    assert dlg.thumbs.count() == 3
    assert dlg.current == 0 and "Page 1 / 3" in dlg.caption.text()
    assert "Y41BT Label" in dlg.printer_label.text()
    assert dlg.print_btn.isEnabled() and dlg.print_btn.isDefault()
    dlg.show()
    ui_app.processEvents()
    assert not dlg.preview.pixmap().isNull()
    dlg.thumbs.setCurrentRow(2)
    ui_app.processEvents()
    assert dlg.current == 2 and "Page 3 / 3" in dlg.caption.text()
    dlg.resize(760, 560)
    ui_app.processEvents()
    assert not dlg.preview.pixmap().isNull()
    dlg.reject_btn.click()
    assert dlg.result() == QDialog.DialogCode.Rejected

    no_printer = PrintPreviewDialog(pages[:1], printer_name="", message="1 page")
    assert not no_printer.print_btn.isEnabled()
    assert "Aucune imprimante" in no_printer.printer_label.text()
    no_printer.close()


def test_print_preview_dialog_is_responsive(ui_app):
    from PySide6.QtWidgets import QBoxLayout

    from vinted.ui.print_preview import PrintPreviewDialog

    pages = []
    for _ in range(4):
        img = QImage(1181, 1772, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        pages.append(img)
    dlg = PrintPreviewDialog(pages, printer_name="Y41BT Label",
                             message="4 page(s) prête(s) à imprimer.")
    dlg.show()
    ui_app.processEvents()
    avail = ui_app.primaryScreen().availableGeometry()
    assert dlg.width() <= avail.width() and dlg.height() <= avail.height()
    # la case de vignette contient l'icône ET le libellé « Page n » (jamais coupé)
    item = dlg.thumbs.item(0)
    fm_h = dlg.thumbs.fontMetrics().height()
    assert item.sizeHint().height() >= 126 + fm_h
    assert dlg.thumbs.gridSize().height() >= item.sizeHint().height()

    # grand format : vignettes à gauche, aperçu à droite
    dlg.resize(940, 700)
    ui_app.processEvents()
    assert dlg._narrow is False
    assert dlg.body.direction() == QBoxLayout.Direction.LeftToRight
    assert dlg.thumbs.width() == 154
    assert dlg.thumbs.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

    # écran étroit : vignettes en bande horizontale au-dessus, rien ne déborde
    dlg.resize(560, 640)
    ui_app.processEvents()
    assert dlg._narrow is True
    assert dlg.body.direction() == QBoxLayout.Direction.TopToBottom
    assert dlg.thumbs.height() <= dlg._item_size.height() + 24
    assert dlg.thumbs.width() > 300
    for widget in (dlg.thumbs, dlg.preview, dlg.caption, dlg.printer_label, dlg.print_btn,
                   dlg.reject_btn):
        if widget.isHidden():
            continue
        right = widget.mapTo(dlg, QPoint(widget.width(), 0)).x()
        assert widget.width() > 0
        assert right <= dlg.width() + 1, (widget, right, dlg.width())
    ui_app.processEvents()
    pix = dlg.preview.pixmap()
    assert not pix.isNull()
    # l'image affichée tient entièrement dans la zone d'aperçu (pas de troncature après repli)
    dpr = float(pix.devicePixelRatio() or 1.0)
    assert pix.width() / dpr <= dlg.preview.width() + 2
    assert pix.height() / dpr <= dlg.preview.height() + 2
    dlg.close()


def test_settings_dialog_printing_card_persists(ui_app):
    from unittest import mock

    import vinted.ui.settings_dialog as sd

    QSettings().setValue("printing/printer", "Y41BT Label")
    QSettings().setValue("printing/watermark", False)
    with mock.patch.object(sd.printing, "available_printers",
                           return_value=["Y41BT Label", "Microsoft Print to PDF"]):
        dlg = sd.SettingsDialog()
    assert dlg.printer_box.currentData() == "Y41BT Label"
    assert dlg.printer_box.findData("Microsoft Print to PDF") >= 0
    assert not dlg.watermark_check.isChecked()

    dlg.watermark_check.setChecked(True)
    dlg.printer_box.setCurrentIndex(dlg.printer_box.findData("Microsoft Print to PDF"))
    settings = QSettings()
    assert settings.value("printing/printer") == "Microsoft Print to PDF"
    assert settings.value("printing/watermark", True, type=bool) is True

    dlg.printer_box.setCurrentIndex(dlg.printer_box.findData(""))
    assert settings.value("printing/printer") == ""
    dlg.close()


def test_settings_dialog_vinted_account_connect(ui_app):
    import vinted.ui.settings_dialog as sd

    dlg = sd.SettingsDialog()
    assert dlg.vinted_connect_btn.text() == "Connecter"
    assert not dlg.vinted_forget_btn.isEnabled()

    # sans jeton ni saisie : message d'aide, aucun appel réseau
    dlg.vinted_connect()
    assert "Colle ton jeton" in dlg.vinted_status.text()
    assert not vinted_api.has_token()

    # connexion réussie : le jeton est enregistré et le profil affiché
    dlg.vinted_token.setText("jeton-ok")
    user = {"id": 7, "login": "alice", "name": "Alice B", "rating": 4.5,
            "feedback_count": 12, "followers": 34, "items": 5,
            "city": "Lyon", "country": "France", "verified": True}
    with mock.patch.object(vinted_api, "fetch_current_user", return_value=user) as fetch:
        dlg.vinted_connect()
        assert wait_until(ui_app, lambda: "Connecté" in dlg.vinted_status.text())
        ui_app.processEvents()
    assert fetch.called
    assert "Alice B" in dlg.vinted_status.text()
    assert "note 4,5/5" in dlg.vinted_status.text()
    assert vinted_api.has_token() and vinted_api.token_get() == "jeton-ok"
    assert dlg.vinted_forget_btn.isEnabled()

    # oublier le jeton
    dlg.vinted_forget()
    assert not vinted_api.has_token()
    assert not dlg.vinted_forget_btn.isEnabled()
    assert dlg.vinted_connect_btn.text() == "Connecter"
    dlg.close()


def test_settings_dialog_vinted_account_failure_keeps_state(ui_app):
    import vinted.ui.settings_dialog as sd

    dlg = sd.SettingsDialog()
    dlg.vinted_token.setText("jeton-refuse")
    with mock.patch.object(vinted_api, "fetch_current_user",
                           side_effect=vinted_api.VintedApiError("Jeton Vinted refusé (expiré ou invalide).",
                                                                  kind="auth")):
        dlg.vinted_connect()
        assert wait_until(ui_app, lambda: "refusé" in dlg.vinted_status.text())
        ui_app.processEvents()
    assert not vinted_api.has_token(), "un jeton refusé ne doit pas être enregistré"
    assert dlg.vinted_connect_btn.isEnabled()
    dlg.close()


def test_settings_dialog_vinted_account_uses_cache(ui_app):
    import vinted.ui.settings_dialog as sd

    vinted_api.token_set("jeton-cache")
    vinted_api.cache_save({"id": 7, "login": "alice", "name": "Alice B", "rating": 4.5,
                           "feedback_count": 12, "followers": 34, "items": 5,
                           "city": "Lyon", "country": "France", "verified": True},
                          "jeton-cache")
    with mock.patch.object(vinted_api, "fetch_current_user") as fetch:
        dlg = sd.SettingsDialog()
        assert "Alice B" in dlg.vinted_status.text()
        assert "cache" in dlg.vinted_status.text().lower()
        dlg.vinted_token.setText("jeton-cache")
        dlg.vinted_connect()
        ui_app.processEvents()
    assert not fetch.called, "un profil en cache ne doit déclencher aucune requête"
    assert "Alice B" in dlg.vinted_status.text()
    dlg.close()
