"""Bar norms (agent-room replies 123-125): lines with glasses and measures, premixes, wedges, recalculation."""

import os
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from tests.conftest import BACKEND_DIR, TEST_DB_URL
from tests.test_concurrency import _parallel
from tests.test_inventory import count, start
from tests.test_sales import HEADER, make_xlsx, site, upload, yesterday

P = "/api/v1"


@pytest.fixture
def bar(client, admin_h):
    def cat(code):
        return next(c["id"] for c in client.get(f"{P}/categories", headers=admin_h).json() if c["code"] == code)

    def prod(name, unit, size=None, category="alcohol", **kw):
        # all of them live in the bar, food ingredients included (lime, sugar: reply 238)
        body = {"name": name, "sku": name.upper(), "category_id": cat(category), "unit": unit, "place_kind": "bar"} | ({"unit_size": str(size)} if size else {}) | kw
        r = client.post(f"{P}/products", json=body, headers=admin_h)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    w = {
        "loc": site(client, admin_h)["bar"],
        "vodka": prod("Vodka", "bottle", 700),
        "rum": prod("Rum", "bottle", 700),
        "tequila": prod("Tequila", "bottle", 700),
        "coke": prod("Coke", "bottle", 1500, "soft_drinks"),
        "lime": prod("Lime", "wedge", category="food_ingredients", piece_weight_g="8"),
        "sugar": prod("Sugar", "kg", category="food_ingredients"),
    }
    w["m"] = {m["code"]: m["id"] for m in client.get(f"{P}/measures", headers=admin_h).json()}
    w["mix"] = next(p["id"] for p in client.get(f"{P}/premixes", headers=admin_h).json() if p["code"] == "longtea_mix")
    return w


def set_measure(client, h, mid, amount):
    return client.patch(f"{P}/measures/{mid}", json={"amount": None if amount is None else str(amount)}, headers=h)


def set_mix(client, h, w, weights):
    parts = [{"product_id": w[k], "weight": str(v)} for k, v in weights.items()]
    return client.put(f"{P}/premixes/{w['mix']}", json={"parts": parts}, headers=h)


def amf_lines(w):
    return {"station": "bar", "lines": [{"premix_id": w["mix"], "qty": "2", "measure_id": w["m"]["oz"]},
                      {"product_id": w["coke"], "qty": "1", "measure_id": w["m"]["cinder_glass"]},
                      {"product_id": w["lime"], "qty": "1", "qty_unit": "wedge"}]}


def comps(item):
    return {c["product_name"]: Decimal(c["qty_base"]) for c in item["components"]}


def day_file(qty):
    return make_xlsx(HEADER + [[1, "001830", "AMF", qty, 0], ["합계", None, None, qty, 0]])


def item_id(client, h, code):
    return next(i["id"] for i in client.get(f"{P}/pos-items", headers=h).json() if i["code"] == code)


def usage(client, h, rep_id):
    rep = client.get(f"{P}/sales-imports/{rep_id}", headers=h).json()
    return {i["product_name"]: Decimal(i["qty_base"]) for i in rep["items"]}


@pytest.fixture
def amf(client, admin_h, bar):
    assert set_measure(client, admin_h, bar["m"]["cinder_glass"], 200).status_code == 200
    assert set_mix(client, admin_h, bar, {"vodka": 1, "rum": 1, "tequila": 1}).status_code == 200
    rep = upload(client, admin_h, data=day_file(3)).json()
    r = client.put(f"{P}/pos-items/{item_id(client, admin_h, '001830')}", json=amf_lines(bar), headers=admin_h)
    assert r.status_code == 200, r.text
    return {"rep": rep, "item": r.json()}


def test_lines_with_a_glass_a_measure_and_a_premix(client, admin_h, staff_h, bar, amf):
    item = amf["item"]
    # 2 oz of the 1:1:1 mix = 20 ml of each bottle; FILL = 200 ml of the glass; 1 wedge
    assert comps(item) == {"Vodka": 20, "Rum": 20, "Tequila": 20, "Coke": 200, "Lime": 1}
    assert [(x["name"], Decimal(x["amount"]), x["measure_name"]) for x in item["lines"]] == [
        ("Long tea mix", 2, "oz"), ("Coke", 1, "Cinder glass"), ("Lime", 1, None)]
    assert usage(client, admin_h, amf["rep"]["id"]) == {"Vodka": 60, "Rum": 60, "Tequila": 60, "Coke": 600, "Lime": 3}
    # everyone reads the measures and premixes, only the catalog permission edits them
    assert client.get(f"{P}/measures", headers=staff_h).status_code == 200
    assert set_measure(client, staff_h, bar["m"]["cinder_glass"], 250).status_code == 403
    assert set_mix(client, staff_h, bar, {"vodka": 1}).status_code == 403
    used = {m["code"]: m["used_in"] for m in client.get(f"{P}/measures", headers=admin_h).json()}
    assert used["cinder_glass"] == 1 and used["oz"] == 1 and used["dash"] == 0


def test_a_glass_or_premix_change_recalculates_drafts_not_written_off_days(client, db, admin_h, staff_h, bar, amf):
    receipt = {"id": str(uuid.uuid4()), "lines": [{"product_id": bar[k], "location_id": bar["loc"], "qty": "5", "unit_price": "0"}
                                                   for k in ("vodka", "rum", "tequila", "coke", "lime")]}
    assert client.post(f"{P}/receipts", json=receipt, headers=admin_h).status_code == 201
    posted = client.post(f"{P}/sales-imports/{amf['rep']['id']}/post",
                         json={"document_id": str(uuid.uuid4()), "location_id": bar["loc"]}, headers=staff_h)
    assert posted.status_code == 200, posted.text
    day2 = upload(client, admin_h, data=day_file(2), day=yesterday(client, admin_h) - timedelta(days=1)).json()

    assert set_measure(client, admin_h, bar["m"]["cinder_glass"], 250).status_code == 200
    assert set_mix(client, admin_h, bar, {"vodka": 2, "rum": 1, "tequila": 1}).status_code == 200
    item = next(i for i in client.get(f"{P}/pos-items", headers=admin_h).json() if i["code"] == "001830")
    assert comps(item) == {"Vodka": 30, "Rum": 15, "Tequila": 15, "Coke": 250, "Lime": 1}
    assert usage(client, admin_h, day2["id"]) == {"Vodka": 60, "Rum": 30, "Tequila": 30, "Coke": 500, "Lime": 2}  # the draft follows
    frozen = {"Vodka": 60, "Rum": 60, "Tequila": 60, "Coke": 600, "Lime": 3}
    assert usage(client, admin_h, amf["rep"]["id"]) == frozen  # the written-off day does not

    # correcting the written-off day without changing quantities gives exactly the old usage (reply 125, 1)
    body = {"document_id": str(uuid.uuid4()), "reversal_id": str(uuid.uuid4()), "lines": [{"product_id": bar["coke"], "qty_base": "600"}]}
    r = client.post(f"{P}/sales-imports/{amf['rep']['id']}/correct", json=body, headers=admin_h)
    assert r.status_code == 200, r.text
    assert {i["product_name"]: Decimal(i["qty_base"]) for i in r.json()["items"]} == frozen


def test_a_used_measure_or_premix_cannot_be_emptied(client, admin_h, bar, amf):
    r = set_measure(client, admin_h, bar["m"]["cinder_glass"], None)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "measure_in_use" and r.json()["detail"]["pos_items"] == ["AMF"]
    assert set_measure(client, admin_h, bar["m"]["dash"], 0.8).status_code == 200
    assert set_measure(client, admin_h, bar["m"]["dash"], None).status_code == 200  # unused: may be cleared
    r = set_mix(client, admin_h, bar, {})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "premix_in_use"
    item = next(i for i in client.get(f"{P}/pos-items", headers=admin_h).json() if i["code"] == "001830")
    assert comps(item)["Coke"] == 200  # nothing changed


def test_a_norm_needs_known_amounts_and_matching_units(client, admin_h, bar):
    rep = upload(client, admin_h, data=day_file(1)).json()
    amf_id = rep["unmapped"][0]["pos_item_id"]

    def put(*lines):
        return client.put(f"{P}/pos-items/{amf_id}", json={"lines": list(lines)}, headers=admin_h)

    r = put({"product_id": bar["coke"], "qty": "1", "measure_id": bar["m"]["copper_cup"]})  # no amount yet (the cinder glass has 100 ml now)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "measure_unknown"
    r = put({"premix_id": bar["mix"], "qty": "60", "qty_unit": "ml"})  # no bottles yet
    assert r.status_code == 422 and r.json()["detail"]["code"] == "premix_empty"
    r = put({"product_id": bar["coke"], "qty": "1", "measure_id": bar["m"]["tsp"]})  # tsp is in g, coke in ml
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unit_mismatch"
    r = put({"product_id": bar["sugar"], "qty": "1", "measure_id": bar["m"]["tsp"]})
    assert r.status_code == 200 and comps(r.json()) == {"Sugar": 4}
    r = set_mix(client, admin_h, bar, {"vodka": 1, "sugar": 1})  # premix parts are ml products
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unit_mismatch"
    # the base unit of a product in a norm stays
    r = client.patch(f"{P}/products/{bar['sugar']}", json={"unit": "l"}, headers=admin_h)
    assert r.status_code == 409
    # a glass is ml
    r = client.post(f"{P}/measures", json={"name": "Jar", "kind": "glass", "base_unit": "g"}, headers=admin_h)
    assert r.status_code == 422
    r = client.post(f"{P}/measures", json={"name": "Shot 1 oz", "kind": "glass", "amount": "30"}, headers=admin_h)
    assert r.status_code == 201 and r.json()["code"] == "shot_1_oz"


def test_old_clients_send_components_and_get_lines(client, admin_h, bar):
    rep = upload(client, admin_h, data=day_file(1)).json()
    amf_id = rep["unmapped"][0]["pos_item_id"]
    r = client.put(f"{P}/pos-items/{amf_id}", json={"components": [{"product_id": bar["coke"], "qty": "0.1", "qty_unit": "l"}]}, headers=admin_h)
    assert r.status_code == 200, r.text
    assert comps(r.json()) == {"Coke": 100} and [(x["name"], Decimal(x["amount"]), x["measure_id"]) for x in r.json()["lines"]] == [("Coke", 100, None)]
    both = {"components": [{"product_id": bar["coke"], "qty": "1"}], "lines": [{"product_id": bar["coke"], "qty": "1"}]}
    assert client.put(f"{P}/pos-items/{amf_id}", json=both, headers=admin_h).status_code == 422
    r = client.put(f"{P}/pos-items/{amf_id}", json={"lines": [{"product_id": bar["coke"], "qty": "1", "qty_unit": "ml"},
                                                              {"product_id": bar["coke"], "qty": "2", "qty_unit": "ml"}]}, headers=admin_h)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "duplicate_product"


def test_wedges_take_grams_by_the_weight_of_a_wedge(client, admin_h, bar):
    lime = bar["lime"]
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [{"product_id": lime, "location_id": bar["loc"], "qty": "80",
                                                                                 "qty_unit": "g", "unit_price": "0"}]}, headers=admin_h)
    assert r.status_code == 201, r.text
    detail = client.get(f"{P}/products/{lime}", headers=admin_h).json()
    assert Decimal(detail["total_qty_base"]) == 10 and detail["unit"] == "wedge" and Decimal(detail["piece_weight_g"]) == 8
    # the weight of a wedge can change after movements: the base stays wedges
    r = client.patch(f"{P}/products/{lime}", json={"piece_weight_g": "10"}, headers=admin_h)
    assert r.status_code == 200 and Decimal(r.json()["total_qty_base"]) == 10
    inv = start(client, admin_h, {"main": bar["loc"]})
    r = count(client, admin_h, inv, lime, [(5, "wedge"), (30, "g")])
    assert r.status_code == 200 and Decimal(r.json()["counted_base"]) == 8
    # a wedge is not a piece, and grams need the weight
    assert count(client, admin_h, inv, lime, [(1, "pcs")]).status_code == 422
    client.patch(f"{P}/products/{lime}", json={"piece_weight_g": None}, headers=admin_h)
    assert count(client, admin_h, inv, lime, [(30, "g")]).status_code == 422
    r = client.post(f"{P}/products", json={"name": "Olive", "sku": "OL", "category_id": detail["category_id"], "unit": "pcs", "piece_weight_g": "4"},
                    headers=admin_h)
    assert r.status_code == 422  # the weight of a wedge is only for wedges


def test_measure_edits_and_norm_saves_do_not_interleave(client, admin_h, bar, amf):
    """Concurrent recalculations are serialized: the components always match the final glass and lines."""
    amf_item = amf["item"]["id"]
    glass = bar["m"]["cinder_glass"]

    def act(c, i):
        if i == 0:
            return c.patch(f"{P}/measures/{glass}", json={"amount": "300"}, headers=admin_h)
        return c.put(f"{P}/pos-items/{amf_item}", json=amf_lines(bar), headers=admin_h)

    assert sorted(r.status_code for r in _parallel(2, act)) == [200, 200]
    item = next(i for i in client.get(f"{P}/pos-items", headers=admin_h).json() if i["id"] == amf_item)
    assert comps(item)["Coke"] == 300


def test_existing_norms_become_lines(engine):
    """0011 turns every component into a line of its own, so later edits keep the same usage."""
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    try:
        command.downgrade(cfg, "0010")
        with engine.begin() as c:
            c.execute(text("INSERT INTO products (name, sku, category_id, unit, base_unit, unit_size) "
                           "VALUES ('Fries', 'F', (SELECT id FROM categories LIMIT 1), 'kg', 'g', 1000), "
                           "('Bun', 'B', (SELECT id FROM categories LIMIT 1), 'pcs', 'pcs', 1)"))
            c.execute(text("INSERT INTO pos_items (code, name) VALUES ('1', 'Burger'), ('2', 'Fries')"))
            c.execute(text("INSERT INTO pos_item_components (pos_item_id, product_id, qty_base) "
                           "SELECT i.id, p.id, CASE p.sku WHEN 'F' THEN 175 ELSE 1 END FROM pos_items i, products p "
                           "WHERE i.code = '1' AND p.sku IN ('F', 'B') OR i.code = '2' AND p.sku = 'F'"))
            before = c.execute(text("SELECT pos_item_id, product_id, qty_base FROM pos_item_components ORDER BY 1, 2")).all()
        assert len(before) == 3
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            lines = c.execute(text("SELECT pos_item_id, product_id, amount FROM pos_item_norm_lines WHERE measure_id IS NULL ORDER BY 1, 2")).all()
            assert lines == before
            assert c.scalar(text("SELECT amount FROM measures WHERE code = 'oz'")) == 30
    finally:
        command.upgrade(cfg, "head")
        engine.dispose()  # pooled connections cached the dropped measure_kind type in their prepared statements
