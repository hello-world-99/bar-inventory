"""Count reports (owner, agent-room replies 221/231; reviewer, 222): expected vs counted per completed count, the
difference and a reason written by an admin or a manager."""

import uuid
from decimal import Decimal

from tests.test_daily import today
from tests.test_posting import balance
from tests.test_sales import FULL_STOCK, P, kitchen, stock_up, upload  # noqa: F401  (fixture)


def _count(client, h, loc, qty_by_pid):
    inv = client.post(f"{P}/inventories", json={"location_id": loc}, headers=h).json()
    for pid, q in qty_by_pid.items():
        r = client.put(f"{P}/inventories/{inv['id']}/lines/{pid}", json={"parts": [{"qty": str(q), "qty_unit": "pcs"}]}, headers=h)
        assert r.status_code == 200, r.text
    r = client.post(f"{P}/inventories/{inv['id']}/complete", json={}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_count_reports_compare_and_take_reasons(client, db, admin_h, manager_h, staff_h, kitchen):
    fish, loc, bar = kitchen["KIT-FISH"], kitchen["loc"], kitchen["bar"]
    stock_up(client, admin_h, kitchen, FULL_STOCK)  # fish 20 at the kitchen
    r = client.post(f"{P}/receipts", json={"id": str(uuid.uuid4()), "lines": [{"product_id": fish, "location_id": bar, "qty": "5"}]}, headers=admin_h)
    assert r.status_code == 201, r.text

    k = _count(client, admin_h, loc, {fish: 15})
    b = _count(client, admin_h, bar, {fish: 3})
    assert client.get(f"{P}/inventories/reports", headers=staff_h).status_code == 403  # as Write-offs: admin, manager
    reps = {x["id"]: x for x in client.get(f"{P}/inventories/reports", headers=manager_h).json()}
    # the kitchen without today's POS file: no expected, no difference (replies 203/204); the bar: against the book
    assert (reps[k["id"]]["pos_status"], reps[k["id"]]["diff_count"]) == ("none", 0)
    assert (reps[b["id"]]["pos_status"], reps[b["id"]]["diff_count"], reps[b["id"]]["red_count"], reps[b["id"]]["missing_reason"]) == (None, 1, 1, 1)

    # with the file: expected fish = 20 - 4 = 16, counted 15 -> -1; 1 pcs is not more than 10 % of 16: not red
    upload(client, staff_h, day=today(client, staff_h))
    rep = next(x for x in client.get(f"{P}/inventories/reports", headers=admin_h).json() if x["id"] == k["id"])
    assert (rep["pos_status"], rep["diff_count"], rep["red_count"], rep["missing_reason"]) == ("draft", 1, 0, 1)

    # the reason: admin and manager, on a completed count, with the line version; the stock never moves
    line = next(x for x in client.get(f"{P}/inventories/{k['id']}", headers=admin_h).json()["lines"] if x["product_id"] == fish)
    url = f"{P}/inventories/{k['id']}/lines/{fish}/reason"
    assert client.put(url, json={"reason": "spoiled", "version": line["version"]}, headers=staff_h).status_code == 403
    r = client.put(url, json={"reason": "  one portion spoiled  ", "version": line["version"]}, headers=manager_h)
    assert r.status_code == 200, r.text
    assert r.json()["diff_reason"] == "one portion spoiled" and r.json()["diff_reason_by_name"] and r.json()["diff_reason_at"]
    stale = client.put(url, json={"reason": "other", "version": line["version"]}, headers=admin_h)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict"
    assert balance(db, fish, loc) == 15
    rep = next(x for x in client.get(f"{P}/inventories/reports", headers=admin_h).json() if x["id"] == k["id"])
    assert rep["missing_reason"] == 0
    assert client.put(url, json={"reason": ""}, headers=admin_h).json()["diff_reason"] is None  # cleared

    running = client.post(f"{P}/inventories", json={"location_id": bar}, headers=admin_h).json()
    r = client.put(f"{P}/inventories/{running['id']}/lines/{fish}/reason", json={"reason": "x"}, headers=admin_h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_completed"
    assert Decimal(next(x for x in client.get(f"{P}/inventories/{b['id']}", headers=admin_h).json()["lines"] if x["product_id"] == fish)["diff_base"]) == -2
