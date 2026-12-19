"""Daily shopping checklist and shopping list (owner, agent-room replies 355-358; rules P1-P5 of reply 357), one per site,
without stores (reply 380)."""

import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.services import posting, shopping_seed
from tests.conftest import BACKEND_DIR, TEST_DB_URL
from tests.test_concurrency import _parallel

P = "/api/v1/shopping"


SITE = {"hq": 0, "c2": 0}  # set by the fixture: the helpers below work on HQ unless told otherwise


@pytest.fixture
def paper(engine) -> dict[str, int]:
    """Sites HQ and C2; the paper's items in HQ only. Item ids by name."""
    with engine.begin() as conn:
        SITE["hq"] = conn.scalar(text("INSERT INTO sites (name) VALUES ('HQ') RETURNING id"))
        SITE["c2"] = conn.scalar(text("INSERT INTO sites (name) VALUES ('C2') RETURNING id"))
        shopping_seed.seed(conn, SITE["hq"])
        return {name: i for i, name in conn.execute(text("SELECT id, name FROM shop_items"))}


def at(site="hq", **kw) -> dict:
    return {"site_id": SITE[site], **kw}


def today(client, h) -> date:
    r = client.get(f"{P}/today", params=at(), headers=h)
    assert r.status_code == 200, r.text
    return date.fromisoformat(r.json()["business_date"])


def mark(client, h, day, item, status="buy", **kw):
    return client.put(f"{P}/days/{day.isoformat()}/items/{item}", json={"status": status, **kw}, headers=h)


def bought(client, h, day, item, value=True):
    return client.put(f"{P}/days/{day.isoformat()}/items/{item}/bought", json={"bought": value}, headers=h)


def shopping_list(client, h, day=None):
    r = client.get(f"{P}/list", params=at(**({"day": day.isoformat()} if day else {})), headers=h)
    assert r.status_code == 200, r.text
    j = r.json()
    names = lambda rows: [(row["item"]["name"], row["mark"]["business_date"]) for row in rows]  # noqa: E731
    return names(j["rows"]), names(j["earlier"])


def code(r) -> str:
    return r.json()["detail"]["code"]


def test_seed_is_the_paper_in_its_order(client, staff_h, paper, engine):
    cat = client.get(f"{P}/catalog", params=at(), headers=staff_h).json()
    assert len(cat) == 70 and "store_id" not in cat[0]
    assert [i["name"] for i in cat][:2] == ["White Cheese", "Ginger Beer"]  # the paper's first store, then the next
    assert [i["name"] for i in cat][17:19] == ["Red plastic cups", "Orange Juice"]
    assert [i["name"] for i in cat][-4:] == ["Tomato", "Lettuce", "Pickle", "Buns"]
    items = {i["name"]: i for i in cat}
    assert (items["Trevi/Coke Zero"]["mark_kind"], items["Trevi/Coke Zero"]["variants"]) == ("variant", ["T", "CZ"])
    assert items["Coke/Sprite/Ginger Ale/Tonic Water"]["variants"] == ["C", "S", "GA", "T"]
    assert items["Chicken snacks"]["mark_kind"] == "count" and items["Chicken snacks"]["variants"] == []
    assert items["Heineken 0%"]["mark_kind"] == "check"
    with engine.begin() as conn:  # idempotent, and the owner's edits survive a second run
        conn.execute(text("UPDATE shop_items SET mark_kind = 'count' WHERE name = 'Rags'"))
        shopping_seed.seed(conn, SITE["hq"])
        assert conn.scalar(text("SELECT count(*) FROM shop_items")) == 70
        assert conn.scalar(text("SELECT mark_kind::text FROM shop_items WHERE name = 'Rags'")) == "count"


def test_roles(client, staff_h, manager_h, admin_h, paper):
    me = lambda h: set(client.get("/api/v1/auth/me", headers=h).json()["permissions"])  # noqa: E731
    assert "shopping_fill" in me(staff_h) and "manage_shopping" not in me(staff_h)
    assert {"shopping_fill", "manage_shopping"} <= me(manager_h) and {"shopping_fill", "manage_shopping"} <= me(admin_h)
    day = today(client, staff_h)
    assert mark(client, staff_h, day, paper["Onions"]).status_code == 200  # staff fill it in
    assert bought(client, staff_h, day, paper["Onions"]).status_code == 200
    assert client.post(f"{P}/items", json={"name": "Limes", "site_id": SITE["hq"]}, headers=staff_h).status_code == 403
    assert client.patch(f"{P}/items/{paper['Onions']}", json={"name": "Red onions"}, headers=staff_h).status_code == 403
    assert client.post(f"{P}/items", json={"name": "Limes", "site_id": SITE["hq"]}, headers=manager_h).status_code == 201
    assert client.patch(f"{P}/items/{paper['Onions']}", json={"name": "Red onions"}, headers=manager_h).status_code == 200


def test_p1_the_business_day_of_the_settings(client, db, staff_h, paper, monkeypatch):
    db.execute(text("UPDATE settings SET timezone = 'Asia/Seoul', business_day_starts_at = '06:00'"))
    db.commit()
    night = datetime(2026, 12, 16, 2, 0, tzinfo=ZoneInfo("Asia/Seoul"))  # 02:00 KST: still the business day of the 15th
    monkeypatch.setattr(posting, "db_now", lambda _db: night)
    assert today(client, staff_h) == date(2026, 12, 15)
    r = mark(client, staff_h, date(2026, 12, 16), paper["Onions"])
    assert r.status_code == 422 and code(r) == "future_day"
    assert client.get(f"{P}/days/2026-12-16", params=at(), headers=staff_h).status_code == 422
    assert mark(client, staff_h, date(2026, 12, 15), paper["Onions"]).status_code == 200
    assert mark(client, staff_h, date(2026, 12, 14), paper["Onions"]).status_code == 200  # earlier days can be corrected
    assert mark(client, staff_h, date(2025, 12, 1), paper["Onions"]).status_code == 422  # but not a year back


def test_marks_variants_counts_and_notes(client, staff_h, paper):
    day = today(client, staff_h)
    trevi, snacks, heineken = paper["Trevi/Coke Zero"], paper["Chicken snacks"], paper["Heineken 0%"]
    r = mark(client, staff_h, day, trevi)
    assert r.status_code == 422 and code(r) == "variant_required"
    r = mark(client, staff_h, day, trevi, variants=["XX"])
    assert r.status_code == 422 and code(r) == "unknown_variant"
    r = mark(client, staff_h, day, trevi, variants=["cz", "T"])
    assert r.status_code == 200 and r.json()["variants"] == ["T", "CZ"]  # the item's spelling and order
    assert mark(client, staff_h, day, trevi, "skip", variants=["T"]).json()["variants"] == []  # X: no variant
    r = mark(client, staff_h, day, paper["Onions"], variants=["T"])
    assert r.status_code == 422 and code(r) == "unknown_variant"

    # P5: a count item has V/X too; how many are left is optional, also with X
    r = mark(client, staff_h, day, snacks, "skip", left_qty="12")
    assert r.status_code == 200 and (r.json()["status"], r.json()["left_qty"]) == ("skip", "12.000")
    r = mark(client, staff_h, day, snacks, "buy", left_qty="2")
    assert r.status_code == 200 and r.json()["left_qty"] == "2.000"
    assert mark(client, staff_h, day, snacks, "buy").json()["left_qty"] is None
    assert mark(client, staff_h, day, snacks, "buy", left_qty="-1").status_code == 422
    r = mark(client, staff_h, day, paper["Onions"], left_qty="3")
    assert r.status_code == 422 and code(r) == "left_qty_not_allowed"

    r = mark(client, staff_h, day, heineken, note="  Cass   lemon ")
    assert r.status_code == 200 and r.json()["note"] == "Cass lemon" and r.json()["marked_by"] == "staff"
    rows = {row["item"]["name"]: row["mark"] for row in client.get(f"{P}/days/{day}", params=at(), headers=staff_h).json()["rows"]}
    assert rows["Heineken 0%"]["status"] == "buy" and rows["Chicken snacks"]["status"] == "buy" and rows["Onions"] is None
    assert len(rows) == 70

    assert client.delete(f"{P}/days/{day}/items/{heineken}", headers=staff_h).status_code == 204
    assert client.delete(f"{P}/days/{day}/items/{heineken}", headers=staff_h).status_code == 204  # nothing left: fine


def test_p2_mark_and_bought_do_not_overwrite_each_other(client, staff_h, admin_h, paper):
    day = today(client, staff_h)
    trevi, onions, water = paper["Trevi/Coke Zero"], paper["Onions"], paper["Water"]
    assert mark(client, staff_h, day, trevi, variants=["T"]).status_code == 200
    b = bought(client, staff_h, day, trevi).json()
    assert b["bought_by"] == "staff" and b["bought_at"]
    # a second "bought" by someone else keeps the first buyer
    assert bought(client, admin_h, day, trevi).json()["bought_by"] == "staff"
    # re-marking "buy" (another variant, a note) keeps "bought"
    r = mark(client, admin_h, day, trevi, variants=["T", "CZ"], note="2 boxes")
    assert r.status_code == 200 and r.json()["bought_at"] == b["bought_at"] and r.json()["marked_by"] == "admin"
    # X or clearing a bought mark: 409, not 500
    r = mark(client, staff_h, day, trevi, "skip")
    assert r.status_code == 409 and code(r) == "bought"
    r = client.delete(f"{P}/days/{day}/items/{trevi}", headers=staff_h)
    assert r.status_code == 409 and code(r) == "bought"
    # untick, then X is fine
    assert bought(client, staff_h, day, trevi, False).json()["bought_at"] is None
    assert mark(client, staff_h, day, trevi, "skip").status_code == 200
    # "bought" only on a mark to buy
    r = bought(client, staff_h, day, trevi)
    assert r.status_code == 409 and code(r) == "not_to_buy"
    r = bought(client, staff_h, day, onions)  # no mark at all
    assert r.status_code == 409 and code(r) == "not_to_buy"
    assert mark(client, staff_h, day, water).status_code == 200
    assert bought(client, staff_h, day, water).status_code == 200


def test_p3_simultaneous_first_marks_of_one_cell(client, db, staff_h, admin_h, paper):
    day = today(client, staff_h)
    hs = [staff_h, admin_h] * 3
    results = _parallel(6, lambda c, i: mark(c, hs[i], day, paper["Lemons"], "buy" if i % 2 else "skip"))
    assert [r.status_code for r in results] == [200] * 6
    assert db.scalar(text("SELECT count(*) FROM shop_marks WHERE item_id = :i"), {"i": paper["Lemons"]}) == 1


def test_p4_not_bought_from_earlier_days(client, db, staff_h, paper):
    t = today(client, staff_h)
    mon, tue, wed = t - timedelta(days=2), t - timedelta(days=1), t
    lemons, butter, fish = paper["Lemons"], paper["Butter"], paper["Fish"]
    assert mark(client, staff_h, mon, lemons).status_code == 200  # Monday: buy, not bought
    assert mark(client, staff_h, mon, butter).status_code == 200
    assert mark(client, staff_h, mon, fish).status_code == 200
    assert bought(client, staff_h, mon, fish).status_code == 200  # bought on Monday: never carried
    db.execute(text("UPDATE shop_marks SET bought_at = bought_at - interval '2 days' WHERE item_id = :i"), {"i": fish})
    db.commit()

    now, earlier = shopping_list(client, staff_h, tue)  # Tuesday: nothing marked -> Monday's are carried
    assert now == [] and earlier == [("Lemons", mon.isoformat()), ("Butter", mon.isoformat())]  # in the paper's order
    assert mark(client, staff_h, wed, lemons, "skip").status_code == 200  # Wednesday X: no longer needed
    assert mark(client, staff_h, wed, butter).status_code == 200  # Wednesday V: only in "today"
    now, earlier = shopping_list(client, staff_h, wed)
    assert now == [("Butter", wed.isoformat())] and earlier == []
    now, earlier = shopping_list(client, staff_h, tue)  # looking back at Tuesday: Wednesday's marks are later
    assert earlier == [("Lemons", mon.isoformat()), ("Butter", mon.isoformat())]

    # only the last 7 days
    old = t - timedelta(days=8)
    assert mark(client, staff_h, old, paper["Onions"]).status_code == 200
    assert ("Onions", old.isoformat()) not in shopping_list(client, staff_h)[1]
    # a carried row ticked today stays in the list for the rest of the day; it is bought on its own day
    assert mark(client, staff_h, tue, paper["Water"]).status_code == 200
    assert ("Water", tue.isoformat()) in shopping_list(client, staff_h)[1]
    assert bought(client, staff_h, tue, paper["Water"]).status_code == 200
    rows = client.get(f"{P}/list", params=at(), headers=staff_h).json()["earlier"]
    water = next(r for r in rows if r["item"]["name"] == "Water")
    assert water["mark"]["bought_by"] == "staff" and water["mark"]["business_date"] == tue.isoformat()


def test_week_history_and_name_snapshot(client, staff_h, manager_h, paper):
    t = today(client, staff_h)
    monday = t - timedelta(days=t.weekday())
    assert mark(client, staff_h, monday, paper["Fish"]).status_code == 200
    assert client.patch(f"{P}/items/{paper['Fish']}", json={"name": "Salmon"}, headers=manager_h).status_code == 200
    w = client.get(f"{P}/week", params=at(start=monday.isoformat()), headers=staff_h).json()
    assert w["days"][0] == monday.isoformat() and len(w["days"]) == 7
    row = next(r for r in w["rows"] if r["item"]["id"] == paper["Fish"])
    assert row["item"]["name"] == "Salmon" and row["marks"][0]["item_name"] == "Fish"  # history keeps the old name
    assert row["marks"][0]["status"] == "buy" and row["marks"][1:] == [None] * 6


def test_hidden_items(client, staff_h, manager_h, paper):
    day = today(client, staff_h)
    onions, water = paper["Onions"], paper["Water"]
    assert mark(client, staff_h, day, onions).status_code == 200
    for item in (onions, water):
        assert client.patch(f"{P}/items/{item}", json={"is_active": False}, headers=manager_h).status_code == 200
    rows = {r["item"]["name"] for r in client.get(f"{P}/days/{day}", params=at(), headers=staff_h).json()["rows"]}
    assert "Onions" in rows and "Water" not in rows  # N2: a hidden item stays visible on a day it was marked
    assert mark(client, staff_h, day, onions, note="edit").status_code == 200  # and its mark can be edited
    r = mark(client, staff_h, day, water)
    assert r.status_code == 409 and code(r) == "hidden_item"
    staff_cat = {i["name"] for i in client.get(f"{P}/catalog", params=at(), headers=staff_h).json()}
    mgr_cat = {i["name"] for i in client.get(f"{P}/catalog", params=at(), headers=manager_h).json()}
    assert "Water" not in staff_cat and "Water" in mgr_cat


def test_catalog_editing(client, manager_h, paper):
    hq = SITE["hq"]
    r = client.post(f"{P}/items", json={"site_id": hq, "name": "LEMONS"}, headers=manager_h)
    assert r.status_code == 409 and code(r) == "duplicate_name"  # one name per site, case ignored
    r = client.post(f"{P}/items", json={"site_id": hq, "name": "Beer", "mark_kind": "variant"}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "variants_required"
    r = client.post(f"{P}/items", json={"site_id": hq, "name": "Beer", "variants": ["A"]}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "variants_not_allowed"
    r = client.post(f"{P}/items", json={"site_id": hq, "name": "Beer", "mark_kind": "variant", "variants": ["C", "c"]}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "bad_variant"
    r = client.post(f"{P}/items", json={"site_id": hq, "name": " Beer ", "mark_kind": "variant", "variants": ["Cass", "Terra"]}, headers=manager_h)
    assert r.status_code == 201 and r.json()["name"] == "Beer" and r.json()["site_id"] == hq
    beer = r.json()["id"]
    names = lambda: [i["name"] for i in client.get(f"{P}/catalog", params=at(), headers=manager_h).json()]  # noqa: E731
    assert names()[-2:] == ["Buns", "Beer"]  # added at the end of the list
    # a kind without variants drops them
    r = client.patch(f"{P}/items/{beer}", json={"mark_kind": "check"}, headers=manager_h)
    assert r.status_code == 200 and r.json()["variants"] == []
    r = client.patch(f"{P}/items/{beer}", json={"name": "lemons"}, headers=manager_h)
    assert r.status_code == 409 and code(r) == "duplicate_name"

    assert client.post(f"{P}/items/{beer}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert names()[-2:] == ["Beer", "Buns"]
    assert client.post(f"{P}/items/{paper['White Cheese']}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert names()[0] == "White Cheese"  # already first
    # an item moves across what were the paper's stores: it is one list now
    assert client.post(f"{P}/items/{paper['Orange Juice']}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert names()[15:19] == ["Rubber cooking gloves", "Fish", "Orange Juice", "Red plastic cups"]
    # the old store routes are gone
    assert client.post(f"{P}/stores", json={"name": "Emart", "site_id": hq}, headers=manager_h).status_code in (404, 405)


def test_each_site_has_its_own_list(client, db, staff_h, manager_h, admin_h, paper):
    """Reply 358, variant (b): items, marks and the lists are per site."""
    day = today(client, staff_h)
    assert client.get(f"{P}/catalog", params=at("c2"), headers=staff_h).json() == []  # C2: nothing until filled in
    assert client.get(f"{P}/catalog", params={"site_id": 999}, headers=staff_h).status_code == 404
    r = client.post(f"{P}/items", json={"site_id": SITE["c2"], "name": "Lemons"}, headers=manager_h)
    assert r.status_code == 201  # the same name in another site
    c2_lemons = r.json()["id"]
    assert client.post(f"{P}/items", json={"site_id": 999, "name": "Limes"}, headers=manager_h).status_code == 404

    assert mark(client, staff_h, day, paper["Lemons"]).status_code == 200  # HQ
    assert mark(client, staff_h, day, c2_lemons, "skip").status_code == 200  # C2
    hq_day = client.get(f"{P}/days/{day}", params=at(), headers=staff_h).json()
    c2_day = client.get(f"{P}/days/{day}", params=at("c2"), headers=staff_h).json()
    assert len(hq_day["rows"]) == 70
    assert [(r["item"]["name"], r["mark"]["status"]) for r in c2_day["rows"]] == [("Lemons", "skip")]
    assert shopping_list(client, staff_h)[0] == [("Lemons", day.isoformat())]
    c2_list = client.get(f"{P}/list", params=at("c2"), headers=staff_h).json()
    assert c2_list["rows"] == [] and c2_list["earlier"] == []
    week = client.get(f"{P}/week", params=at("c2", start=day.isoformat()), headers=staff_h).json()
    assert [r["item"]["name"] for r in week["rows"]] == ["Lemons"]
    # moving an item reorders it within its own site only
    assert client.post(f"{P}/items/{c2_lemons}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert [i["name"] for i in client.get(f"{P}/catalog", params=at(), headers=staff_h).json()][0] == "White Cheese"

    # a site with shopping marks keeps its history; one with only a list (no marks) is deleted with it
    db.execute(text("UPDATE sites SET is_active = false WHERE id = :s"), {"s": SITE["c2"]})
    db.commit()
    r = mark(client, staff_h, day, c2_lemons)
    assert r.status_code == 200  # an archived site's existing cell can still be corrected
    assert client.delete(f"{P}/days/{day}/items/{c2_lemons}", headers=staff_h).status_code == 204
    r = mark(client, staff_h, day, c2_lemons)
    assert r.status_code == 409 and code(r) == "hidden_item"  # but nothing new is marked there
    r = client.post(f"{P}/items", json={"site_id": SITE["c2"], "name": "Limes"}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "inactive_site"  # reply 360, M1
    db.execute(text("UPDATE sites SET is_active = true WHERE id = :s"), {"s": SITE["c2"]})
    db.commit()
    r = client.delete(f"/api/v1/sites/{SITE['hq']}", headers=admin_h)
    assert r.status_code == 409 and "shopping list" in r.json()["detail"]["message"]
    assert client.delete(f"/api/v1/sites/{SITE['c2']}", headers=admin_h).status_code == 204
    assert db.scalar(text("SELECT count(*) FROM shop_items WHERE site_id = :s"), {"s": SITE["c2"]}) == 0


def test_migration_0026_fills_no_site_and_goes_down(engine, db):
    """Reply 358: "do not fill" - 0026 creates the tables empty, with sites there; its downgrade drops them."""
    cfg = _alembic()
    db.execute(text("INSERT INTO sites (name) VALUES ('HQ'), ('C2')"))
    db.commit()
    db.close()
    command.downgrade(cfg, "0025")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('shop_marks')")) is None
        assert conn.scalar(text("SELECT count(*) FROM pg_type WHERE typname IN ('shop_mark_kind', 'shop_mark_status')")) == 0
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('shop_stores')")) is None
        assert conn.scalar(text("SELECT count(*) FROM shop_items")) == 0


def _alembic() -> Config:
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    return cfg


LONG = "L" * 100


def test_migration_0027_takes_the_stores_away_and_keeps_everything_else(engine, db, admin):
    """Reply 380-382: the items of a site in the old order (stores one after another), a hidden store's items hidden,
    a repeated name made unique within varchar(100) (U1), the marks and their names kept; down to 0026 and up again."""
    cfg = _alembic()
    uid = admin.id
    db.close()
    command.downgrade(cfg, "0026")
    with engine.begin() as conn:
        x = lambda sql, **kw: conn.scalar(text(sql), kw)  # noqa: E731
        s1 = x("INSERT INTO sites (name) VALUES ('S1') RETURNING id")
        s2 = x("INSERT INTO sites (name) VALUES ('S2') RETURNING id")
        store = lambda site, name, order, active=True: x(  # noqa: E731
            "INSERT INTO shop_stores (site_id, name, sort_order, is_active) VALUES (:s, :n, :o, :a) RETURNING id",
            s=site, n=name, o=order, a=active)
        b, a, h, t = store(s1, "B", 1), store(s1, "A", 2), store(s1, "H", 3, False), store(s2, "T", 1)
        ids = {}
        for st, names in [(a, ["Bread", "milk", "Cheese", LONG]), (b, ["Milk", "Eggs", "Cheese", "Cheese (A)"]),
                          (h, [LONG, "Tea"]), (t, ["Milk"])]:
            for n, name in enumerate(names, 1):
                ids[(st, name)] = x("INSERT INTO shop_items (store_id, name, sort_order) VALUES (:s, :n, :o) RETURNING id",
                                    s=st, n=name, o=n)
        variant = x("INSERT INTO shop_items (store_id, name, sort_order, mark_kind, variants) "
                    "VALUES (:s, 'Cola', 9, 'variant', ARRAY['C','Z']::varchar[]) RETURNING id", s=t)
        for item, name, st in [(ids[(b, "Eggs")], "Eggs", "B"), (ids[(a, "milk")], "Milk old", "A")]:
            conn.execute(text("INSERT INTO shop_marks (business_date, item_id, status, item_name, store_name, marked_by) "
                              "VALUES ('2026-12-01', :i, 'buy', :n, :st, :u)"), {"i": item, "n": name, "st": st, "u": uid})

    command.upgrade(cfg, "0027")
    with engine.connect() as conn:
        rows = lambda site: conn.execute(text(  # noqa: E731
            "SELECT name, is_active, sort_order FROM shop_items WHERE site_id = :s ORDER BY sort_order"), {"s": site}).all()
        long_h = LONG[: 100 - len(" (H)")] + " (H)"
        assert [r[0] for r in rows(s1)] == ["Milk", "Eggs", "Cheese", "Cheese (A)",  # store B (sort 1)
                                          "Bread", "milk (A)", "Cheese (A 2)", LONG,  # store A (sort 2)
                                          long_h, "Tea"]  # hidden store H; its LONG is cut to fit " (H)"
        assert [r[2] for r in rows(s1)] == list(range(1, 11))
        assert all(len(r[0]) <= 100 for r in rows(s1))
        assert [r[1] for r in rows(s1)] == [True] * 8 + [False, False]  # the hidden store's items are hidden
        assert [r[0] for r in rows(s2)] == ["Milk", "Cola"]  # the same name in another site is left alone
        assert conn.execute(text("SELECT mark_kind::text, variants FROM shop_items WHERE id = :i"), {"i": variant}).one() == ("variant", ["C", "Z"])
        marks = conn.execute(text("SELECT item_id, item_name FROM shop_marks ORDER BY item_id")).all()
        assert sorted(marks) == sorted([(ids[(b, "Eggs")], "Eggs"), (ids[(a, "milk")], "Milk old")])  # history kept
        assert conn.scalar(text("SELECT to_regclass('shop_stores')")) is None
        cols = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name IN ('shop_items', 'shop_marks')"))}
        assert "store_id" not in cols and "store_name" not in cols and "site_id" in cols

    command.downgrade(cfg, "0026")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT site_id, name FROM shop_stores ORDER BY site_id")).all() == [(s1, "Items"), (s2, "Items")]
        assert conn.scalar(text("SELECT count(*) FROM shop_items")) == 12
        assert {r[0] for r in conn.execute(text("SELECT store_name FROM shop_marks"))} == {"Items"}
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM shop_items WHERE site_id = :s"), {"s": s1}) == 10
        assert conn.scalar(text("SELECT count(*) FROM shop_marks")) == 2
