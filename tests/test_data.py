"""Tests du noyau métier : montants, rapprochements, catégories, statuts, lignes, CSV."""
from datetime import datetime, timedelta

import pytest

from tests.helpers import add_account, make_completed, make_label, make_sale, rfc
from vinted import sales, services, storage


def test_parse_amount():
    assert services.parse_amount("") is None
    assert services.parse_amount(None) is None
    assert services.parse_amount("12,5") == 12.5
    assert services.parse_amount(" 12.50 € ") == 12.5
    assert services.parse_amount("0") == 0.0
    assert services.parse_amount(15) == 15.0
    for bad in ("abc", "-3", "100001"):
        with pytest.raises(ValueError):
            services.parse_amount(bad)


def test_sale_label_links_amount_then_chronology():
    base = datetime(2026, 12, 1, 10, 0)
    db = {"sales": {}, "labels": {}, "completed": {}}
    db["sales"]["s1"] = {"id": "s1", "account": "default", "group": "pull", "price": 10.0,
                         "sold_at": (base + timedelta(days=1)).isoformat()}
    db["sales"]["s2"] = {"id": "s2", "account": "default", "group": "pull", "price": 30.0,
                         "sold_at": (base + timedelta(days=2)).isoformat()}
    db["labels"]["l1"] = {"id": "l1", "account": "default", "group": "pull", "transaction": "t1",
                          "mail_date": rfc(base + timedelta(days=3))}
    db["labels"]["l2"] = {"id": "l2", "account": "default", "group": "pull", "transaction": "t2",
                          "mail_date": rfc(base + timedelta(days=4))}
    # sans finalisation : la plus ancienne vente libre reçoit le premier bordereau
    links = sales.sale_label_links(db)
    assert {k: v["id"] for k, v in links.items()} == {"s1": "l1", "s2": "l2"}
    # le montant de la transaction finalisée départage les ventes d'un même article
    db["completed"]["t1"] = {"amount": 30.0}
    db["completed"]["t2"] = {"amount": 10.0}
    links = sales.sale_label_links(db)
    assert {k: v["id"] for k, v in links.items()} == {"s2": "l1", "s1": "l2"}
    # montant sans correspondance : retour à l'ordre chronologique
    db["completed"]["t1"] = {"amount": 99.0}
    db["completed"]["t2"] = {"amount": 99.0}
    links = sales.sale_label_links(db)
    assert {k: v["id"] for k, v in links.items()} == {"s1": "l1", "s2": "l2"}
    # une autre boîte n'est jamais rapprochée
    other = {"sales": {"s9": {"id": "s9", "account": "autre", "group": "pull", "price": 10.0,
                              "sold_at": base.isoformat()}},
             "labels": {"l9": {"id": "l9", "account": "default", "group": "pull",
                               "transaction": "t9", "mail_date": rfc(base + timedelta(days=1))}},
             "completed": {}}
    assert sales.sale_label_links(other) == {}


def test_label_categories_and_sale_statuses():
    now = datetime.now()
    db = storage.db_load()
    add_account(db)
    db["labels"]["urgent"] = make_label("urgent", article="PULL", transaction="t_urgent",
                                        deadline=now + timedelta(hours=12))
    db["labels"]["send"] = make_label("send", article="ROBE", transaction="t_send",
                                      deadline=now + timedelta(days=5))
    db["labels"]["sent"] = make_label("sent", article="VESTE", transaction="t_sent",
                                      deadline=now + timedelta(days=5),
                                      manual_sent_at=(now - timedelta(hours=2)).isoformat(timespec="minutes"))
    db["labels"]["done"] = make_label("done", article="MANTEAU", transaction="t_done",
                                      mail_date=now - timedelta(hours=1))
    make_completed(db, "t_done", 40.0, when=now - timedelta(hours=1))
    db["labels"]["cancel"] = make_label("cancel", article="CHAPEAU", transaction="t_cancel",
                                        deadline=now + timedelta(days=5))
    db["sales"]["s_cancel"] = make_sale("s_cancel", article="CHAPEAU", price=25.0,
                                        sold_at=now - timedelta(days=20))
    rows = {r["id"]: r for r in services.label_rows(db)}
    assert rows["urgent"]["category"] == sales.LAB_URGENT
    assert rows["send"]["category"] == sales.LAB_TO_SEND
    assert rows["sent"]["category"] == sales.LAB_TRANSIT
    assert rows["sent"]["sent_source"] == "manuel"
    assert rows["done"]["category"] == sales.LAB_FINISHED
    assert rows["cancel"]["category"] == sales.LAB_CANCELLED
    statuses = sales.sale_statuses(db)
    assert statuses["s_cancel"]["status"] == sales.STATUS_CANCELLED


def test_sale_rows_ship_hours_photo_and_csv():
    now = datetime.now()
    sold = now - timedelta(days=2)
    db = storage.db_load()
    add_account(db)
    db["labels"]["l1"] = make_label("l1", article="PULL ROUGE", transaction="t1",
                                    mail_date=sold + timedelta(hours=20),
                                    deadline=now + timedelta(days=3))
    db["sales"]["s1"] = make_sale("s1", article="PULL ROUGE", price=20.0, sold_at=sold,
                                  cost_purchase=5.0, cost_shipping=None, cost_other=0.0,
                                  photo="https://exemple.invalid/photo.jpg")
    storage.db_save(db)

    rows = services.sale_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["label_id"] == "l1" and row["status"] == sales.STATUS_PENDING
    assert row["ship_hours"] is not None and 0 <= row["ship_hours"] <= 48
    assert services.label_rows()[0]["photo"] == "https://exemple.invalid/photo.jpg"

    text = services.sales_csv()
    lines = text.strip().splitlines()
    assert lines[0].split(";") == services.CSV_HEADER and len(lines[0].split(";")) == 12
    fields = lines[1].split(";")
    assert fields[1] == "PULL ROUGE"
    assert fields[2] == "20,00" and fields[3] == "5,00" and fields[4] == "" and fields[5] == "0,00"
    assert fields[6] == "15,00" and fields[8] == "oui" and fields[9] == "En attente"

    # une fois la transaction finalisée, la vente passe « confirmée »
    db = storage.db_load()
    make_completed(db, "t1", 20.0, when=now)
    storage.db_save(db)
    assert services.sale_rows()[0]["status"] == sales.STATUS_CONFIRMED
