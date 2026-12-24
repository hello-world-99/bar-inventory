"""Work hours (owner, agent-room replies 501, 507): "My hours" for staff and managers (their own shifts, today only for
staff), "Team" for admin and manager (everyone but the admin, by day and week). Rules: app/services/hours.py."""

from datetime import date, datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbSession, require
from app.core.permissions import Perm, has_perm
from app.models import Role, User, WorkShift
from app.services import hours as svc
from app.services import shopping

router = APIRouter(prefix="/hours", tags=["hours"])
Own = Annotated[User, Depends(require(Perm.hours_own))]
Team = Annotated[User, Depends(require(Perm.hours_team))]


def _any(user: CurrentUser) -> User:
    if not (has_perm(user.role, Perm.hours_own) or has_perm(user.role, Perm.hours_team)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    return user


Enterer = Annotated[User, Depends(_any)]


# ---------------------------------------------------------------- schemas
class ShiftOut(BaseModel):
    id: int
    user_id: int
    site_id: int
    business_date: date
    start: str  # HH:MM in the settings' time zone
    end: str
    started_at: datetime
    ended_at: datetime
    minutes: int
    note: str
    created_by: str
    updated_by: str | None  # the last change, if any: shown as "edited by X" when it is not the person themself
    updated_at: datetime | None
    by_other: bool  # added or last changed by someone else (owner, 507: a visible mark)
    can_edit: bool  # for the user asking


class MineOut(BaseModel):
    week: date  # its Monday
    day_starts_at: str  # HH:MM: the client reads HH:MM inside the business day the same way (lib/hours.ts)
    days: list[date]
    today: date
    last_site_id: int | None
    shifts: list[ShiftOut]


class PersonOut(BaseModel):
    id: int
    name: str
    role: Role
    is_active: bool


class TeamOut(BaseModel):
    week: date
    day_starts_at: str  # HH:MM: the client reads HH:MM inside the business day the same way (lib/hours.ts)
    days: list[date]
    today: date
    people: list[PersonOut]
    shifts: list[ShiftOut]


class ShiftIn(BaseModel):
    user_id: int | None = None  # someone else's: hours_team only; by default the user's own
    site_id: int
    business_date: date
    start: time
    end: time
    note: str = Field(default="", max_length=200)


# ---------------------------------------------------------------- helpers
def _out(db, shifts: list[WorkShift], viewer: User) -> list[ShiftOut]:
    names = shopping.user_names(db, {i for s in shifts for i in (s.created_by, s.updated_by) if i})
    t = svc.today(db)
    team = svc.is_team(viewer)
    return [ShiftOut(
        id=s.id, user_id=s.user_id, site_id=s.site_id, business_date=s.business_date,
        start=svc.local_hhmm(db, s.started_at), end=svc.local_hhmm(db, s.ended_at),
        started_at=s.started_at, ended_at=s.ended_at, minutes=svc.minutes(s), note=s.note,
        created_by=names.get(s.created_by, "?"), updated_by=names.get(s.updated_by) if s.updated_by else None,
        updated_at=s.updated_at,
        by_other=s.created_by != s.user_id or (s.updated_by is not None and s.updated_by != s.user_id),
        can_edit=team or (s.user_id == viewer.id and s.business_date == t),
    ) for s in shifts]


def _day_start(db) -> str:
    return svc._settings(db)[1].strftime("%H:%M")


def _week(db, week: date | None) -> tuple[date, list[date], date]:
    t = svc.today(db)
    start = svc.monday(week or t)
    return start, [date.fromordinal(start.toordinal() + i) for i in range(7)], t


def _body(user: User, b: ShiftIn) -> svc.ShiftIn:
    return svc.ShiftIn(user_id=b.user_id if b.user_id is not None else user.id, site_id=b.site_id,
                       business_date=b.business_date, start=b.start.replace(second=0, microsecond=0),
                       end=b.end.replace(second=0, microsecond=0), note=b.note)


# ---------------------------------------------------------------- routes
@router.get("/me", response_model=MineOut)
def mine(user: Own, db: DbSession, week: date | None = None) -> MineOut:
    start, days, t = _week(db, week)
    shifts = svc.week_shifts(db, start, user_id=user.id)
    return MineOut(week=start, day_starts_at=_day_start(db), days=days, today=t, last_site_id=svc.last_site(db, user.id),
                   shifts=_out(db, shifts, user))


@router.get("/team", response_model=TeamOut)
def team(user: Team, db: DbSession, week: date | None = None, site_id: int | None = None) -> TeamOut:
    start, days, t = _week(db, week)
    shifts = svc.week_shifts(db, start, site_id=site_id)
    everyone = svc.week_shifts(db, start) if site_id is not None else shifts
    people = [PersonOut(id=u.id, name=u.full_name or u.username, role=u.role, is_active=u.is_active)
              for u in svc.team_users(db, everyone)]
    return TeamOut(week=start, day_starts_at=_day_start(db), days=days, today=t, people=people, shifts=_out(db, shifts, user))


@router.post("/shifts", response_model=ShiftOut, status_code=201)
def add_shift(body: ShiftIn, user: Enterer, db: DbSession) -> ShiftOut:
    return _out(db, [svc.add(db, user, _body(user, body))], user)[0]


@router.put("/shifts/{shift_id}", response_model=ShiftOut)
def change_shift(shift_id: int, body: ShiftIn, user: Enterer, db: DbSession) -> ShiftOut:
    if body.user_id is None:  # a change keeps the shift's person unless one is named
        body.user_id = svc.get(db, shift_id).user_id
    return _out(db, [svc.change(db, user, shift_id, _body(user, body))], user)[0]


@router.delete("/shifts/{shift_id}", status_code=204)
def delete_shift(shift_id: int, user: Enterer, db: DbSession) -> Response:
    svc.delete(db, user, shift_id)
    return Response(status_code=204)
