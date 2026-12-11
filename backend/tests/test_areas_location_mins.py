"""Per-location minimums (replies 135-138) and usage per bar / kitchen of each site (replies 141-153)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from tests.test_posting import receipt, world  # noqa: F401  (fixture)

P = "/api/v1"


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


def _place(d, site, kind):
    s = next(x for x in d["sites"] if x["name"] == site)
    return next(p for p in s["places"] if p["kind"] == kind)


def test_usage_fact_against_ideal_and_running_out_per_place(client, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    rep = upload(client, staff_h).json()
    assert post(client, staff_h, rep, kitchen["loc"], acknowledge_unmapped=True).status_code == 200  # ideal = REFERENCE, yesterday
    _wo(client, admin_h, kitchen, "KIT-FRIES", 100, "g", yesterday=True)  # breakage: fact only
    _wo(client, admin_h, kitchen, "KIT-FRIES", 50, "g")  # today: not in the closed days (owner, reply 153)
    _wo(client, admin_h, kitchen, "KIT-FISH", 15, yesterday=True)  # fish: 20 - 4 - 15 = 1 left
    _wo(client, admin_h, kitchen, "KIT-WINGS", 800, "g", yesterday=True)  # wings: closed fact 600 + 800 = 1400 g, 100 g a day
    _wo(client, admin_h, kitchen, "KIT-WINGS", 2901, "g")  # today: lowers the stock to 699 g, not the average (reply 145)
    undone = _wo(client, admin_h, kitchen, "KIT-PHILLY-BUN", 3, yesterday=True)
    r = client.post(f"{P}/documents/{undone}/reverse", json={"id": str(__import__("uuid").uuid4())}, headers=admin_h)
    assert r.status_code == 201, r.text  # reversed: no usage

    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert (d["usage_days"], d["forecast_days"]) == (7, 14)
    assert [s["name"] for s in d["sites"]] == ["HQ"] and [p["kind"] for p in d["sites"][0]["places"]] == ["bar", "kitchen"]
    assert _place(d, "HQ", "bar")["top"] == [] and _place(d, "HQ", "bar")["running_out"] == []
    kit = _place(d, "HQ", "kitchen")
    assert kit["location_id"] == kitchen["loc"]
    top = {x["sku"]: (Decimal(x["fact_base"]), Decimal(x["ideal_base"])) for x in kit["top"]}
    assert top["KIT-FRIES"] == (Decimal(2125), REFERENCE["KIT-FRIES"])  # today's 50 g left out
    assert top["KIT-FISH"] == (Decimal(19), Decimal(4))
    assert top["KIT-PHILLY-BUN"] == (Decimal(2), Decimal(2))
    assert top["KIT-WINGS"] == (Decimal(600 + 800), REFERENCE["KIT-WINGS"])

    out = kit["running_out"]
    by = {x["sku"]: x for x in out}
    assert out[0]["sku"] == "KIT-FISH" and by["KIT-FISH"]["days_left"] == 0  # 1 / (19 / 14) = 0.74, whole days down
    assert Decimal(by["KIT-WINGS"]["daily_base"]) == 100 and by["KIT-WINGS"]["days_left"] == 6  # 699 / 100 = 6.99
    assert out.index(by["KIT-FISH"]) < out.index(by["KIT-WINGS"])
    assert all(x["days_left"] is None or x["days_left"] < 7 or x["is_low"] for x in out)

    # a transfer to the other site's kitchen is not usage anywhere; that kitchen lasts by its own stock only
    c2 = client.post(f"{P}/sites", json={"name": "C2"}, headers=admin_h).json()
    c2_kitchen = next(p["id"] for p in c2["places"] if p["kind"] == "kitchen")
    body = {"id": str(__import__("uuid").uuid4()), "from_location_id": kitchen["loc"], "to_location_id": c2_kitchen,
            "lines": [{"product_id": kitchen["KIT-WINGS"], "qty": "600", "qty_unit": "g"}]}
    assert client.post(f"{P}/transfers", json=body, headers=admin_h).status_code == 201
    client.patch(f"{P}/products/{kitchen['KIT-WINGS']}", json={"location_mins": [{"location_id": c2_kitchen, "min_stock_base": "1000"}]},
                 headers=admin_h)
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    wings = next(x for x in _place(d, "HQ", "kitchen")["top"] if x["sku"] == "KIT-WINGS")
    assert Decimal(wings["fact_base"]) == 1400
    c2_out = _place(d, "C2", "kitchen")["running_out"]
    assert [(x["sku"], Decimal(x["total_qty_base"]), x["days_left"], x["is_low"]) for x in c2_out] == [("KIT-WINGS", 600, None, True)]
    assert by_loc(d, c2_kitchen) == ("C2", "kitchen")


def by_loc(d, loc):
    x = next(x for x in d["by_location"] if x["location_id"] == loc)
    return x["site_name"], x["kind"]


def test_fact_at_or_below_zero_means_no_forecast(client, admin_h, staff_h, kitchen, monkeypatch):
    """Surpluses bigger than the usage (fact <= 0): no daily usage, so no "lasts N days" - shown as "—"."""
    from app.services import usage as usage_service

    stock_up(client, admin_h, kitchen, {"KIT-FISH": 2})
    client.patch(f"{P}/products/{kitchen['KIT-FISH']}", json={"location_mins": [{"location_id": kitchen["loc"], "min_stock_base": "5"}]},
                 headers=admin_h)
    monkeypatch.setattr(usage_service, "fact_and_ideal",
                        lambda db, days, closed=False: {(kitchen["KIT-FISH"], kitchen["loc"]): (Decimal(-3), Decimal(0))})
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    fish = next(x for x in _place(d, "HQ", "kitchen")["running_out"] if x["sku"] == "KIT-FISH")
    assert fish["days_left"] is None and Decimal(fish["daily_base"]) == 0 and fish["is_low"]
