"""Sites (HQ, C2) with their own bar and kitchen; POS reports per site, split by the item's station
(agent-room replies 146-154)."""

import os
import uuid
from decimal import Decimal

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from tests.conftest import BACKEND_DIR, TEST_DB_URL
from tests.test_inventory import complete, count, start
from tests.test_posting import assert_journal_consistent, balance
from tests.test_sales import FULL_STOCK, GRAMS, REFERENCE, kitchen, post, site, stock_up, upload, yesterday  # noqa: F401  (fixture)

P = "/api/v1"


# --------------------------------------------------------------------- sites
def test_admin_creates_a_site_with_its_bar_and_kitchen(client, admin_h, manager_h, staff_h):
    assert client.post(f"{P}/sites", json={"name": "HQ"}, headers=manager_h).status_code == 403  # admin only (reply 147)
    assert client.post(f"{P}/sites", json={"name": "HQ"}, headers=staff_h).status_code == 403
    r = client.post(f"{P}/sites", json={"name": "HQ"}, headers=admin_h)
    assert r.status_code == 201, r.text
    hq = r.json()
    assert sorted((p["kind"], p["name"]) for p in hq["places"]) == [("bar", "HQ Bar"), ("kitchen", "HQ Kitchen")]
    assert client.post(f"{P}/sites", json={"name": "hq"}, headers=admin_h).status_code == 409
    assert [s["name"] for s in client.get(f"{P}/sites", headers=staff_h).json()] == ["HQ"]
    locs = {x["name"]: x for x in client.get(f"{P}/locations", headers=staff_h).json()}
    assert (locs["HQ Bar"]["site_name"], locs["HQ Bar"]["kind"]) == ("HQ", "bar")

    # locations are admin-only too; a site's bar and kitchen stay, and no more are added (owner, reply 162)
    bar = next(p["id"] for p in hq["places"] if p["kind"] == "bar")
    body = {"name": "HQ Bar 2", "site_id": hq["id"], "kind": "bar"}
    assert client.post(f"{P}/locations", json=body, headers=manager_h).status_code == 403
    assert client.patch(f"{P}/locations/{bar}", json={"name": "Old bar"}, headers=manager_h).status_code == 403
    for b in (body, {"name": "X", "site_id": hq["id"]}, {"name": "X", "kind": "bar"}):
        r = client.post(f"{P}/locations", json=b, headers=admin_h)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "fixed_places"
    r = client.patch(f"{P}/locations/{bar}", json={"is_active": False}, headers=admin_h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "fixed_places"
    for b in ({"name": "Main bar"}, {"description": "x"}, {"name": "Main bar", "is_active": True}):  # no renaming either (reply 168)
        r = client.patch(f"{P}/locations/{bar}", json=b, headers=admin_h)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "fixed_places"
    assert client.patch(f"{P}/locations/{bar}", json={"is_active": True}, headers=admin_h).status_code == 200  # turning on: allowed
    other = client.post(f"{P}/locations", json={"name": "Storage"}, headers=admin_h)  # outside the sites: as before
    assert other.status_code == 201 and other.json()["site_id"] is None
    assert client.patch(f"{P}/locations/{other.json()['id']}", json={"is_active": False}, headers=admin_h).status_code == 200
    assert client.patch(f"{P}/sites/{hq['id']}", json={"name": "Head"}, headers=manager_h).status_code == 403
    assert client.patch(f"{P}/sites/{hq['id']}", json={"name": "Head"}, headers=admin_h).json()["name"] == "Head"


# ---------------------------------------------------------- POS per site
def test_a_report_is_split_into_the_bar_and_the_kitchen_of_its_site(client, db, admin_h, staff_h, kitchen):
    stock_up(client, admin_h, kitchen, FULL_STOCK)
    fries = kitchen["KIT-FRIES"]
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [
        {"product_id": fries, "location_id": kitchen["bar"], "qty": "1000", "qty_unit": "g", "unit_price": "0"}]}, headers=admin_h)
    assert r.status_code == 201, r.text
    rep = upload(client, staff_h).json()
    jager = next(x["pos_item_id"] for x in rep["unmapped"] if x["code"] == "001877")
    r = client.put(f"{P}/pos-items/{jager}", json={"station": "bar", "components": [{"product_id": fries, "qty": "10", "qty_unit": "g"}]},
                   headers=admin_h)
    assert r.status_code == 200 and r.json()["station"] == "bar"

    rep = client.get(f"{P}/sales-imports/{rep['id']}", headers=staff_h).json()
    assert rep["site_name"] == "HQ" and rep["missing_places"] == []
    at = {(i["product_sku"], i["location_kind"]): Decimal(i["qty_base"]) for i in rep["items"]}
    assert at[("KIT-FRIES", "kitchen")] == REFERENCE["KIT-FRIES"] and at[("KIT-FRIES", "bar")] == 230
    bar_fries = next(i for i in rep["items"] if i["product_sku"] == "KIT-FRIES" and i["location_kind"] == "bar")
    assert Decimal(bar_fries["balance_base"]) == 1000 and bar_fries["location_id"] == kitchen["bar"]

    # a corrected product used at both places needs the place
    amb = post(client, staff_h, rep, acknowledge_unmapped=True, lines=[{"product_id": fries, "qty_base": "200"}])
    assert amb.status_code == 422 and amb.json()["detail"]["code"] == "location_required"
    done = post(client, staff_h, rep, acknowledge_unmapped=True, lines=[{"product_id": fries, "location_id": kitchen["bar"], "qty_base": "200"}])
    assert done.status_code == 200, done.text
    lines = db.execute(text("SELECT product_id, location_from_id, qty_base FROM stock_document_lines WHERE document_id = :d AND product_id = :p"),
                       {"d": done.json()["write_off_id"], "p": fries}).all()
    assert sorted((loc, Decimal(q)) for _, loc, q in lines) == sorted([(kitchen["loc"], REFERENCE["KIT-FRIES"]), (kitchen["bar"], Decimal(200))])
    assert balance(db, fries, kitchen["bar"]) == 800
    assert balance(db, fries, kitchen["loc"]) == FULL_STOCK["KIT-FRIES"] - REFERENCE["KIT-FRIES"]

    # counted at the kitchen only: a correction compensates the kitchen, the bar's fries are simply rewritten
    inv = start(client, admin_h, {"main": kitchen["loc"]}, "main")
    assert count(client, admin_h, inv, fries, [(FULL_STOCK["KIT-FRIES"] - 2025, "g")]).status_code == 200
    assert complete(client, admin_h, inv).status_code == 200
    body = {"document_id": str(uuid.uuid4()), "reversal_id": str(uuid.uuid4()), "lines": [
        {"product_id": fries, "location_id": kitchen["loc"], "qty_base": "2000"},
        {"product_id": fries, "location_id": kitchen["bar"], "qty_base": "250"}]}
    c = client.post(f"{P}/sales-imports/{rep['id']}/correct", json=body, headers=admin_h)
    assert c.status_code == 200, c.text
    comp = db.execute(text("SELECT l.location_from_id, l.location_to_id, l.qty_base FROM stock_document_lines l "
                           "JOIN stock_documents d ON d.id = l.document_id WHERE d.sales_import_id = :i AND d.type = 'inventory_adjustment'"),
                      {"i": rep["id"]}).all()
    assert [(f, t, Decimal(q)) for f, t, q in comp] == [(kitchen["loc"], None, Decimal(-25))]  # target - old = 2000 - 2025
    assert balance(db, fries, kitchen["loc"]) == FULL_STOCK["KIT-FRIES"] - 2025  # stays as counted
    assert balance(db, fries, kitchen["bar"]) == 750
    assert_journal_consistent(db)


def test_each_site_has_its_own_day_and_its_own_places(client, db, admin_h, staff_h, kitchen):
    c2 = site(client, admin_h, "C2")
    hq_rep = upload(client, staff_h)
    assert hq_rep.status_code == 201
    c2_rep = upload(client, staff_h, site_id=c2["id"])  # the same day and file at the other site: allowed
    assert c2_rep.status_code == 201, c2_rep.text
    again = upload(client, staff_h, site_id=c2["id"])
    assert again.status_code == 201  # an unposted draft of the same site and day is replaced
    rep = again.json()
    assert rep["site_name"] == "C2"
    assert {i["location_id"] for i in rep["items"]} == {c2["kitchen"]}

    lines = [{"product_id": kitchen[s], "location_id": c2["kitchen"], "qty": str(q), "unit_price": "0"} | ({"qty_unit": "g"} if s in GRAMS else {})
             for s, q in FULL_STOCK.items()]
    assert client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": lines}, headers=admin_h).status_code == 201
    assert post(client, staff_h, rep, acknowledge_unmapped=True).status_code == 200
    assert balance(db, kitchen["KIT-FISH"], c2["kitchen"]) == 16 and balance(db, kitchen["KIT-FISH"], kitchen["loc"]) == 0
    rows = client.get(f"{P}/stock", params={"site_id": c2["id"]}, headers=staff_h).json()  # left menu "Storage" (reply 171)
    assert rows and {r["location_id"] for r in rows} == {c2["kitchen"]}
    assert client.get(f"{P}/stock", params={"site_id": kitchen["site"]}, headers=staff_h).json() == []  # HQ has nothing
    again = upload(client, staff_h, site_id=c2["id"])
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_posted"

    # pending days follow the site of the place: C2 reported yesterday, HQ never did
    r = client.get(f"{P}/sales-imports/pending-days", params={"location_id": c2["bar"]}, headers=staff_h).json()
    assert r["last_imported"] == yesterday(client, staff_h).isoformat()
    r = client.get(f"{P}/sales-imports/pending-days", params={"location_id": kitchen["loc"]}, headers=staff_h).json()
    assert r["last_imported"] is None


def test_a_site_without_an_active_bar_cannot_write_off_bar_items(client, engine, admin_h, staff_h, kitchen):
    """The API never deactivates a site's bar (reply 162); a bar made inactive before that (or by hand) still gives a
    clear 422, not a 500."""
    rep = upload(client, staff_h).json()
    jager = next(x["pos_item_id"] for x in rep["unmapped"] if x["code"] == "001877")
    r = client.put(f"{P}/pos-items/{jager}", json={"station": "bar", "components": [{"product_id": kitchen["KIT-FISH"], "qty": "1"}]},
                   headers=admin_h)
    assert r.status_code == 200
    with engine.begin() as c:
        c.execute(text("UPDATE locations SET is_active = false WHERE id = :i"), {"i": kitchen["bar"]})
    rep = client.get(f"{P}/sales-imports/{rep['id']}", headers=staff_h).json()
    assert rep["missing_places"] == ["bar"]
    r = post(client, staff_h, rep, acknowledge_unmapped=True)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_place"
    with engine.begin() as c:  # an archived site (Archive itself is tested below)
        c.execute(text("UPDATE sites SET is_active = false WHERE id = :i"), {"i": kitchen["site"]})
    r = upload(client, staff_h, site_id=kitchen["site"], day=yesterday(client, staff_h).replace(day=1))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "inactive_site"


def test_skip_items_are_never_written_off_and_cannot_have_a_norm(client, admin_h, kitchen):
    rep = upload(client, admin_h).json()
    ids = [x["pos_item_id"] for x in rep["unmapped"]]
    r = client.post(f"{P}/pos-items/station", json={"ids": ids, "station": "bar"}, headers=admin_h)
    assert r.status_code == 200 and {i["station"] for i in r.json()} == {"bar"}
    rep = client.get(f"{P}/sales-imports/{rep['id']}", headers=admin_h).json()
    assert len(rep["unmapped"]) == 48 and rep["skipped"] == []  # bar items without a norm: still listed (reply 154)


# ----------------------------------------------------------------- migration
def test_migration_turns_the_bigger_location_into_hq(engine):
    """0013: the location with more products in stock becomes the HQ kitchen, the other one the C2 kitchen (reply 149);
    bars are new; POS items get a station; reports get the site of their location; usage rows get the location."""
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    try:
        command.downgrade(cfg, "0012")
        with engine.begin() as c:
            c.execute(text("DELETE FROM locations"))
            c.execute(text("UPDATE categories SET area = 'bar' WHERE code = 'alcohol'"))
            c.execute(text("UPDATE categories SET area = 'kitchen' WHERE code = 'food_ingredients'"))
            uid = c.execute(text("INSERT INTO users (username, password_hash, role) VALUES ('boss', 'x', 'admin') RETURNING id")).scalar()
            freezer = c.execute(text("INSERT INTO locations (name) VALUES ('Freezer') RETURNING id")).scalar()  # older, smaller
            kit = c.execute(text("INSERT INTO locations (name) VALUES ('Kitchen') RETURNING id")).scalar()
            cat = dict(c.execute(text("SELECT code, id FROM categories")).all())
            pids = [c.execute(text("INSERT INTO products (name, sku, category_id, unit, base_unit, unit_size) VALUES "
                                   "(:n, :n, :c, 'pcs', 'pcs', 1) RETURNING id"), {"n": n, "c": cat[k]}).scalar()
                    for n, k in (("Fish", "food_ingredients"), ("Bun", "food_ingredients"), ("Vodka", "alcohol"))]
            for loc, pid in ((kit, pids[0]), (kit, pids[1]), (freezer, pids[0])):
                c.execute(text("INSERT INTO stock_balances (product_id, location_id, qty_base) VALUES (:p, :l, 5)"), {"p": pid, "l": loc})
            items = {}
            for code, nk in (("1", True), ("2", False), ("3", False)):
                items[code] = c.execute(text("INSERT INTO pos_items (code, name, not_kitchen) VALUES (:c, :c, :k) RETURNING id"),
                                        {"c": code, "k": nk}).scalar()
            c.execute(text("INSERT INTO pos_item_components (pos_item_id, product_id, qty_base) VALUES (:i, :p, 1)"), {"i": items["2"], "p": pids[0]})  # kitchen
            c.execute(text("INSERT INTO pos_item_components (pos_item_id, product_id, qty_base) VALUES (:i, :p, 30)"), {"i": items["3"], "p": pids[2]})  # vodka: bar
            imp = {}
            for name, status, loc in (("draft", "draft", None), ("old", "voided", freezer)):
                imp[name] = c.execute(text(
                    "INSERT INTO sales_imports (id, sales_date, file_name, file_sha256, content_sha256, status, total_qty, warnings, "
                    "location_id, uploaded_by) VALUES (gen_random_uuid(), now()::date, '', 'x', :h, :s, 1, '[]', :l, :u) RETURNING id"),
                    {"h": name, "s": status, "l": loc, "u": uid}).scalar()
            c.execute(text("INSERT INTO sales_import_usage (import_id, pos_code, pos_name, sold_qty, product_id, per_unit_base, qty_base) "
                           "VALUES (:i, '2', '2', 1, :p, 1, 1)"), {"i": imp["old"], "p": pids[0]})
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            sites = dict(c.execute(text("SELECT name, id FROM sites")).all())
            assert set(sites) == {"HQ", "C2"}
            locs = {r[0]: r[1:] for r in c.execute(text("SELECT id, name, site_id, kind::text FROM locations"))}
            assert locs[kit] == ("HQ Kitchen", sites["HQ"], "kitchen") and locs[freezer] == ("C2 Kitchen", sites["C2"], "kitchen")
            assert sorted(v for v in locs.values() if v[2] == "bar") == sorted([("HQ Bar", sites["HQ"], "bar"), ("C2 Bar", sites["C2"], "bar")])
            st = dict(c.execute(text("SELECT code, station::text FROM pos_items")).all())
            assert st == {"1": "bar", "2": "kitchen", "3": "bar"}
            rep_sites = dict(c.execute(text("SELECT content_sha256, site_id FROM sales_imports")).all())
            assert rep_sites == {"draft": sites["HQ"], "old": sites["C2"]}
            assert c.scalar(text("SELECT location_id FROM sales_import_usage")) == freezer
            assert c.scalar(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'categories' AND column_name = 'area'")) == 0
    finally:
        command.upgrade(cfg, "head")


def test_products_and_stock_of_a_site(client, admin_h, staff_h, kitchen):
    """The Stock / Products tabs of a site (replies 172-175): the shared catalog with the site's stock and the minimums
    of its places; Bar / Kitchen narrows to one place."""
    stock_up(client, admin_h, kitchen, {"KIT-FISH": 2, "KIT-WINGS": 500})
    fish, wings = kitchen["KIT-FISH"], kitchen["KIT-WINGS"]
    client.patch(f"{P}/products/{fish}", json={"location_mins": [{"location_id": kitchen["loc"], "min_stock_base": "3"}]}, headers=admin_h)
    c2 = site(client, admin_h, "C2")
    page = client.get(f"{P}/products", params={"site_id": kitchen["site"]}, headers=staff_h).json()
    by = {i["sku"]: i for i in page["items"]}
    assert len(by) == page["total"] and "KIT-FRIES" in by  # the whole catalog
    assert (Decimal(by["KIT-FISH"]["here_qty_base"]), Decimal(by["KIT-FISH"]["here_min_base"]), by["KIT-FISH"]["here_low"]) == (2, 3, True)
    assert (Decimal(by["KIT-WINGS"]["here_qty_base"]), by["KIT-WINGS"]["here_min_base"], by["KIT-WINGS"]["here_low"]) == (500, None, False)
    low = client.get(f"{P}/products", params={"site_id": kitchen["site"], "low_stock": "true"}, headers=staff_h).json()
    assert [i["sku"] for i in low["items"]] == ["KIT-FISH"]
    bar = client.get(f"{P}/products", params={"site_id": kitchen["site"], "place": "bar"}, headers=staff_h).json()
    assert bar["items"] == []  # nothing kept at the bar
    kit = client.get(f"{P}/products", params={"site_id": kitchen["site"], "place": "kitchen"}, headers=staff_h).json()
    assert {i["sku"] for i in kit["items"]} == {"KIT-FISH", "KIT-WINGS"}
    other = client.get(f"{P}/products", params={"site_id": c2["id"]}, headers=staff_h).json()
    assert all(Decimal(i["here_qty_base"]) == 0 and not i["here_low"] for i in other["items"])

    rows = {r["product_id"]: r for r in client.get(f"{P}/stock", params={"site_id": kitchen["site"]}, headers=staff_h).json()}
    assert rows[fish]["is_low_stock"] and not rows[wings]["is_low_stock"]  # the place minimum decides here


def test_only_a_site_with_nothing_recorded_can_be_deleted(client, admin_h, manager_h, staff_h, kitchen):
    """Delete a site with its bar and kitchen (owner, reply 177): admin only; a site with history stays."""
    stock_up(client, admin_h, kitchen, {"KIT-FISH": 2})
    fish = kitchen["KIT-FISH"]
    c2 = site(client, admin_h, "C2")
    c2_kitchen = c2["kitchen"]
    # a place minimum alone is a setting, not history: it goes with the site
    r = client.patch(f"{P}/products/{fish}", json={"location_mins": [{"location_id": kitchen["loc"], "min_stock_base": "3"},
                                                                       {"location_id": c2_kitchen, "min_stock_base": "1"}]}, headers=admin_h)
    assert r.status_code == 200, r.text

    assert client.delete(f"{P}/sites/{c2['id']}", headers=manager_h).status_code == 403
    assert client.delete(f"{P}/sites/{c2['id']}", headers=staff_h).status_code == 403
    assert client.delete(f"{P}/sites/{c2['id']}", headers=admin_h).status_code == 204
    assert client.delete(f"{P}/sites/{c2['id']}", headers=admin_h).status_code == 404
    assert [s["name"] for s in client.get(f"{P}/sites", params={"active": "all"}, headers=staff_h).json()] == ["HQ"]
    assert not [x for x in client.get(f"{P}/locations", params={"active": "all"}, headers=staff_h).json() if x["name"].startswith("C2")]
    mins = client.get(f"{P}/products/{fish}", headers=staff_h).json()["location_mins"]
    assert [m["location_id"] for m in mins] == [kitchen["loc"]]

    c3 = site(client, admin_h, "C3")  # so that HQ is not the last one
    r = client.delete(f"{P}/sites/{kitchen['site']}", headers=admin_h)  # HQ has a receipt and stock
    assert r.status_code == 409 and r.json()["detail"]["code"] == "site_in_use"
    assert "documents" in r.json()["detail"]["message"]
    assert [s["name"] for s in client.get(f"{P}/sites", headers=staff_h).json()] == ["HQ", "C3"]

    # a POS day alone keeps a site too
    assert upload(client, staff_h, site_id=c3["id"]).status_code in (200, 201)
    r = client.delete(f"{P}/sites/{c3['id']}", headers=admin_h)
    assert r.status_code == 409 and "POS days" in r.json()["detail"]["message"]


def test_the_last_site_cannot_be_deleted(client, admin_h):
    only = site(client, admin_h, "Solo")
    r = client.delete(f"{P}/sites/{only['id']}", headers=admin_h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "last_site"


def test_dashboard_counts_low_stock_per_site(client, admin_h, staff_h, kitchen):
    """The Low stock tile splits by site, each a link to its Products (reply 178)."""
    stock_up(client, admin_h, kitchen, {"KIT-FISH": 2})
    c2 = site(client, admin_h, "C2")
    client.patch(f"{P}/products/{kitchen['KIT-FISH']}", json={"location_mins": [{"location_id": kitchen["loc"], "min_stock_base": "3"},
                                                                                 {"location_id": c2["kitchen"], "min_stock_base": "1"},
                                                                                 {"location_id": c2["bar"], "min_stock_base": "1"}]}, headers=admin_h)
    d = client.get(f"{P}/dashboard", headers=staff_h).json()
    assert {s["name"]: s["low_count"] for s in d["sites"]} == {"HQ": 1, "C2": 1}  # one product, counted once per site


def test_archive_hides_a_site_with_history_and_restore_brings_it_back(client, admin_h, manager_h, staff_h, kitchen):
    """Archive is its own button (owner, reply 180): a site with history is hidden, its documents stay; Restore."""
    fish = kitchen["KIT-FISH"]
    c2 = site(client, admin_h, "C2")
    w = {"fish": fish, "c2": c2["kitchen"]}
    doc = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [
        {"product_id": fish, "location_id": c2["kitchen"], "qty": "2", "unit_price": "0"}]}, headers=admin_h)
    assert doc.status_code == 201, doc.text

    assert client.post(f"{P}/sites/{c2['id']}/archive", headers=manager_h).status_code == 403
    r = client.post(f"{P}/sites/{c2['id']}/archive", headers=admin_h)  # still holds the fish
    assert r.status_code == 409 and r.json()["detail"]["code"] == "site_has_stock" and r.json()["detail"]["count"] == 1
    r = client.patch(f"{P}/sites/{c2['id']}", json={"is_active": False}, headers=admin_h)  # the same checks on PATCH
    assert r.status_code == 409 and r.json()["detail"]["code"] == "site_has_stock"
    off = client.post(f"{P}/write-offs", json={"id": str(uuid.uuid4()), "reason": "breakage",
                                               "lines": [{"product_id": fish, "location_id": c2["kitchen"], "qty": "2"}]}, headers=admin_h)
    assert off.status_code == 201, off.text
    inv = start(client, staff_h, w, location="c2")
    r = client.post(f"{P}/sites/{c2['id']}/archive", headers=admin_h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "site_counting"
    assert client.post(f"{P}/inventories/{inv['id']}/cancel", headers=admin_h).status_code == 200

    r = client.delete(f"{P}/sites/{c2['id']}", headers=admin_h)  # history: Delete refuses and points to Archive
    assert r.status_code == 409 and "Archive" in r.json()["detail"]["message"]
    r = client.post(f"{P}/sites/{c2['id']}/archive", headers=admin_h)
    assert r.status_code == 200, r.text
    assert not r.json()["is_active"] and not any(p["is_active"] for p in r.json()["places"])
    assert [s["name"] for s in client.get(f"{P}/sites", headers=staff_h).json()] == ["HQ"]  # gone from the Stock menu
    assert [s["name"] for s in client.get(f"{P}/dashboard", headers=staff_h).json()["sites"]] == ["HQ"]
    assert upload(client, staff_h, site_id=c2["id"]).status_code == 422  # no POS reports for it
    assert client.get(f"{P}/documents/{doc.json()['id']}", headers=staff_h).status_code == 200  # its documents still open
    r = client.post(f"{P}/sites/{kitchen['site']}/archive", headers=admin_h)  # HQ is now the last one
    assert r.status_code == 409 and r.json()["detail"]["code"] == "last_site"

    r = client.patch(f"{P}/locations/{c2['bar']}", json={"is_active": True}, headers=admin_h)  # not around the archive
    assert r.status_code == 409 and r.json()["detail"]["code"] == "site_archived"
    pending = client.get(f"{P}/sales-imports/pending-days", params={"location_id": c2["kitchen"]}, headers=staff_h).json()
    assert pending["days"] == [] and pending["last_imported"] is None
    assert client.post(f"{P}/sites/{c2['id']}/restore", headers=manager_h).status_code == 403
    r = client.post(f"{P}/sites/{c2['id']}/restore", headers=admin_h)
    assert r.status_code == 200 and r.json()["is_active"]
    assert sorted(p["kind"] for p in r.json()["places"] if p["is_active"]) == ["bar", "kitchen"]
    assert [s["name"] for s in client.get(f"{P}/sites", headers=staff_h).json()] == ["HQ", "C2"]


def test_a_delivery_goes_to_one_site(client, admin_h, kitchen):
    """The delivery form picks a site and puts each product into its bar or kitchen (owner, reply 225): lines of one
    delivery never go to two sites."""
    c2 = site(client, admin_h, "C2")
    line = lambda loc: {"product_id": kitchen["KIT-FISH"], "location_id": loc, "qty": "1"}  # noqa: E731
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [line(kitchen["loc"]), line(c2["bar"])]}, headers=admin_h)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "mixed_sites"
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [line(kitchen["loc"]), line(kitchen["bar"])]}, headers=admin_h)
    assert r.status_code == 201, r.text  # the bar and the kitchen of one site
