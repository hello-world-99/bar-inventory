"""Category area (kitchen / bar) and per-location minimums (agent-room replies 135-138)."""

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
