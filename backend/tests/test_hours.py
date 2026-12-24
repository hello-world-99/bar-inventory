"""Work hours (owner, agent-room replies 501, 507; plan 504 with the reviewer's corrections 505)."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.permissions import ROLE_PERMISSIONS, Perm
from app.models import Role
from app.services import hours, posting
from tests.conftest import auth_headers, make_user

P = "/api/v1/hours"
SEOUL = ZoneInfo("Asia/Seoul")
DAY = date(2026, 12, 24)  # a Thursday; its hours day runs 24th 12:00 - 25th 12:00 Seoul time (owner, reply 511)
SITE: dict[str, int] = {}


@pytest.fixture(autouse=True)
def bar(db, monkeypatch):
    db.execute(text("UPDATE settings SET timezone = 'Asia/Seoul', business_day_starts_at = '06:00'"))
    SITE["hq"] = db.scalar(text("INSERT INTO sites (name) VALUES ('HQ') RETURNING id"))
    SITE["c2"] = db.scalar(text("INSERT INTO sites (name) VALUES ('C2') RETURNING id"))
    db.commit()
    clock(monkeypatch, datetime(2026, 12, 25, 3, 0, tzinfo=SEOUL))  # 3 at night: still the 24th's hours day


def clock(monkeypatch, moment: datetime) -> None:
    monkeypatch.setattr(posting, "db_now", lambda _db: moment)


def shift(client, h, start="18:00", end="02:30", day=DAY, site="hq", **kw):
    return client.post(f"{P}/shifts", json={"site_id": SITE[site], "business_date": day.isoformat(), "start": start,
                                             "end": end, **kw}, headers=h)


def code(r) -> str:
    return r.json()["detail"]["code"]


def ok(r) -> dict:
    assert r.status_code in (200, 201), r.text
    return r.json()


# ----------------------------------------------------------------- times
def test_hhmm_is_read_inside_the_hours_day_window():
    """Reviewer, 505, correction 1, with the hours day of reply 511 (12:00): a start before 12:00 is the next calendar
    date; an end not after the start, the day after the start."""
    six = hours.DAY_START
    assert six == time(12, 0)
    s, e = hours.resolve(SEOUL, six, DAY, time(18, 0), time(2, 30))
    assert (s, e) == (datetime(2026, 12, 24, 18, 0, tzinfo=SEOUL), datetime(2026, 12, 25, 2, 30, tzinfo=SEOUL))
    assert (e - s).total_seconds() / 60 == 510  # 8:30, no breaks (owner, 507)
    s, e = hours.resolve(SEOUL, six, DAY, time(2, 0), time(5, 0))
    assert (s, e) == (datetime(2026, 12, 25, 2, 0, tzinfo=SEOUL), datetime(2026, 12, 25, 5, 0, tzinfo=SEOUL))
    s, e = hours.resolve(SEOUL, six, DAY, time(22, 0), time(6, 30))  # ends in the morning: the 24th's shift
    assert (s, e) == (datetime(2026, 12, 24, 22, 0, tzinfo=SEOUL), datetime(2026, 12, 25, 6, 30, tzinfo=SEOUL))
    s, e = hours.resolve(SEOUL, six, DAY, time(11, 0), time(13, 0))  # across 12:00: still the 24th's shift
    assert (s, e) == (datetime(2026, 12, 25, 11, 0, tzinfo=SEOUL), datetime(2026, 12, 25, 13, 0, tzinfo=SEOUL))
    s, e = hours.resolve(SEOUL, six, DAY, time(12, 0), time(17, 0))
    assert (s, e) == (datetime(2026, 12, 24, 12, 0, tzinfo=SEOUL), datetime(2026, 12, 24, 17, 0, tzinfo=SEOUL))


def test_staff_closes_tonights_shift_before_six(client, staff_h, staff):
    """Owner, 507 (via the manager): a night shift begun this hours day is still "today" in the night."""
    j = ok(shift(client, staff_h))
    assert (j["business_date"], j["start"], j["end"], j["minutes"]) == ("2026-12-24", "18:00", "02:30", 510)
    assert j["user_id"] == staff.id and j["can_edit"] and not j["by_other"]
    mine = ok(client.get(f"{P}/me", headers=staff_h))
    assert mine["today"] == "2026-12-24" and mine["week"] == "2026-12-21" and len(mine["days"]) == 7
    assert mine["day_starts_at"] == "12:00"
    assert [s["minutes"] for s in mine["shifts"]] == [510] and mine["last_site_id"] == SITE["hq"]


def test_a_night_shift_ending_in_the_morning_is_entered_by_staff(client, db, staff_h, monkeypatch):
    """Owner, reply 511 (reviewer, 508): 22:00-06:30 entered at 06:35 is today's, as the hours day runs to 12:00; the
    app's own business day (06:00) is not moved (reviewer, 510)."""
    clock(monkeypatch, datetime(2026, 12, 25, 6, 35, tzinfo=SEOUL))
    j = ok(shift(client, staff_h, "22:00", "06:30"))
    assert (j["business_date"], j["minutes"], j["can_edit"]) == ("2026-12-24", 510, True)
    assert db.scalar(text("SELECT business_day_starts_at::text FROM settings")) == "06:00:00"
    clock(monkeypatch, datetime(2026, 12, 25, 12, 5, tzinfo=SEOUL))
    r = client.put(f"{P}/shifts/{j['id']}", json={"site_id": SITE["hq"], "business_date": "2026-12-24",
                                                    "start": "22:00", "end": "06:00"}, headers=staff_h)
    assert r.status_code == 403 and code(r) == "only_today" and "manager" in r.json()["detail"]["message"]
    assert ok(client.get(f"{P}/me", headers=staff_h))["today"] == "2026-12-25"


def test_a_shift_is_not_entered_ahead(client, staff_h, manager_h, monkeypatch):
    assert code(shift(client, staff_h, "04:00", "05:00")) == "future_start"  # 25th 04:00 is after "now" (03:00)
    assert code(shift(client, staff_h, "18:00", "04:00")) == "future_end"
    assert shift(client, staff_h, "18:00", "03:10").status_code == 201  # 10 minutes ahead is fine
    assert code(shift(client, manager_h, "10:00", "12:00", day=date(2026, 12, 25))) == "future_day"
    assert code(shift(client, manager_h, "10:00", "03:00", day=date(2026, 12, 23))) == "too_long"  # 17 hours


# ----------------------------------------------------------------- rights
def test_permissions_by_role():
    assert {Perm.hours_own, Perm.hours_team} <= ROLE_PERMISSIONS[Role.manager]
    assert Perm.hours_own in ROLE_PERMISSIONS[Role.staff] and Perm.hours_team not in ROLE_PERMISSIONS[Role.staff]
    assert Perm.hours_team in ROLE_PERMISSIONS[Role.admin] and Perm.hours_own not in ROLE_PERMISSIONS[Role.admin]


def test_staff_changes_only_todays_own_shifts(client, db, staff_h, staff, manager_h, monkeypatch):
    """Owner, 507: "только сегодня". The shift as it is and as it would become are both checked (505, correction 3)."""
    yday = date(2026, 12, 23)
    assert code(shift(client, staff_h, "18:00", "23:00", day=yday)) == "only_today"
    old = ok(shift(client, manager_h, "18:00", "23:00", day=yday, user_id=staff.id))
    assert old["by_other"] and old["created_by"] == "manager"
    body = {"site_id": SITE["hq"], "business_date": yday.isoformat(), "start": "18:00", "end": "22:00"}
    assert code(client.put(f"{P}/shifts/{old['id']}", json=body, headers=staff_h)) == "only_today"
    assert code(client.delete(f"{P}/shifts/{old['id']}", headers=staff_h)) == "only_today"
    mine = ok(shift(client, staff_h, "18:00", "23:00"))
    moved = {**body, "start": "12:00", "end": "13:00"}  # today's shift moved into yesterday
    assert code(client.put(f"{P}/shifts/{mine['id']}", json=moved, headers=staff_h)) == "only_today"
    j = ok(client.put(f"{P}/shifts/{mine['id']}", json={**body, "business_date": DAY.isoformat()}, headers=staff_h))
    assert (j["start"], j["end"], j["minutes"], j["by_other"]) == ("18:00", "22:00", 240, False)
    assert client.delete(f"{P}/shifts/{mine['id']}", headers=staff_h).status_code == 204
    # the next hours day (after 12:00) the shift of the 24th is "yesterday"
    clock(monkeypatch, datetime(2026, 12, 25, 12, 5, tzinfo=SEOUL))
    late = ok(shift(client, manager_h, "18:00", "23:00", user_id=staff.id))
    assert code(client.delete(f"{P}/shifts/{late['id']}", headers=staff_h)) == "only_today"
    assert not ok(client.get(f"{P}/me", params={"week": "2026-12-24"}, headers=staff_h))["shifts"][0]["can_edit"]


def test_staff_cannot_enter_or_take_anyone_elses(client, db, staff_h, staff, manager_h):
    other = make_user(db, "bartender2", Role.staff)
    assert code(shift(client, staff_h, user_id=other.id)) == "not_yours"
    theirs = ok(shift(client, manager_h, "19:00", "23:00", user_id=other.id))
    body = {"site_id": SITE["hq"], "business_date": DAY.isoformat(), "start": "19:00", "end": "22:00"}
    assert code(client.put(f"{P}/shifts/{theirs['id']}", json=body, headers=staff_h)) == "not_yours"
    assert code(client.delete(f"{P}/shifts/{theirs['id']}", headers=staff_h)) == "not_yours"
    mine = ok(shift(client, staff_h, "12:00", "14:00"))
    give = {**body, "start": "12:00", "end": "14:00", "user_id": other.id}
    assert code(client.put(f"{P}/shifts/{mine['id']}", json=give, headers=staff_h)) == "not_yours"
    assert client.get(f"{P}/team", headers=staff_h).status_code == 403


def test_manager_corrects_a_past_shift_with_a_mark(client, staff_h, staff, manager_h):
    """Owner, 507: managers and admins change anyone's shifts, the change is marked (no log of earlier times)."""
    s = ok(shift(client, staff_h, "18:00", "02:00"))
    body = {"site_id": SITE["c2"], "business_date": DAY.isoformat(), "start": "18:30", "end": "02:00"}
    j = ok(client.put(f"{P}/shifts/{s['id']}", json=body, headers=manager_h))
    assert (j["user_id"], j["site_id"], j["start"], j["minutes"]) == (staff.id, SITE["c2"], "18:30", 450)
    assert j["by_other"] and j["updated_by"] == "manager" and j["updated_at"] and j["created_by"] == "staff"
    seen = ok(client.get(f"{P}/me", headers=staff_h))["shifts"][0]
    assert seen["by_other"] and seen["updated_by"] == "manager"


def test_admin_keeps_no_hours_and_is_not_in_the_table(client, db, admin_h, admin, manager_h, manager, staff):
    """Owner, 507: "все кроме админа"."""
    assert client.get(f"{P}/me", headers=admin_h).status_code == 403
    assert code(shift(client, admin_h, user_id=admin.id)) == "admin_no_hours"
    assert code(shift(client, manager_h, user_id=admin.id)) == "admin_no_hours"
    ok(shift(client, admin_h, "20:00", "23:00", user_id=staff.id))  # the admin enters others' hours
    ok(shift(client, manager_h, "17:00", "01:00"))  # the manager keeps their own
    gone = make_user(db, "left_in_nov", Role.staff, active=False)
    quiet = make_user(db, "left_long_ago", Role.staff, active=False)
    ok(shift(client, manager_h, "12:00", "15:00", user_id=gone.id, day=date(2026, 12, 21)))
    t = ok(client.get(f"{P}/team", headers=admin_h))
    names = [p["name"] for p in t["people"]]
    assert "admin" not in names and quiet.username not in names
    assert {"manager", "staff", gone.username} <= set(names)
    assert t["week"] == "2026-12-21" and t["days"][0] == "2026-12-21" and t["days"][-1] == "2026-12-27"
    per = {}
    for s in t["shifts"]:
        per[s["user_id"]] = per.get(s["user_id"], 0) + s["minutes"]
    assert per == {staff.id: 180, manager.id: 480, gone.id: 180}


def test_team_filter_by_site_keeps_everyone(client, staff_h, staff, manager_h, manager):
    ok(shift(client, staff_h, "18:00", "23:00", site="hq"))
    ok(shift(client, manager_h, "18:00", "23:00", site="c2"))
    t = ok(client.get(f"{P}/team", params={"site_id": SITE["c2"]}, headers=manager_h))
    assert [s["user_id"] for s in t["shifts"]] == [manager.id]
    assert {p["id"] for p in t["people"]} >= {staff.id, manager.id}
    other_week = ok(client.get(f"{P}/team", params={"week": "2026-12-14"}, headers=manager_h))
    assert other_week["shifts"] == [] and other_week["week"] == "2026-12-14"


def test_site_is_required_and_active(client, db, staff_h):
    db.execute(text("UPDATE sites SET is_active = false WHERE id = :i"), {"i": SITE["c2"]})
    db.commit()
    assert code(shift(client, staff_h, site="c2")) == "site_inactive"
    r = client.post(f"{P}/shifts", json={"business_date": DAY.isoformat(), "start": "18:00", "end": "23:00"},
                    headers=staff_h)
    assert r.status_code == 422


# ---------------------------------------------------------------- overlaps
def test_overlapping_shifts_are_refused(client, staff_h, staff, manager_h):
    """Reviewer, 505, correction 2: by the database, so two saves at once cannot both pass."""
    first = ok(shift(client, staff_h, "18:00", "23:00"))
    assert code(shift(client, staff_h, "22:00", "02:00")) == "overlap"
    assert code(shift(client, manager_h, "20:00", "21:00", user_id=staff.id)) == "overlap"
    ok(shift(client, staff_h, "23:00", "02:00"))  # end to start is not an overlap
    ok(shift(client, manager_h, "20:00", "21:00"))  # another person's shift at the same time
    assert client.delete(f"{P}/shifts/{first['id']}", headers=staff_h).status_code == 204
    ok(shift(client, staff_h, "19:00", "22:00"))  # a deleted shift is no obstacle, and counts for nothing
    mine = ok(client.get(f"{P}/me", headers=staff_h))
    assert sum(s["minutes"] for s in mine["shifts"]) == 180 + 180


def test_overlap_constraint_in_the_database(db, staff):
    ins = ("INSERT INTO work_shifts (user_id, site_id, business_date, started_at, ended_at, created_by, deleted_at,"
           " deleted_by) VALUES (:u, :s, '2026-12-24', :a, :b, :u, :d, :db)")
    row = {"u": staff.id, "s": SITE["hq"], "d": None, "db": None}
    db.execute(text(ins), {**row, "a": "2026-12-24 18:00+09", "b": "2026-12-24 23:00+09"})
    db.commit()
    with pytest.raises(IntegrityError, match=hours.OVERLAP):
        db.execute(text(ins), {**row, "a": "2026-12-24 22:00+09", "b": "2026-12-25 01:00+09"})
    db.rollback()
    db.execute(text(ins), {**row, "a": "2026-12-24 22:00+09", "b": "2026-12-25 01:00+09", "d": "2026-12-24 23:30+09",
                           "db": staff.id})  # deleted: allowed
    with pytest.raises(IntegrityError, match="ck_work_shifts_max_length"):
        db.execute(text(ins), {**row, "a": "2026-12-26 00:00+09", "b": "2026-12-26 17:00+09"})
    db.rollback()


def test_two_saves_at_once_cannot_both_pass(client, staff, staff_h):
    from tests.test_concurrency import _parallel

    times = [("18:00", "23:00"), ("19:00", "22:00")]
    rs = _parallel(2, lambda c, i: shift(c, staff_h, *times[i]))
    assert sorted(r.status_code for r in rs) == [201, 409]


def test_a_new_user_sees_an_empty_week(client, db):
    make_user(db, "newbie", Role.staff)
    h = auth_headers(client, "newbie")
    j = ok(client.get(f"{P}/me", params={"week": "2026-12-27"}, headers=h))
    assert j["week"] == "2026-12-21" and j["shifts"] == [] and j["last_site_id"] is None
