"""Daily shopping checklist and shopping list (owner, agent-room replies 355-358), one per site. Every role fills it
in; admin and manager edit its stores and items. Rules: app/services/shopping.py."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.api.deps import DbSession, require
from app.core.permissions import Perm, has_perm
from app.models import ShopItem, ShopMark, ShopMarkKind, ShopMarkStatus, ShopStore, User
from app.services import shopping as svc

router = APIRouter(prefix="/shopping", tags=["shopping"])
Filler = Annotated[User, Depends(require(Perm.shopping_fill))]
Editor = Annotated[User, Depends(require(Perm.manage_shopping))]


# ---------------------------------------------------------------- schemas
class ItemOut(BaseModel):
    id: int
    store_id: int
    name: str
    mark_kind: ShopMarkKind
    variants: list[str]
    is_active: bool


class StoreOut(BaseModel):
    id: int
    site_id: int
    name: str
    note: str
    is_active: bool
    items: list[ItemOut]


class MarkOut(BaseModel):
    business_date: date
    status: ShopMarkStatus
    variants: list[str]
    left_qty: Decimal | None
    note: str
    item_name: str  # as it was when marked
    store_name: str
    marked_by: str
    marked_at: datetime
    bought_by: str | None
    bought_at: datetime | None


class RowOut(BaseModel):
    item: ItemOut
    mark: MarkOut | None


class BlockOut(BaseModel):
    store: StoreOut  # items: empty here, they are in rows
    rows: list[RowOut]


class DayOut(BaseModel):
    site_id: int
    business_date: date
    today: date
    stores: list[BlockOut]


class ListOut(BaseModel):
    site_id: int
    business_date: date
    today: date
    stores: list[BlockOut]  # the day's marks to buy
    earlier: list[BlockOut]  # not bought from the last 7 days (each with its own business_date)


class WeekRowOut(BaseModel):
    item: ItemOut
    marks: list[MarkOut | None]  # one per day


class WeekBlockOut(BaseModel):
    store: StoreOut
    rows: list[WeekRowOut]


class WeekOut(BaseModel):
    site_id: int
    days: list[date]
    today: date
    stores: list[WeekBlockOut]


class MarkIn(BaseModel):
    status: ShopMarkStatus
    variants: list[str] = Field(default_factory=list, max_length=svc.MAX_VARIANTS)
    left_qty: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    note: str = Field(default="", max_length=200)


class BoughtIn(BaseModel):
    bought: bool


class StoreIn(BaseModel):
    site_id: int
    name: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=500)


class StorePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    note: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class ItemIn(BaseModel):
    store_id: int
    name: str = Field(min_length=1, max_length=100)
    mark_kind: ShopMarkKind = ShopMarkKind.check
    variants: list[str] = Field(default_factory=list, max_length=svc.MAX_VARIANTS)


class ItemPatch(BaseModel):
    store_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)
    mark_kind: ShopMarkKind | None = None
    variants: list[str] | None = Field(default=None, max_length=svc.MAX_VARIANTS)
    is_active: bool | None = None


class MoveIn(BaseModel):
    direction: Literal["up", "down"]


# ---------------------------------------------------------------- helpers
def _item(it: ShopItem) -> ItemOut:
    return ItemOut(id=it.id, store_id=it.store_id, name=it.name, mark_kind=it.mark_kind, variants=list(it.variants),
                   is_active=it.is_active)


def _store(s: ShopStore, items: list[ShopItem] = ()) -> StoreOut:
    return StoreOut(id=s.id, site_id=s.site_id, name=s.name, note=s.note, is_active=s.is_active, items=[_item(i) for i in items])


def _mark(m: ShopMark, names: dict[int, str]) -> MarkOut:
    return MarkOut(business_date=m.business_date, status=m.status, variants=list(m.variants), left_qty=m.left_qty,
                   note=m.note, item_name=m.item_name, store_name=m.store_name, marked_by=names.get(m.marked_by, "?"),
                   marked_at=m.marked_at, bought_by=names.get(m.bought_by) if m.bought_by else None, bought_at=m.bought_at)


def _names(db, marks) -> dict[int, str]:
    return svc.user_names(db, {i for m in marks if m for i in (m.marked_by, m.bought_by) if i})


def _blocks(db, blocks: list[svc.StoreBlock]) -> list[BlockOut]:
    names = _names(db, [m for b in blocks for _, m in b.rows])
    return [BlockOut(store=_store(b.store), rows=[RowOut(item=_item(it), mark=_mark(m, names) if m else None) for it, m in b.rows])
            for b in blocks]


# --------------------------------------------------------------- checklist
@router.get("/days/{day}", response_model=DayOut)
def get_day(day: date, site_id: int, _: Filler, db: DbSession) -> DayOut:
    t = svc.check_day(db, day)
    return DayOut(site_id=site_id, business_date=day, today=t, stores=_blocks(db, svc.checklist(db, site_id, day)))


@router.get("/today", response_model=DayOut)
def get_today(site_id: int, _: Filler, db: DbSession) -> DayOut:
    t = svc.today(db)
    return DayOut(site_id=site_id, business_date=t, today=t, stores=_blocks(db, svc.checklist(db, site_id, t)))


@router.put("/days/{day}/items/{item_id}", response_model=MarkOut)
def put_mark(day: date, item_id: int, body: MarkIn, user: Filler, db: DbSession) -> MarkOut:
    m = svc.set_mark(db, user, day, item_id, body.status, body.variants, body.left_qty, body.note)
    return _mark(m, _names(db, [m]))


@router.delete("/days/{day}/items/{item_id}", status_code=204)
def delete_mark(day: date, item_id: int, _: Filler, db: DbSession) -> Response:
    svc.clear_mark(db, day, item_id)
    return Response(status_code=204)


@router.put("/days/{day}/items/{item_id}/bought", response_model=MarkOut)
def put_bought(day: date, item_id: int, body: BoughtIn, user: Filler, db: DbSession) -> MarkOut:
    m = svc.set_bought(db, user, day, item_id, body.bought)
    return _mark(m, _names(db, [m]))


@router.get("/list", response_model=ListOut)
def get_list(site_id: int, _: Filler, db: DbSession, day: date | None = None) -> ListOut:
    t = svc.today(db)
    d = day or t
    svc.check_day(db, d)
    now, earlier = svc.shopping_list(db, site_id, d)
    return ListOut(site_id=site_id, business_date=d, today=t, stores=_blocks(db, now), earlier=_blocks(db, earlier))


@router.get("/week", response_model=WeekOut)
def get_week(site_id: int, start: date, _: Filler, db: DbSession) -> WeekOut:
    days, blocks, marks = svc.week(db, site_id, start)
    names = _names(db, marks.values())
    stores = [WeekBlockOut(store=_store(b.store), rows=[
        WeekRowOut(item=_item(it), marks=[_mark(marks[(it.id, d)], names) if (it.id, d) in marks else None for d in days])
        for it, _ in b.rows]) for b in blocks]
    return WeekOut(site_id=site_id, days=days, today=svc.today(db), stores=stores)


# ----------------------------------------------------------------- catalog
@router.get("/catalog", response_model=list[StoreOut])
def get_catalog(site_id: int, user: Filler, db: DbSession) -> list[StoreOut]:
    """Hidden stores and items only for those who edit them."""
    return [_store(s, items) for s, items in svc.stores(db, site_id, hidden=has_perm(user.role, Perm.manage_shopping))]


@router.post("/stores", response_model=StoreOut, status_code=201)
def post_store(body: StoreIn, _: Editor, db: DbSession) -> StoreOut:
    return _store(svc.create_store(db, body.site_id, body.name, body.note))


@router.patch("/stores/{store_id}", response_model=StoreOut)
def patch_store(store_id: int, body: StorePatch, _: Editor, db: DbSession) -> StoreOut:
    return _store(svc.update_store(db, store_id, body.model_dump(exclude_unset=True, exclude_none=True)))


@router.post("/stores/{store_id}/move", status_code=204)
def move_store(store_id: int, body: MoveIn, _: Editor, db: DbSession) -> Response:
    svc.move(db, ShopStore, store_id, body.direction == "up")
    return Response(status_code=204)


@router.post("/items", response_model=ItemOut, status_code=201)
def post_item(body: ItemIn, _: Editor, db: DbSession) -> ItemOut:
    return _item(svc.create_item(db, body.store_id, body.name, body.mark_kind, body.variants))


@router.patch("/items/{item_id}", response_model=ItemOut)
def patch_item(item_id: int, body: ItemPatch, _: Editor, db: DbSession) -> ItemOut:
    return _item(svc.update_item(db, item_id, body.model_dump(exclude_unset=True, exclude_none=True)))


@router.post("/items/{item_id}/move", status_code=204)
def move_item(item_id: int, body: MoveIn, _: Editor, db: DbSession) -> Response:
    svc.move(db, ShopItem, item_id, body.direction == "up")
    return Response(status_code=204)
