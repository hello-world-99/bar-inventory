"""Category area (kitchen / bar) and per-location minimums (agent-room replies 135-138)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from tests.test_posting import receipt, world  # noqa: F401  (fixture)

P = "/api/v1"


def test_builtin_category_areas_and_edit(client, admin_h, staff_h):
    cats = {c["code"]: c for c in client.get(f"{P}/categories", headers=admin_h).json() if c["code"]}
    assert {k: cats[k]["area"] for k in ("alcohol", "soft_drinks", "kitchen", "food_ingredients", "supplies", "other")} == {
        "alcohol": "bar", "soft_drinks": "bar", "kitchen": "kitchen", "food_ingredients": "kitchen", "supplies": None, "other": None,
    }
    other = cats["other"]["id"]
    assert client.patch(f"{P}/categories/{other}", json={"area": "bar"}, headers=staff_h).status_code == 403
    assert client.patch(f"{P}/categories/{other}", json={"area": "bar"}, headers=admin_h).json()["area"] == "bar"
    assert client.patch(f"{P}/categories/{other}", json={"is_active": True}, headers=admin_h).json()["area"] == "bar"  # not sent: kept
    assert client.patch(f"{P}/categories/{other}", json={"area": None}, headers=admin_h).json()["area"] is None
    assert client.patch(f"{P}/categories/{other}", json={"area": "hall"}, headers=admin_h).status_code == 422
    new = client.post(f"{P}/categories", json={"name": "Bar fruit", "area": "bar"}, headers=admin_h)
    assert new.status_code == 201 and new.json()["area"] == "bar"


def test_location_mins_saved_replaced_and_validated(client, admin_h, world):
    v = world["vodka"]
    url = f"{P}/products/{v}"
    mins = [{"location_id": world["bar"], "min_stock_base": "1400"}, {"location_id": world["main"], "min_stock_base": "700"}]
    r = client.patch(url, json={"location_mins": mins}, headers=admin_h)
    assert r.status_code == 200, r.text
    assert [(m["location_id"], Decimal(m["min_stock_base"])) for m in r.json()["location_mins"]] == sorted(
        [(world["main"], Decimal(700)), (world["bar"], Decimal(1400))]
    )
    r = client.patch(url, json={"location_mins": [{"location_id": world["bar"], "min_stock_base": "2100"}]}, headers=admin_h).json()
    assert [(m["location_id"], Decimal(m["min_stock_base"])) for m in r["location_mins"]] == [(world["bar"], Decimal(2100))]
    assert client.patch(url, json={"name": "Vodka 2"}, headers=admin_h).json()["location_mins"] != []  # not sent: kept
    dup = [{"location_id": world["bar"], "min_stock_base": "1"}] * 2
    assert client.patch(url, json={"location_mins": dup}, headers=admin_h).status_code == 422
    assert client.patch(url, json={"location_mins": [{"location_id": world["bar"], "min_stock_base": "0"}]}, headers=admin_h).status_code == 422
    assert client.patch(url, json={"location_mins": [{"location_id": 999999, "min_stock_base": "1"}]}, headers=admin_h).status_code == 422
    # a location deactivated later keeps its minimum; a new one on an inactive location is refused
    assert client.patch(f"{P}/locations/{world['bar']}", json={"is_active": False}, headers=admin_h).status_code == 200
    assert client.patch(url, json={"location_mins": [{"location_id": world["bar"], "min_stock_base": "700"}]}, headers=admin_h).status_code == 200
    assert client.patch(f"{P}/products/{world['lime']}", json={"location_mins": [{"location_id": world["bar"], "min_stock_base": "1"}]},
                        headers=admin_h).status_code == 422
    assert client.patch(url, json={"location_mins": []}, headers=admin_h).json()["location_mins"] == []


def test_low_at_location_flags_product_and_dashboard(client, admin_h, staff_h, world):
    v = world["vodka"]
    receipt(client, admin_h, world, qty="5")  # Main: 5 bottles, nothing at Bar
    client.patch(f"{P}/products/{v}", json={"min_stock_base": "1400"}, headers=admin_h)  # overall 2 bottles: fine
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert d["low_stock_count"] == 0 and d["low_at_location_count"] == 0
    assert not client.get(f"{P}/products/{v}", headers=admin_h).json()["is_low_stock"]

    client.patch(f"{P}/products/{v}", json={"location_mins": [{"location_id": world["bar"], "min_stock_base": "1400"}]}, headers=admin_h)
    assert client.get(f"{P}/products/{v}", headers=admin_h).json()["is_low_stock"]  # the bar is empty
    assert [p["id"] for p in client.get(f"{P}/products?low_stock=true", headers=admin_h).json()["items"]] == [v]
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert d["low_stock_count"] == 0 and d["low_at_location_count"] == 1
    item = d["low_at_location"][0]
    assert (item["product_id"], item["location_name"], Decimal(item["total_qty_base"]), Decimal(item["min_stock_base"])) == (v, "Bar", 0, 1400)

    receipt(client, admin_h, world, qty="3", location="bar")  # 2100 ml > 1400: fine again
    assert client.get(f"{P}/dashboard", headers=staff_h).json()["low_at_location_count"] == 0
    assert not client.get(f"{P}/products/{v}", headers=admin_h).json()["is_low_stock"]
    client.patch(f"{P}/locations/{world['bar']}", json={"is_active": False}, headers=admin_h)  # inactive: never flagged
    client.patch(f"{P}/products/{v}", json={"location_mins": [{"location_id": world["bar"], "min_stock_base": "9000"}]}, headers=admin_h)
    assert client.get(f"{P}/dashboard", headers=staff_h).json()["low_at_location_count"] == 0


# ----------------------------------------------------------------- usage (items 6 and 7, reply 141 variant A)
from tests.test_sales import FULL_STOCK, REFERENCE, kitchen, post, stock_up, upload  # noqa: E402, F401  (fixture)


def _wo(client, h, k, sku, qty, unit=None, yesterday=False):
    line = {"product_id": k[sku], "location_id": k["loc"], "qty": str(qty)} | ({"qty_unit": unit} if unit else {})
    body = {"id": str(__import__("uuid").uuid4()), "reason": "breakage", "lines": [line]}
    if yesterday:  # 24 h back is always the previous business day: a closed day
        body["doc_date"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    r = client.post(f"{P}/write-offs", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_usage_fact_against_ideal_and_running_out_by_area(client, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    rep = upload(client, staff_h).json()
    assert post(client, staff_h, rep, kitchen["loc"], acknowledge_unmapped=True).status_code == 200  # ideal = REFERENCE
    _wo(client, admin_h, kitchen, "KIT-FRIES", 100, "g")  # breakage: fact only
    _wo(client, admin_h, kitchen, "KIT-FISH", 15, yesterday=True)  # fish: 20 - 4 - 15 = 1 left
    _wo(client, admin_h, kitchen, "KIT-WINGS", 800, "g", yesterday=True)  # wings: closed fact 600 + 800 = 1400 g, 100 g a day
    _wo(client, admin_h, kitchen, "KIT-WINGS", 2901, "g")  # today: lowers the stock to 699 g, not the average (reply 145)
    undone = _wo(client, admin_h, kitchen, "KIT-PHILLY-BUN", 3)
    r = client.post(f"{P}/documents/{undone}/reverse", json={"id": str(__import__("uuid").uuid4())}, headers=admin_h)
    assert r.status_code == 201, r.text  # reversed: no usage

    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert (d["usage_days"], d["forecast_days"]) == (7, 14)
    assert d["usage"]["bar"] == {"top": [], "running_out": []}
    top = {x["sku"]: (Decimal(x["fact_base"]), Decimal(x["ideal_base"])) for x in d["usage"]["kitchen"]["top"]}
    assert top["KIT-FRIES"] == (Decimal(2125), REFERENCE["KIT-FRIES"])
    assert top["KIT-FISH"] == (Decimal(19), Decimal(4))
    assert top["KIT-PHILLY-BUN"] == (Decimal(2), Decimal(2))
    assert top["KIT-WINGS"] == (Decimal(600 + 800 + 2901), REFERENCE["KIT-WINGS"])  # 7 days: today included

    out = d["usage"]["kitchen"]["running_out"]
    by = {x["sku"]: x for x in out}
    assert out[0]["sku"] == "KIT-FISH" and by["KIT-FISH"]["days_left"] == 0  # 1 / (19 / 14) = 0.74, whole days down
    assert Decimal(by["KIT-WINGS"]["daily_base"]) == 100 and by["KIT-WINGS"]["days_left"] == 6  # 699 / 100 = 6.99
    assert out.index(by["KIT-FISH"]) < out.index(by["KIT-WINGS"])
    assert all(x["days_left"] is None or x["days_left"] < 7 or x["is_low"] for x in out)

    # a category moved to the bar moves its products; an area of none leaves them out
    cat = next(c for c in client.get(f"{P}/categories", headers=admin_h).json() if c["code"] == "kitchen")["id"]
    client.patch(f"{P}/categories/{cat}", json={"area": "bar"}, headers=admin_h)
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert d["usage"]["kitchen"]["top"] == [] and len(d["usage"]["bar"]["top"]) == len(top)
    client.patch(f"{P}/categories/{cat}", json={"area": None}, headers=admin_h)
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert d["usage"]["kitchen"]["top"] == d["usage"]["bar"]["top"] == []
