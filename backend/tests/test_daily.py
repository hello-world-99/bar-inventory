"""Daily kitchen count and its comparison with the POS file (owner, agent-room replies 184-188)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import text

from tests.test_posting import assert_journal_consistent, balance
from tests.test_sales import FULL_STOCK, kitchen, post, stock_up, upload  # noqa: F401  (fixture)

P = "/api/v1"


def today(client, h) -> date:
    return date.fromisoformat(client.get(f"{P}/sales-imports", headers=h).json()["default_sales_date"]) + timedelta(days=1)


def report(client, h, loc, day=None) -> dict:
    r = client.get(f"{P}/daily-counts/report", params={"location_id": loc} | ({"day": day.isoformat()} if day else {}), headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def count_and_complete(client, h, loc, qty_by_pid, zero=False) -> dict:
    r = client.post(f"{P}/daily-counts", json={"location_id": loc}, headers=h)
    assert r.status_code == 201, r.text
    inv = r.json()
    for pid, q in qty_by_pid.items():
        line = next(x for x in inv["lines"] if x["product_id"] == pid)
        r = client.put(f"{P}/inventories/{inv['id']}/lines/{pid}", json={"parts": [{"qty": str(q), "qty_unit": line["base_unit"]}]}, headers=h)
        assert r.status_code == 200, r.text
    r = client.post(f"{P}/inventories/{inv['id']}/complete", json={"zero_uncounted": zero}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_daily_count_compares_fact_with_the_pos_file(client, db, engine, admin_h, staff_h, kitchen):
    fish, loc = kitchen["KIT-FISH"], kitchen["loc"]
    day = today(client, staff_h)
    stock_up(client, admin_h, kitchen, FULL_STOCK)  # fish 20; the rest so the POS day can be written off

    # only a site's kitchen; staff can do it; the business day is today's
    r = client.post(f"{P}/daily-counts", json={"location_id": kitchen["bar"]}, headers=staff_h)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_a_kitchen"
    inv = count_and_complete(client, staff_h, loc, {fish: 15})
    assert inv["business_date"] == day.isoformat()
    assert inv["pos_status"] == "none" and all(x["expected_pos_base"] is None for x in inv["lines"])  # no file yet
    lines = {x["product_id"] for x in inv["lines"]}
    assert {kitchen["KIT-FRIES"], kitchen["KIT-WINGS"]} <= lines  # the kitchen norms are on the list, not only the shelf
    r = client.post(f"{P}/daily-counts", json={"location_id": loc}, headers=staff_h)
    assert r.status_code == 409  # one count per kitchen and day
    assert balance(db, fish, loc) == 15  # a real count: the stock is what was counted

    rep = report(client, staff_h, loc)
    assert (rep["business_date"], rep["count_status"], rep["pos_status"]) == (day.isoformat(), "completed", "none")
    f = next(i for i in rep["items"] if i["product_id"] == fish)
    # no count yesterday: start = book stock at the start of the day (0), in = today's receipt
    assert (Decimal(f["start_base"]), f["start_counted"], Decimal(f["in_base"]), Decimal(f["end_base"]), Decimal(f["fact_base"])) == (0, False, 20, 15, 5)
    assert f["ideal_base"] is None and f["diff_base"] is None and not f["red"]
    assert rep["yesterday_pos_missing"]  # book start and no POS file for yesterday: fact may hold two days (reply 191)

    # the POS file of the same day: 4 fish by the norms -> 1 more really left; 1 pcs > 10 % of 4 -> red
    imp = upload(client, staff_h, day=day).json()
    f = next(i for i in report(client, staff_h, loc)["items"] if i["product_id"] == fish)
    assert (Decimal(f["ideal_base"]), Decimal(f["diff_base"]), f["red"]) == (4, 1, True)
    assert report(client, staff_h, loc)["pos_status"] == "draft"
    # the count shows the expected by today's file (reply 201): start + in - the file's usage, draft or done
    def by_pos():
        d = client.get(f"{P}/inventories/{inv['id']}", headers=staff_h).json()
        return d["pos_status"], {x["product_id"]: x["expected_pos_base"] for x in d["lines"]}
    status, exp = by_pos()
    assert status == "draft" and Decimal(exp[fish]) == 20 - 4
    assert Decimal(exp[kitchen["KIT-FRIES"]]) == FULL_STOCK["KIT-FRIES"] - 2025  # not counted: in up to now
    assert post(client, staff_h, imp, acknowledge_unmapped=True).status_code == 200
    assert balance(db, fish, loc) == 15  # counted after the sales: covered, not written off twice
    rep = report(client, staff_h, loc)
    f = next(i for i in rep["items"] if i["product_id"] == fish)
    assert rep["pos_status"] == "done" and Decimal(f["ideal_base"]) == 4 and f["red"]
    assert by_pos()[0] == "done" and Decimal(by_pos()[1][fish]) == 16  # the write-off is dated at the day start: not twice
    fries = next(i for i in rep["items"] if i["product_id"] == kitchen["KIT-FRIES"])  # on the list, not counted
    assert fries["end_base"] is None and fries["fact_base"] is None and fries["diff_base"] is None
    assert balance(db, kitchen["KIT-FRIES"], loc) == FULL_STOCK["KIT-FRIES"] - 2025  # not zeroed; written off by the POS day

    # the POS day is corrected after the count: the file side follows, the counted stock stays (covered)
    body = {"document_id": str(uuid.uuid4()), "reversal_id": str(uuid.uuid4()), "lines": [{"product_id": fish, "qty_base": "6"}]}
    assert client.post(f"{P}/sales-imports/{imp['id']}/correct", json=body, headers=staff_h).status_code == 200
    f = next(i for i in report(client, staff_h, loc)["items"] if i["product_id"] == fish)
    assert (Decimal(f["ideal_base"]), Decimal(f["diff_base"]), f["red"]) == (6, -1, True)
    assert balance(db, fish, loc) == 15
    assert client.patch(f"{P}/settings", json={"usage_diff_pct": 50}, headers=admin_h).json()["usage_diff_pct"] == 50
    assert not next(i for i in report(client, staff_h, loc)["items"] if i["product_id"] == fish)["red"]  # 1 of 6 < 50 %

    # the dashboard asks for yesterday's count once a kitchen has started doing them
    assert client.get(f"{P}/dashboard", headers=staff_h).json()["daily_missing"] == []
    with engine.begin() as c:
        c.execute(text("UPDATE inventories SET business_date = :d WHERE id = :i"), {"d": day - timedelta(days=2), "i": inv["id"]})
    missing = client.get(f"{P}/dashboard", headers=staff_h).json()["daily_missing"]
    assert [(m["site_name"], m["location_id"], m["business_date"]) for m in missing] == [("HQ", loc, (day - timedelta(days=1)).isoformat())]
    with engine.begin() as c:
        c.execute(text("UPDATE inventories SET business_date = :d WHERE id = :i"), {"d": day - timedelta(days=1), "i": inv["id"]})
    assert client.get(f"{P}/dashboard", headers=staff_h).json()["daily_missing"] == []

    # tonight: start = yesterday's count (15), in = a receipt of 3, counted 16 -> 2 left the kitchen
    stock_up(client, admin_h, kitchen, {"KIT-FISH": 3})
    wings_before = balance(db, kitchen["KIT-WINGS"], loc)
    count_and_complete(client, staff_h, loc, {fish: 16}, zero=True)
    assert balance(db, kitchen["KIT-WINGS"], loc) == wings_before > 0  # never zeroed on the evening count (reply 191)
    f = next(i for i in report(client, staff_h, loc)["items"] if i["product_id"] == fish)
    assert (Decimal(f["start_base"]), f["start_counted"], Decimal(f["in_base"]), Decimal(f["end_base"]), Decimal(f["fact_base"])) == (15, True, 3, 16, 2)
    assert not report(client, staff_h, loc)["yesterday_pos_missing"]  # the start is yesterday's count

    week = client.get(f"{P}/daily-counts/week", params={"location_id": loc}, headers=staff_h).json()
    assert [w["business_date"] for w in week] == [(day - timedelta(days=i)).isoformat() for i in range(7)]
    assert (week[0]["count_status"], week[1]["count_status"], week[2]["count_status"]) == ("completed", "completed", None)
    assert_journal_consistent(db)


def test_any_kitchen_count_lists_all_its_positions(client, admin_h, staff_h, kitchen):
    """A count of a kitchen is one list of all its positions (owner, reply 194): shelf, kitchen norms, place minimums."""
    stock_up(client, admin_h, kitchen, {"KIT-FISH": 2})
    client.patch(f"{P}/products/{kitchen['KIT-PHILLY-BUN']}", json={"location_mins": [{"location_id": kitchen["loc"], "min_stock_base": "1"}]}, headers=admin_h)
    r = client.post(f"{P}/inventories", json={"location_id": kitchen["loc"]}, headers=staff_h)
    assert r.status_code == 201, r.text
    lines = {x["product_id"] for x in r.json()["lines"]}
    assert {kitchen["KIT-FISH"], kitchen["KIT-FRIES"], kitchen["KIT-WINGS"], kitchen["KIT-PHILLY-BUN"]} <= lines
    assert r.json()["business_date"] is None  # an ordinary count, not the evening one
    # its Expected follows the POS file of the business day it was started in too (reply 206)
    inv, day = r.json(), today(client, staff_h)
    assert (inv["pos_status"], inv["pos_day"]) == ("none", day.isoformat())
    assert all(x["expected_pos_base"] is None for x in inv["lines"])
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    upload(client, staff_h, day=day)
    d = client.get(f"{P}/inventories/{inv['id']}", headers=staff_h).json()
    exp = {x["product_id"]: x["expected_pos_base"] for x in d["lines"]}
    assert d["pos_status"] == "draft" and Decimal(exp[kitchen["KIT-FISH"]]) == 2 + FULL_STOCK["KIT-FISH"] - 4
    bar = client.post(f"{P}/inventories", json={"location_id": kitchen["bar"]}, headers=staff_h).json()
    assert bar["lines"] == [] and bar["pos_status"] is None  # the bar keeps its shelf only; no POS expected
