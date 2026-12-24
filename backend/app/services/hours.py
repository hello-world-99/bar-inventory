"""Work hours (owner, agent-room replies 501, 507; plan 504, reviewer's corrections 505).

- Hours have a business day of their own, from 12:00 to 12:00 (owner, reply 511: "сделай отдельно для рабочих
  часов"), so a night shift that ends in the morning, 22:00-06:30, is still "today" when it is entered. The rest of the
  app keeps settings.business_day_starts_at (06:00): POS days, counts and shopping do not move (reviewer, reply 510).
- Times come as "HH:MM" of an hours day, read inside its window [D 12:00, D+1 12:00) in the settings' time zone: a
  start before 12:00 is the next calendar date, and an end not after the start is the day after the start.
  18:00-02:30 is 8:30; on the 24th, 02:00-05:00 and 22:00-06:30 are both the 24th's shifts.
- Who may do what: with hours_team (admin, manager) any shift of anyone but an admin, on any day up to a year back.
  With hours_own only (staff) one's own shifts of the current business day: the shift as it is and as it would become
  are both checked, so a staff member can neither change yesterday nor move a shift into it (owner, 507: "только
  сегодня"). A night shift begun this hours day is still today until 12:00.
- A person's shifts never overlap: the database refuses it (ex_work_shifts_overlap), answered with 409.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import Perm, has_perm
from app.models import Role, Site, User, WorkShift
from app.services import posting, sales
from app.services.posting import error

MAX_LENGTH = timedelta(hours=16)
END_SLACK = timedelta(minutes=15)  # an end a little ahead of the clock is fine; a whole night ahead is not (505)
MAX_AGE_DAYS = 366
ONLY_TODAY = "You can enter and change only today's shifts (the day runs until 12:00); a manager enters earlier days"
OVERLAP = "ex_work_shifts_overlap"
DAY_START = time(12, 0)  # the hours day (owner, reply 511); a constant: no one asked to change it in Settings


@dataclass
class ShiftIn:
    user_id: int
    site_id: int
    business_date: date
    start: time
    end: time
    note: str


def _settings(db: Session) -> tuple[ZoneInfo, time]:
    """The settings' time zone and the start of the hours day (not the app's business day: reply 511)."""
    return sales._day_settings(db)[0], DAY_START


def hours_day_of(db: Session, moment: datetime) -> date:
    tz, start = _settings(db)
    local = moment.astimezone(tz)
    return local.date() - timedelta(days=1) if local.time() < start else local.date()


def resolve(tz: ZoneInfo, day_start: time, day: date, start: time, end: time) -> tuple[datetime, datetime]:
    """The moments of a shift written as HH:MM on business day `day` (reviewer, 505, correction 1)."""
    s_date = day + timedelta(days=1) if start < day_start else day
    s = datetime.combine(s_date, start, tz)
    e = datetime.combine(s_date, end, tz)
    if e <= s:
        e += timedelta(days=1)
    return s, e


def today(db: Session) -> date:
    """Today's hours day: until 12:00 it is still yesterday's date."""
    return hours_day_of(db, posting.db_now(db))


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def is_team(user: User) -> bool:
    return has_perm(user.role, Perm.hours_team)


def _check_target(db: Session, actor: User, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise error(404, "No such user", "no_user")
    if not is_team(actor) and target.id != actor.id:
        raise error(403, "You can enter only your own hours", "not_yours")
    if target.role == Role.admin:
        raise error(422, "The admin keeps no hours", "admin_no_hours")
    return target


def _check_day(actor: User, day: date, t: date) -> None:
    if day > t:
        raise error(422, "This business day has not started yet", "future_day", today=t.isoformat())
    if not is_team(actor) and day != t:
        raise error(403, ONLY_TODAY, "only_today", today=t.isoformat())
    if day < t - timedelta(days=MAX_AGE_DAYS):
        raise error(422, "This day is too long ago", "too_old")


def _check_times(db: Session, body: ShiftIn) -> tuple[datetime, datetime]:
    tz, day_start = _settings(db)
    s, e = resolve(tz, day_start, body.business_date, body.start, body.end)
    if hours_day_of(db, s) != body.business_date:  # cannot happen in a zone without clock changes
        raise error(422, "The start is outside this business day", "outside_day")
    if e - s > MAX_LENGTH:
        raise error(422, "A shift is at most 16 hours", "too_long")
    now = posting.db_now(db)
    if s > now:
        raise error(422, "The shift has not started yet", "future_start")
    if e > now + END_SLACK:
        raise error(422, "The shift has not ended yet: enter it when it ends", "future_end")
    return s, e


def _check_site(db: Session, site_id: int, current: int | None = None) -> None:
    site = db.get(Site, site_id)
    if site is None:
        raise error(404, "No such site", "no_site")
    if not site.is_active and site_id != current:
        raise error(422, "This site is not active", "site_inactive")


def _save(db: Session, shift: WorkShift) -> WorkShift:
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        if OVERLAP in str(e.orig):
            raise error(409, "This shift overlaps another shift of the same person", "overlap") from None
        raise
    db.commit()
    db.refresh(shift)
    return shift


def add(db: Session, actor: User, body: ShiftIn) -> WorkShift:
    t = today(db)
    _check_target(db, actor, body.user_id)
    _check_day(actor, body.business_date, t)
    _check_site(db, body.site_id)
    s, e = _check_times(db, body)
    shift = WorkShift(user_id=body.user_id, site_id=body.site_id, business_date=body.business_date, started_at=s,
                      ended_at=e, note=body.note.strip(), created_by=actor.id)
    db.add(shift)
    return _save(db, shift)


def get(db: Session, shift_id: int) -> WorkShift:
    shift = db.get(WorkShift, shift_id)
    if shift is None or shift.deleted_at is not None:
        raise error(404, "No such shift", "no_shift")
    return shift


def _check_existing(db: Session, actor: User, shift: WorkShift, t: date) -> None:
    """The shift as it is now: the actor may touch it (505, correction 3: the old version as well as the new)."""
    _check_target(db, actor, shift.user_id)
    if not is_team(actor) and shift.business_date != t:
        raise error(403, ONLY_TODAY, "only_today", today=t.isoformat())


def change(db: Session, actor: User, shift_id: int, body: ShiftIn) -> WorkShift:
    t = today(db)
    shift = get(db, shift_id)
    _check_existing(db, actor, shift, t)
    _check_target(db, actor, body.user_id)
    _check_day(actor, body.business_date, t)
    _check_site(db, body.site_id, current=shift.site_id)
    s, e = _check_times(db, body)
    shift.user_id, shift.site_id, shift.business_date = body.user_id, body.site_id, body.business_date
    shift.started_at, shift.ended_at, shift.note = s, e, body.note.strip()
    shift.updated_by, shift.updated_at = actor.id, posting.db_now(db)
    return _save(db, shift)


def delete(db: Session, actor: User, shift_id: int) -> None:
    t = today(db)
    shift = get(db, shift_id)
    _check_existing(db, actor, shift, t)
    shift.deleted_by, shift.deleted_at = actor.id, posting.db_now(db)
    db.commit()


def week_shifts(db: Session, start: date, user_id: int | None = None, site_id: int | None = None) -> list[WorkShift]:
    q = (select(WorkShift)
         .where(WorkShift.deleted_at.is_(None), WorkShift.business_date >= start,
                WorkShift.business_date < start + timedelta(days=7))
         .order_by(WorkShift.business_date, WorkShift.started_at))
    if user_id is not None:
        q = q.where(WorkShift.user_id == user_id)
    if site_id is not None:
        q = q.where(WorkShift.site_id == site_id)
    return list(db.scalars(q))


def team_users(db: Session, shifts: list[WorkShift]) -> list[User]:
    """Every active staff member and manager, and anyone else (not an admin) with hours this week (owner, 507)."""
    with_hours = {s.user_id for s in shifts}
    q = (select(User)
         .where(User.role != Role.admin, (User.is_active.is_(True)) | (User.id.in_(list(with_hours) or [-1])))
         .order_by(User.full_name, User.username))
    return list(db.scalars(q))


def last_site(db: Session, user_id: int) -> int | None:
    """The site of this person's latest shift: the default for the next one (owner, 507: a site is chosen per shift)."""
    return db.scalar(select(WorkShift.site_id)
                     .where(WorkShift.user_id == user_id, WorkShift.deleted_at.is_(None))
                     .order_by(WorkShift.started_at.desc()).limit(1))


def local_hhmm(db: Session, moment: datetime) -> str:
    tz, _ = _settings(db)
    return moment.astimezone(tz).strftime("%H:%M")


def minutes(shift: WorkShift) -> int:
    return int((shift.ended_at - shift.started_at).total_seconds() // 60)
