"""POS reports: "ignore bar / kitchen" when writing off (owner, agent-room reply 288) and setting the stock of a place
from the report (reply 289); the reviewer's points P1-P6 of reply 292."""

import uuid
from decimal import Decimal

from sqlalchemy import text

from tests.test_inventory import complete, count, start
from tests.test_posting import assert_journal_consistent, balance
from tests.test_sales import FULL_STOCK, GRAMS, REFERENCE, assert_counts_hold, bar_product, kitchen, post, site, stock_up, upload  # noqa: F401  (fixture)

P = "/api/v1"
TONIC_SOLD = 460  # ml: 23 x 20 ml of the Jagerbomb below


def _jager_with_tonic(client, admin_h, staff_h, k):
    """The day's report with a bar item whose norm takes fries (a kitchen product) and tonic (a bar product): the fries
    come off the kitchen, the tonic off the bar (reply 238)."""
    tonic = bar_product(client, admin_h)
    rep = upload(client, staff_h).json()
    jager = next(x["pos_item_id"] for x in rep["unmapped"] if x["code"] == "001877")
    r = client.put(f"{P}/pos-items/{jager}", json={"station": "bar", "components": [
        {"product_id": k["KIT-FRIES"], "qty": "10", "qty_unit": "g"},
        {"product_id": tonic, "qty": "20", "qty_unit": "ml"}]}, headers=admin_h)
    assert r.status_code == 200, r.text
    return tonic, client.get(f"{P}/sales-imports/{rep['id']}", headers=staff_h).json()


def _correct(client, h, rep, **kw):
    body = {"document_id": str(uuid.uuid4()), "reversal_id": str(uuid.uuid4())} | kw
    return client.post(f"{P}/sales-imports/{rep['id']}/correct", json=body, headers=h), body


def _set_stock(client, h, rep, product, location, qty, unit=None, doc_id=None):
    body = {"id": str(doc_id or uuid.uuid4()), "product_id": product, "location_id": location, "qty": str(qty)} | ({"qty_unit": unit} if unit else {})
    return client.post(f"{P}/sales-imports/{rep['id']}/stock", json=body, headers=h), body


def _item(rep, sku, kind):
    return next(i for i in rep["items"] if i["product_sku"] == sku and i["location_kind"] == kind)


# ------------------------------------------------------------------- ignore
def test_ignore_bar_takes_the_bar_part_of_a_kitchen_dish_by_the_products_place(client, db, admin_h, staff_h, kitchen):
    """(a) P1: the bar product of an item is the bar's even when the item is elsewhere; ignoring the bar leaves its
    stock alone (no tonic in stock: without ignore the day could not be written off at all)."""
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    assert rep["places"] == ["bar", "kitchen"]
    r = post(client, staff_h, rep, acknowledge_unmapped=True)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "insufficient_stock"

    r = post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"])
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "posted" and done["ignored_places"] == ["bar"]
    t = _item(done, "TONIC", "bar")
    assert t["ignored"] is True and Decimal(t["qty_base"]) == TONIC_SOLD and Decimal(t["written_off_base"]) == 0
    assert _item(done, "KIT-FRIES", "kitchen")["ignored"] is False
    assert balance(db, tonic, kitchen["bar"]) == 0
    assert balance(db, kitchen["KIT-FRIES"], kitchen["loc"]) == FULL_STOCK["KIT-FRIES"] - REFERENCE["KIT-FRIES"] - 230
    summary = next(x for x in client.get(f"{P}/sales-imports", headers=staff_h).json()["items"] if x["id"] == rep["id"])
    assert summary["ignored_places"] == ["bar"]
    assert_journal_consistent(db)


def test_ignore_refuses_a_corrected_line_of_the_ignored_place(client, db, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    r = post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"], lines=[{"product_id": tonic, "qty_base": "100"}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "ignored_place"
    r = post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar", "kitchen"], lines=[{"product_id": kitchen["KIT-FISH"], "qty_base": "1"}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "ignored_place"
    assert client.get(f"{P}/sales-imports/{rep['id']}", headers=staff_h).json()["status"] == "draft"


def test_a_day_with_every_place_ignored_is_closed_without_a_write_off(client, db, admin_h, staff_h, kitchen):
    """Owner, reply 299: such a day is closed, not left as a draft. It counts as done (pending days, re-upload), moves
    no stock, and its places can still be written off later; a void just cancels it."""
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    body = {"document_id": str(uuid.uuid4()), "acknowledge_unmapped": True, "ignore": ["bar", "kitchen"]}
    r = client.post(f"{P}/sales-imports/{rep['id']}/post", json=body, headers=staff_h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ignored" and out["write_off_id"] is None and out["ignored_places"] == ["bar", "kitchen"]
    assert all(i["ignored"] for i in out["items"])
    assert db.execute(text("SELECT count(*) FROM stock_documents WHERE reason = 'sales'")).scalar() == 0
    assert balance(db, kitchen["KIT-FRIES"], kitchen["loc"]) == FULL_STOCK["KIT-FRIES"]
    again = client.post(f"{P}/sales-imports/{rep['id']}/post", json=body, headers=staff_h)  # retry
    assert again.status_code == 200 and again.json()["status"] == "ignored"
    days = client.get(f"{P}/sales-imports/pending-days", params={"location_id": kitchen["loc"]}, headers=staff_h).json()
    assert days["last_imported"] == rep["sales_date"]
    assert upload(client, staff_h).json()["detail"]["code"] == "already_posted"

    # the kitchen written off later; the bar stays ignored
    c, _ = _correct(client, staff_h, rep, ignore=["bar"])
    assert c.status_code == 200, c.text
    assert c.json()["status"] == "posted" and c.json()["ignored_places"] == ["bar"]
    assert balance(db, kitchen["KIT-FRIES"], kitchen["loc"]) == FULL_STOCK["KIT-FRIES"] - REFERENCE["KIT-FRIES"] - 230
    assert balance(db, tonic, kitchen["bar"]) == 0
    assert_journal_consistent(db)


def test_voiding_a_day_with_every_place_ignored_moves_nothing(client, db, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    _, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    assert post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar", "kitchen"]).json()["status"] == "ignored"
    v = client.post(f"{P}/sales-imports/{rep['id']}/void", json={"reversal_id": str(uuid.uuid4())}, headers=admin_h)
    assert v.status_code == 200 and v.json()["status"] == "voided"
    assert db.execute(text("SELECT count(*) FROM stock_documents")).scalar() == 1  # the delivery only
    assert upload(client, staff_h).status_code == 201  # the day can be imported again


def test_ignored_bar_on_a_covered_day_is_written_off_later_by_a_correction(client, db, admin_h, staff_h, kitchen):
    """(b) P2: the kitchen is all counted after the sales, the bar ignored -> 'covered' without a document; a correction
    that stops ignoring the bar writes it off (no reversal: there is nothing to reverse) and the report is 'posted'."""
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [{"product_id": tonic, "location_id": kitchen["bar"], "qty": "1"}]},
                    headers=admin_h)
    assert r.status_code == 201
    inv = start(client, admin_h, {"main": kitchen["loc"]}, "main")
    for sku in REFERENCE:
        extra = 230 if sku == "KIT-FRIES" else 0
        assert count(client, admin_h, inv, kitchen[sku], [(FULL_STOCK[sku] - REFERENCE[sku] - extra, "g" if sku in GRAMS else "pcs")]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200

    r = post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "covered" and r.json()["write_off_id"] is None
    assert balance(db, tonic, kitchen["bar"]) == 1000

    c, body = _correct(client, staff_h, rep, ignore=[])
    assert c.status_code == 200, c.text
    out = c.json()
    assert out["status"] == "posted" and out["write_off_id"] is not None and out["ignored_places"] == []
    assert Decimal(_item(out, "TONIC", "bar")["written_off_base"]) == TONIC_SOLD
    assert balance(db, tonic, kitchen["bar"]) == 1000 - TONIC_SOLD
    assert db.execute(text("SELECT count(*) FROM stock_documents WHERE type = 'reversal'")).scalar() == 0
    # (d) the retry is the same request
    again = client.post(f"{P}/sales-imports/{rep['id']}/correct", json=body, headers=staff_h)
    assert again.status_code == 200 and again.json()["write_off_id"] == out["write_off_id"]
    assert balance(db, tonic, kitchen["bar"]) == 1000 - TONIC_SOLD
    assert_counts_hold(db)
    assert_journal_consistent(db)


def test_writing_off_an_ignored_bar_after_it_was_counted_keeps_the_count(client, db, admin_h, staff_h, kitchen):
    """(c) the bar was counted between posting and the correction: the tonic leaves at the start of the day and a
    compensation at the count keeps the counted stock as counted (reply 48)."""
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [{"product_id": tonic, "location_id": kitchen["bar"], "qty": "1"}]},
                    headers=admin_h)
    assert r.status_code == 201
    assert post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"]).status_code == 200
    inv = start(client, admin_h, {"bar": kitchen["bar"]}, "bar")
    assert count(client, admin_h, inv, tonic, [(500, "ml")]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200

    c, _ = _correct(client, staff_h, rep, ignore=[])
    assert c.status_code == 200, c.text
    t = _item(c.json(), "TONIC", "bar")
    assert Decimal(t["written_off_base"]) == TONIC_SOLD and t["covered_inventory_id"] == inv["id"]
    assert balance(db, tonic, kitchen["bar"]) == 500  # the count stays the truth
    assert_counts_hold(db)
    assert_journal_consistent(db)

    # and ignoring the bar again gives the tonic back the same way
    c, _ = _correct(client, staff_h, rep, ignore=["bar"])
    assert c.status_code == 200, c.text
    assert Decimal(_item(c.json(), "TONIC", "bar")["written_off_base"]) == 0
    assert balance(db, tonic, kitchen["bar"]) == 500
    assert_counts_hold(db)
    assert_journal_consistent(db)


def test_a_correction_cannot_change_an_ignored_line_and_only_the_signature_reverses_nothing(client, db, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    first = post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"]).json()
    c, _ = _correct(client, staff_h, rep, lines=[{"product_id": tonic, "qty_base": "100"}])
    assert c.status_code == 422 and c.json()["detail"]["code"] == "ignored_place"
    c, _ = _correct(client, staff_h, rep, ignore=["bar"], prepared_by="Anna")  # the same set: nothing to rewrite
    assert c.status_code == 200 and c.json()["write_off_id"] == first["write_off_id"] and c.json()["prepared_by"] == "Anna"


# ---------------------------------------------------------------- set stock
def test_set_stock_at_the_start_of_the_day_lets_the_day_be_written_off(client, db, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    assert post(client, staff_h, rep, acknowledge_unmapped=True).json()["detail"]["code"] == "insufficient_stock"

    r, body = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 1)  # 1 l, the product's own unit (staff may: P6)
    assert r.status_code == 200, r.text
    assert _item(r.json(), "TONIC", "bar")["balance_base"] == "1000.000"
    doc = db.execute(text("SELECT type, doc_date, comment, created_by FROM stock_documents WHERE id = :i"), {"i": body["id"]}).one()
    assert doc.type == "inventory_adjustment" and "Stock set from POS report" in doc.comment and "0 -> 1000 ml" in doc.comment
    again, _ = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 1, doc_id=body["id"])  # retry: no second document
    assert again.status_code == 200 and balance(db, tonic, kitchen["bar"]) == 1000
    other, _ = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 2, doc_id=body["id"])
    assert other.status_code == 409 and other.json()["detail"]["code"] == "id_conflict"

    done = post(client, staff_h, rep, acknowledge_unmapped=True)
    assert done.status_code == 200, done.text
    wo = db.execute(text("SELECT doc_date FROM stock_documents WHERE id = :i"), {"i": done.json()["write_off_id"]}).scalar()
    assert wo == doc.doc_date  # the same moment: the start of the sales day
    assert balance(db, tonic, kitchen["bar"]) == 1000 - TONIC_SOLD

    # after the day is written off, the field still means "at the start of the day" (P4): 2 l then -> 2000 - 460 now
    r, _ = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 2000, unit="ml")
    assert r.status_code == 200, r.text
    assert balance(db, tonic, kitchen["bar"]) == 2000 - TONIC_SOLD
    r, _ = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 2)  # already that: no document
    assert r.status_code == 200
    assert db.execute(text("SELECT count(*) FROM stock_documents WHERE comment LIKE 'Stock set from POS report%'")).scalar() == 2
    # less than the day's sales: the stock would go below zero now (P5)
    r, _ = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 200, unit="ml")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "insufficient_stock"
    assert balance(db, tonic, kitchen["bar"]) == 2000 - TONIC_SOLD
    assert_journal_consistent(db)


def test_set_stock_refuses_counted_pairs_other_places_and_voided_reports(client, db, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    tonic, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    c2 = site(client, admin_h, "C2")
    r, _ = _set_stock(client, staff_h, rep, tonic, c2["bar"], 1)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_a_place"
    r, _ = _set_stock(client, staff_h, rep, kitchen["KIT-FISH"], kitchen["bar"], 3)  # a kitchen product at the bar
    assert r.status_code == 422 and r.json()["detail"]["code"] == "wrong_place"

    inv = start(client, admin_h, {"bar": kitchen["bar"]}, "bar")
    assert count(client, admin_h, inv, tonic, [(300, "ml")]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200
    r, _ = _set_stock(client, staff_h, rep, tonic, kitchen["bar"], 1)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "counted_after"
    assert balance(db, tonic, kitchen["bar"]) == 300

    v = client.post(f"{P}/sales-imports/{rep['id']}/void", json={"reversal_id": str(uuid.uuid4())}, headers=admin_h)
    assert v.status_code == 200, v.text
    r, _ = _set_stock(client, staff_h, rep, kitchen["KIT-FISH"], kitchen["loc"], 3)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "voided"
    assert_journal_consistent(db)


def test_ignoring_every_place_of_a_written_off_day_closes_it_without_a_write_off(client, db, admin_h, staff_h, kitchen):
    """Reply 302, P4: the same as posting with every place ignored. The write-off is reversed, the day is 'ignored'."""
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    _, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    assert post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"]).json()["status"] == "posted"
    c, body = _correct(client, staff_h, rep, ignore=["bar", "kitchen"])
    assert c.status_code == 200, c.text
    assert c.json()["status"] == "ignored" and c.json()["write_off_id"] is None and c.json()["ignored_places"] == ["bar", "kitchen"]
    assert balance(db, kitchen["KIT-FRIES"], kitchen["loc"]) == FULL_STOCK["KIT-FRIES"]
    again = client.post(f"{P}/sales-imports/{rep['id']}/correct", json=body, headers=staff_h)  # retry
    assert again.status_code == 200 and again.json()["status"] == "ignored"
    assert db.execute(text("SELECT count(*) FROM stock_documents WHERE type = 'reversal'")).scalar() == 1
    assert_journal_consistent(db)


def test_ignoring_every_place_of_a_covered_day(client, db, admin_h, staff_h, kitchen):
    """A covered day (the kitchen counted after the sales, the bar ignored) with the kitchen ignored too: no documents
    on either side, the day is 'ignored'."""
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    _, rep = _jager_with_tonic(client, admin_h, staff_h, kitchen)
    inv = start(client, admin_h, {"main": kitchen["loc"]}, "main")
    for sku in REFERENCE:
        extra = 230 if sku == "KIT-FRIES" else 0
        assert count(client, admin_h, inv, kitchen[sku], [(FULL_STOCK[sku] - REFERENCE[sku] - extra, "g" if sku in GRAMS else "pcs")]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200
    assert post(client, staff_h, rep, acknowledge_unmapped=True, ignore=["bar"]).json()["status"] == "covered"
    c, _ = _correct(client, staff_h, rep, ignore=["bar", "kitchen"])
    assert c.status_code == 200, c.text
    assert c.json()["status"] == "ignored" and c.json()["covered_inventory_id"] is None
    assert db.execute(text("SELECT count(*) FROM stock_documents WHERE type IN ('reversal', 'write_off')")).scalar() == 0
    assert_counts_hold(db)
    assert_journal_consistent(db)
