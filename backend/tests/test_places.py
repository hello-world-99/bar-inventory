"""A bar product never moves in a kitchen and the other way round (owner, agent-room reply 238; reviewer, 239); a
transfer may name two sites and each product goes between the places of its own kind (reply 240)."""

import uuid

from sqlalchemy import text

from tests.test_inventory import complete, count, start
from tests.test_posting import assert_journal_consistent, balance
from tests.test_sales import P, bar_product, kitchen, site  # noqa: F401  (fixture)


def _doc(client, h, path, body):
    return client.post(f"{P}/{path}", json={"id": str(uuid.uuid4())} | body, headers=h)


def test_products_stay_in_their_own_place(client, db, engine, admin_h, kitchen):
    fish, tonic, k, b = kitchen["KIT-FISH"], bar_product(client, admin_h), kitchen["loc"], kitchen["bar"]
    r = _doc(client, admin_h, "receipts", {"lines": [{"product_id": fish, "location_id": b, "qty": "2"}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "wrong_place"
    assert _doc(client, admin_h, "receipts", {"lines": [{"product_id": fish, "location_id": k, "qty": "5"},
                                                         {"product_id": tonic, "location_id": b, "qty": "2"}]}).status_code == 201
    r = _doc(client, admin_h, "transfers", {"from_location_id": k, "to_location_id": b, "lines": [{"product_id": fish, "qty": "1"}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "wrong_place"  # the bar cannot take fish
    r = _doc(client, admin_h, "write-offs", {"reason": "spoilage", "lines": [{"product_id": fish, "location_id": b, "qty": "1"}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "wrong_place"
    inv = start(client, admin_h, {"main": b}, "main")
    r = count(client, admin_h, inv, fish, [(1, None)])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "wrong_place"
    assert count(client, admin_h, inv, tonic, [(2, None)]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200

    # stock already in the wrong place (from before the rule) can still leave: a count takes it down
    with engine.begin() as c:
        c.execute(text("UPDATE products SET place_kind = 'bar' WHERE id = :p"), {"p": fish})
    assert _doc(client, admin_h, "receipts", {"lines": [{"product_id": fish, "location_id": b, "qty": "3"}]}).status_code == 201
    with engine.begin() as c:
        c.execute(text("UPDATE products SET place_kind = 'kitchen' WHERE id = :p"), {"p": fish})
    inv = start(client, admin_h, {"main": b}, "main")  # the fish is on its list: it has stock there
    assert count(client, admin_h, inv, fish, [(0, None)]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200
    assert balance(db, fish, b) == 0

    # the place of a product changes only when nothing of it is left in the old one
    r = client.patch(f"{P}/products/{fish}", json={"place_kind": "bar"}, headers=admin_h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "place_has_stock"
    assert client.patch(f"{P}/products/{tonic}", json={"name": "Tonic water"}, headers=admin_h).json()["place_kind"] == "bar"
    assert_journal_consistent(db)


def test_a_transfer_between_sites_follows_each_product(client, db, admin_h, kitchen):
    fish, tonic = kitchen["KIT-FISH"], bar_product(client, admin_h)
    c2 = site(client, admin_h, "C2")
    assert _doc(client, admin_h, "receipts", {"lines": [{"product_id": fish, "location_id": kitchen["loc"], "qty": "5"},
                                                         {"product_id": tonic, "location_id": kitchen["bar"], "qty": "2"}]}).status_code == 201
    r = _doc(client, admin_h, "transfers", {"from_site_id": kitchen["site"], "to_site_id": c2["id"],
                                            "lines": [{"product_id": fish, "qty": "2"}, {"product_id": tonic, "qty": "1"}]})
    assert r.status_code == 201, r.text
    assert (balance(db, fish, kitchen["loc"]), balance(db, fish, c2["kitchen"])) == (3, 2)
    assert (balance(db, tonic, kitchen["bar"]), balance(db, tonic, c2["bar"])) == (1000, 1000)
    bad = _doc(client, admin_h, "transfers", {"from_site_id": c2["id"], "to_site_id": c2["id"], "lines": [{"product_id": fish, "qty": "1"}]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "same_location"
    mixed = _doc(client, admin_h, "transfers", {"from_site_id": c2["id"], "to_location_id": kitchen["loc"], "lines": [{"product_id": fish, "qty": "1"}]})
    assert mixed.status_code == 422
    assert_journal_consistent(db)
