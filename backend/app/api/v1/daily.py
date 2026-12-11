"""Daily kitchen count and its comparison with the POS file (owner, agent-room replies 184-188)."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import DbSession
from app.api.v1.inventories import Counter, InventoryDetail, Viewer, _detail, _get, _run
from app.models import BaseUnit, InventoryStatus, Unit
from app.services import daily as svc
from app.services import sales

router = APIRouter(prefix="/daily-counts", tags=["inventory"])


class StartIn(BaseModel):
    location_id: int  # the kitchen of a site; the day is today's business day


class DailyItem(BaseModel):
    product_id: int
    name: str
    sku: str
    unit: Unit
    base_unit: BaseUnit
    unit_size: Decimal
    start_base: Decimal | None
    start_counted: bool  # start is yesterday's count; false: the book stock at the start of the day
    in_base: Decimal | None  # receipts and transfers, in minus out
    end_base: Decimal | None  # counted tonight
    fact_base: Decimal | None
    ideal_base: Decimal | None  # by the POS file; null while the day has no file
    diff_base: Decimal | None
    red: bool


class DailyReport(BaseModel):
    location_id: int
    location_name: str
    site_id: int
    site_name: str
    business_date: date
    today: date  # the current business day
    count_id: int | None
    count_status: InventoryStatus | None
    previous_count_id: int | None
    pos_status: Literal["none", "draft", "done"]
    pos_import_id: str | None
    yesterday_pos_missing: bool  # see services/daily.py: a warning, the rows are not coloured for it
    diff_pct: int
    items: list[DailyItem]
    red_count: int


class DailyDay(BaseModel):
    business_date: date
    count_status: InventoryStatus | None
    pos_status: Literal["none", "draft", "done"]
    compared: int  # products with both a fact and the file
    red_count: int


def _out(r: svc.Report, today: date) -> DailyReport:
    items = [DailyItem(product_id=i.product.id, name=i.product.name, sku=i.product.sku, unit=i.product.unit, base_unit=i.product.base_unit,
                       unit_size=i.product.unit_size, start_base=i.start, start_counted=i.start_counted, in_base=i.inflow, end_base=i.end,
                       fact_base=i.fact, ideal_base=i.ideal, diff_base=i.diff, red=i.red) for i in r.items]
    return DailyReport(
        location_id=r.location.id, location_name=r.location.name, site_id=r.site.id, site_name=r.site.name, business_date=r.day, today=today,
        count_id=r.count.id if r.count else None, count_status=r.count.status if r.count else None,
        previous_count_id=r.previous.id if r.previous else None, pos_status=r.pos_status, pos_import_id=str(r.pos.id) if r.pos else None,
        yesterday_pos_missing=r.yesterday_pos_missing, diff_pct=r.diff_pct, items=items, red_count=sum(i.red for i in items),
    )


@router.post("", response_model=InventoryDetail, status_code=201)
def start_daily(body: StartIn, user: Counter, db: DbSession) -> InventoryDetail:
    inv = _run(db, lambda: svc.start(db, user, body.location_id))
    return _detail(db, user, _get(db, inv.id))


@router.get("/report", response_model=DailyReport)
def daily_report(location_id: int, _: Viewer, db: DbSession, day: date | None = None) -> DailyReport:
    today = sales.current_business_day(db)
    return _out(svc.report(db, location_id, day or today), today)


@router.get("/week", response_model=list[DailyDay])
def daily_week(location_id: int, _: Viewer, db: DbSession, day: date | None = None) -> list[DailyDay]:
    """The seven business days up to `day` (today by default), newest first."""
    today = sales.current_business_day(db)
    end = day or today
    out = []
    for back in range(7):
        r = svc.report(db, location_id, end - timedelta(days=back))
        out.append(DailyDay(business_date=r.day, count_status=r.count.status if r.count else None, pos_status=r.pos_status,
                            compared=sum(i.diff is not None for i in r.items), red_count=sum(i.red for i in r.items)))
    return out
