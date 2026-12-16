"""Daily shopping checklist and shopping list (owner, agent-room replies 355-357; rules P1-P5 of reply 357)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.services import posting, shopping_seed
from tests.test_concurrency import _parallel

P = "/api/v1/shopping"


@pytest.fixture
def paper(engine) -> dict[str, int]:
    """The seeded stores and items of the paper; item ids by name."""
    with engine.begin() as conn:
        shopping_seed.seed(conn)
        return {name: i for i, name in conn.execute(text("SELECT id, name FROM shop_items"))}


def today(client, h) -> date:
    r = client.get(f"{P}/today", headers=h)
    assert r.status_code == 200, r.text
    return date.fromisoformat(r.json()["business_date"])


def mark(client, h, day, item, status="buy", **kw):
    return client.put(f"{P}/days/{day.isoformat()}/items/{item}", json={"status": status, **kw}, headers=h)


def bought(client, h, day, item, value=True):
    return client.put(f"{P}/days/{day.isoformat()}/items/{item}/bought", json={"bought": value}, headers=h)


def shopping_list(client, h, day=None):
    r = client.get(f"{P}/list", params={"day": day.isoformat()} if day else {}, headers=h)
    assert r.status_code == 200, r.text
    j = r.json()
    names = lambda blocks: [(row["item"]["name"], row["mark"]["business_date"]) for b in blocks for row in b["rows"]]  # noqa: E731
    return names(j["stores"]), names(j["earlier"])


def code(r) -> str:
    return r.json()["detail"]["code"]


def test_seed_is_the_paper_in_its_order(client, staff_h, paper, engine):
    cat = client.get(f"{P}/catalog", headers=staff_h).json()
    assert [s["name"] for s in cat] == ["Costco", "Internet", "Homeplus", "Cheong-Poong", "Daiso", "Other"]
    assert [len(s["items"]) for s in cat] == [18, 17, 7, 12, 8, 8]
    assert cat[0]["items"][0]["name"] == "White Cheese" and cat[0]["note"].startswith("Sam/Cole")
    assert "No Sunday" in cat[3]["note"]
    items = {i["name"]: i for s in cat for i in s["items"]}
    assert (items["Trevi/Coke Zero"]["mark_kind"], items["Trevi/Coke Zero"]["variants"]) == ("variant", ["T", "CZ"])
    assert items["Coke/Sprite/Ginger Ale/Tonic Water"]["variants"] == ["C", "S", "GA", "T"]
    assert items["Chicken snacks"]["mark_kind"] == "count" and items["Chicken snacks"]["variants"] == []
    assert items["Heineken 0%"]["mark_kind"] == "check"
    assert [i["name"] for i in cat[5]["items"]][-4:] == ["Tomato", "Lettuce", "Pickle", "Buns"]
    with engine.begin() as conn:  # idempotent, and the owner's edits survive a second run
        conn.execute(text("UPDATE shop_stores SET note = 'mine' WHERE name = 'Daiso'"))
        shopping_seed.seed(conn)
        assert conn.scalar(text("SELECT count(*) FROM shop_items")) == 70
        assert conn.scalar(text("SELECT note FROM shop_stores WHERE name = 'Daiso'")) == "mine"


def test_roles(client, staff_h, manager_h, admin_h, paper):
    me = lambda h: set(client.get("/api/v1/auth/me", headers=h).json()["permissions"])  # noqa: E731
    assert "shopping_fill" in me(staff_h) and "manage_shopping" not in me(staff_h)
    assert {"shopping_fill", "manage_shopping"} <= me(manager_h) and {"shopping_fill", "manage_shopping"} <= me(admin_h)
    day = today(client, staff_h)
    assert mark(client, staff_h, day, paper["Onions"]).status_code == 200  # staff fill it in
    assert bought(client, staff_h, day, paper["Onions"]).status_code == 200
    assert client.post(f"{P}/stores", json={"name": "Emart"}, headers=staff_h).status_code == 403
    assert client.patch(f"{P}/items/{paper['Onions']}", json={"name": "Red onions"}, headers=staff_h).status_code == 403
    assert client.post(f"{P}/stores", json={"name": "Emart"}, headers=manager_h).status_code == 201
    assert client.patch(f"{P}/items/{paper['Onions']}", json={"name": "Red onions"}, headers=manager_h).status_code == 200


def test_p1_the_business_day_of_the_settings(client, db, staff_h, paper, monkeypatch):
    db.execute(text("UPDATE settings SET timezone = 'Asia/Seoul', business_day_starts_at = '06:00'"))
    db.commit()
    night = datetime(2026, 12, 16, 2, 0, tzinfo=ZoneInfo("Asia/Seoul"))  # 02:00 KST: still the business day of the 15th
    monkeypatch.setattr(posting, "db_now", lambda _db: night)
    assert today(client, staff_h) == date(2026, 12, 15)
    r = mark(client, staff_h, date(2026, 12, 16), paper["Onions"])
    assert r.status_code == 422 and code(r) == "future_day"
    assert client.get(f"{P}/days/2026-12-16", headers=staff_h).status_code == 422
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
    rows = {row["item"]["name"]: row["mark"] for b in client.get(f"{P}/days/{day}", headers=staff_h).json()["stores"] for row in b["rows"]}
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
    rows = client.get(f"{P}/list", headers=staff_h).json()["earlier"]
    water = next(r for b in rows for r in b["rows"] if r["item"]["name"] == "Water")
    assert water["mark"]["bought_by"] == "staff" and water["mark"]["business_date"] == tue.isoformat()


def test_week_history_and_name_snapshot(client, staff_h, manager_h, paper):
    t = today(client, staff_h)
    monday = t - timedelta(days=t.weekday())
    assert mark(client, staff_h, monday, paper["Fish"]).status_code == 200
    assert client.patch(f"{P}/items/{paper['Fish']}", json={"name": "Salmon"}, headers=manager_h).status_code == 200
    w = client.get(f"{P}/week", params={"start": monday.isoformat()}, headers=staff_h).json()
    assert w["days"][0] == monday.isoformat() and len(w["days"]) == 7
    row = next(r for b in w["stores"] for r in b["rows"] if r["item"]["id"] == paper["Fish"])
    assert row["item"]["name"] == "Salmon" and row["marks"][0]["item_name"] == "Fish"  # history keeps the old name
    assert row["marks"][0]["status"] == "buy" and row["marks"][1:] == [None] * 6


def test_hidden_items_and_stores(client, staff_h, manager_h, paper):
    day = today(client, staff_h)
    onions, water = paper["Onions"], paper["Water"]
    assert mark(client, staff_h, day, onions).status_code == 200
    for item in (onions, water):
        assert client.patch(f"{P}/items/{item}", json={"is_active": False}, headers=manager_h).status_code == 200
    rows = {r["item"]["name"] for b in client.get(f"{P}/days/{day}", headers=staff_h).json()["stores"] for r in b["rows"]}
    assert "Onions" in rows and "Water" not in rows  # N2: a hidden item stays visible on a day it was marked
    assert mark(client, staff_h, day, onions, note="edit").status_code == 200  # and its mark can be edited
    r = mark(client, staff_h, day, water)
    assert r.status_code == 409 and code(r) == "hidden_item"
    staff_cat = {i["name"] for s in client.get(f"{P}/catalog", headers=staff_h).json() for i in s["items"]}
    mgr_cat = {i["name"] for s in client.get(f"{P}/catalog", headers=manager_h).json() for i in s["items"]}
    assert "Water" not in staff_cat and "Water" in mgr_cat

    daiso = next(s for s in client.get(f"{P}/catalog", headers=manager_h).json() if s["name"] == "Daiso")
    assert client.patch(f"{P}/stores/{daiso['id']}", json={"is_active": False}, headers=manager_h).status_code == 200
    r = mark(client, staff_h, day, paper["Rags"])
    assert r.status_code == 409 and code(r) == "hidden_item"
    assert "Daiso" not in [s["name"] for s in client.get(f"{P}/catalog", headers=staff_h).json()]


def test_catalog_editing(client, manager_h, paper):
    cat = client.get(f"{P}/catalog", headers=manager_h).json()
    costco = cat[0]["id"]
    r = client.post(f"{P}/stores", json={"name": " costco "}, headers=manager_h)
    assert r.status_code == 409 and code(r) == "duplicate_name"
    r = client.post(f"{P}/items", json={"store_id": costco, "name": "LEMONS"}, headers=manager_h)
    assert r.status_code == 409 and code(r) == "duplicate_name"  # N1: one name per store, case ignored
    assert client.post(f"{P}/items", json={"store_id": cat[1]["id"], "name": "Lemons"}, headers=manager_h).status_code == 201

    r = client.post(f"{P}/items", json={"store_id": costco, "name": "Beer", "mark_kind": "variant"}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "variants_required"
    r = client.post(f"{P}/items", json={"store_id": costco, "name": "Beer", "variants": ["A"]}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "variants_not_allowed"
    r = client.post(f"{P}/items", json={"store_id": costco, "name": "Beer", "mark_kind": "variant", "variants": ["C", "c"]}, headers=manager_h)
    assert r.status_code == 422 and code(r) == "bad_variant"
    r = client.post(f"{P}/items", json={"store_id": costco, "name": " Beer ", "mark_kind": "variant", "variants": ["Cass", "Terra"]}, headers=manager_h)
    assert r.status_code == 201 and r.json()["name"] == "Beer"
    beer = r.json()["id"]
    names = lambda: [i["name"] for i in client.get(f"{P}/catalog", headers=manager_h).json()[0]["items"]]  # noqa: E731
    assert names()[-2:] == ["Red plastic cups", "Beer"]  # added at the end
    # a kind without variants drops them
    r = client.patch(f"{P}/items/{beer}", json={"mark_kind": "check"}, headers=manager_h)
    assert r.status_code == 200 and r.json()["variants"] == []

    assert client.post(f"{P}/items/{beer}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert names()[-2:] == ["Beer", "Red plastic cups"]
    first = cat[0]["items"][0]["id"]
    assert client.post(f"{P}/items/{first}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert names()[0] == "White Cheese"  # already first
    assert client.post(f"{P}/stores/{cat[5]['id']}/move", json={"direction": "up"}, headers=manager_h).status_code == 204
    assert [s["name"] for s in client.get(f"{P}/catalog", headers=manager_h).json()][-2:] == ["Other", "Daiso"]

    # moved to another store: to its end
    r = client.patch(f"{P}/items/{beer}", json={"store_id": cat[1]["id"]}, headers=manager_h)
    assert r.status_code == 200
    internet = next(s for s in client.get(f"{P}/catalog", headers=manager_h).json() if s["name"] == "Internet")
    assert internet["items"][-1]["name"] == "Beer"
