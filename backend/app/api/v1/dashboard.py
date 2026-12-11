"""Dashboard (requirements 2.1): headline numbers, low stock, recent activity (every document type), recent counts."""

import math
from datetime import date
from decimal import Decimal

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select

from app.api.deps import DbSession, require
from app.api.v1.documents import list_documents
from app.api.v1.inventories import InventoryOut, list_inventories
from app.core.permissions import Perm
from app.models import Inventory, InventoryStatus, Location, LocationKind, Product, ProductLocationMin, Site, StockBalance, Unit, User
from app.schemas_docs import DocSummary
from app.services import daily
from app.services import usage as usage_service

USAGE_DAYS = 7  # top usage: fact against ideal (item 6)
FORECAST_DAYS = 14  # average daily usage for "lasts N days" (item 7): a week is too noisy (weekends)
TOP = 8

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class LowStockItem(BaseModel):
    product_id: int
    name: str
    sku: str
    unit: Unit
    base_unit: str
    unit_size: Decimal
    total_qty_base: Decimal
    min_stock_base: Decimal


class LowAtLocationItem(LowStockItem):
    """At or below the product's own minimum at this location (reply 138); total_qty_base is the stock there."""

    location_id: int
    location_name: str


class UsageItem(BaseModel):
    """Usage of one product over USAGE_DAYS (owner, reply 141, variant A): fact = what really left the stock
    (POS and manual write-offs, count shortages); ideal = POS reports by the norms. fact - ideal = losses."""

    product_id: int
    name: str
    sku: str
    unit: Unit
    base_unit: str
    unit_size: Decimal
    fact_base: Decimal
    ideal_base: Decimal


class RunOutItem(BaseModel):
    """How long the stock of the place lasts at its average fact usage over FORECAST_DAYS closed days;
    days_left None = no usage. Stock elsewhere (the other site) is not counted: it comes only by transfers."""

    product_id: int
    name: str
    sku: str
    unit: Unit
    base_unit: str
    unit_size: Decimal
    total_qty_base: Decimal
    daily_base: Decimal
    days_left: int | None  # whole days, rounded down (owner, reply 145)
    is_low: bool  # at or below the product's minimum at this place
    min_stock_base: Decimal | None  # the minimum at this place, if any


class PlaceUsage(BaseModel):
    """One bar or kitchen (owner, reply 148: each place separately, grouped by site)."""

    location_id: int
    name: str
    kind: LocationKind
    top: list[UsageItem]
    running_out: list[RunOutItem]  # low here or lasting less than USAGE_DAYS, soonest first


class MissingCount(BaseModel):
    site_id: int
    site_name: str
    location_id: int
    business_date: date


class SiteUsage(BaseModel):
    site_id: int
    name: str
    places: list[PlaceUsage]  # bar, then kitchen
    low_count: int = 0  # products at or below their minimum at the bar or the kitchen (all of them, not only the shown)


class LocationValue(BaseModel):
    location_id: int
    name: str
    value: Decimal
    product_count: int
    is_active: bool  # a deactivated location still holding stock is listed, so the parts add up to stock_value
    site_id: int | None
    site_name: str | None
    kind: LocationKind | None


class Dashboard(BaseModel):
    product_count: int  # active products
    location_count: int  # active locations
    stock_value: Decimal  # current-price valuation, unrounded
    in_stock_count: int  # active products with total stock > 0
    low_stock_count: int
    negative_count: int  # (product, location) pairs below zero - something to check
    by_location: list[LocationValue]
    low_stock: list[LowStockItem]  # against the overall minimum, summed over locations
    low_at_location_count: int
    low_at_location: list[LowAtLocationItem]  # against per-location minimums, worst first
    usage_days: int
    forecast_days: int
    sites: list[SiteUsage]  # usage and forecast per bar and kitchen, grouped by site (replies 146-149)
    daily_missing: list[MissingCount] = []  # kitchens whose evening count of yesterday was not completed (reply 185 p. 5)
    counts_in_progress: int  # inventories not yet completed or cancelled (owner's item 3, reply 135)
    recent_activity: list[DocSummary]  # latest documents of every type, replaces separate deliveries/write-offs (item 8)
    recent_inventories: list[InventoryOut]


@router.get("", response_model=Dashboard)
def dashboard(user: Annotated[User, Depends(require(Perm.view))], db: DbSession) -> Dashboard:

    value = StockBalance.qty_base * Product.purchase_price / Product.unit_size
    totals = (
        select(StockBalance.product_id, func.sum(StockBalance.qty_base).label("total"))
        .group_by(StockBalance.product_id)
        .subquery()
    )
    total = func.coalesce(totals.c.total, 0)

    product_count = db.scalar(select(func.count()).select_from(Product).where(Product.is_active)) or 0
    location_count = db.scalar(select(func.count()).select_from(Location).where(Location.is_active)) or 0
    stock_value = db.scalar(select(func.coalesce(func.sum(value), 0)).select_from(StockBalance).join(Product, Product.id == StockBalance.product_id)) or 0
    in_stock = db.scalar(
        select(func.count()).select_from(Product).outerjoin(totals, totals.c.product_id == Product.id).where(Product.is_active, total > 0)
    ) or 0
    low_cond = and_(Product.is_active, Product.min_stock_base > 0, total <= Product.min_stock_base)
    low_rows = db.execute(
        select(Product, total)
        .outerjoin(totals, totals.c.product_id == Product.id)
        .where(low_cond)
        .order_by((total / Product.min_stock_base).asc(), func.lower(Product.name))
    ).all()
    here = func.coalesce(StockBalance.qty_base, 0)
    low_loc_rows = db.execute(
        select(Product, Location.id, Location.name, here, ProductLocationMin.min_stock_base)
        .join(Product, Product.id == ProductLocationMin.product_id)
        .join(Location, Location.id == ProductLocationMin.location_id)
        .outerjoin(StockBalance, and_(StockBalance.product_id == ProductLocationMin.product_id, StockBalance.location_id == ProductLocationMin.location_id))
        .where(Product.is_active, Location.is_active, here <= ProductLocationMin.min_stock_base)
        .order_by((here / ProductLocationMin.min_stock_base).asc(), func.lower(Product.name), func.lower(Location.name))
    ).all()
    in_progress = db.scalar(select(func.count()).select_from(Inventory).where(Inventory.status == InventoryStatus.in_progress)) or 0
    negative = db.scalar(select(func.count()).select_from(StockBalance).where(StockBalance.qty_base < 0)) or 0
    nonzero = func.count().filter(StockBalance.qty_base != 0)
    by_loc = db.execute(
        select(Location.id, Location.name, func.coalesce(func.sum(value), 0), nonzero, Location.is_active, Location.site_id, Site.name, Location.kind)
        .outerjoin(StockBalance, StockBalance.location_id == Location.id)
        .outerjoin(Product, Product.id == StockBalance.product_id)
        .outerjoin(Site, Site.id == Location.site_id)
        .group_by(Location.id, Location.name, Location.is_active, Location.site_id, Site.name, Location.kind)
        .having(or_(Location.is_active, nonzero > 0))
        .order_by(Location.is_active.desc(), Location.site_id.nulls_last(), Location.kind, func.lower(Location.name))
    ).all()

    return Dashboard(
        product_count=product_count,
        location_count=location_count,
        stock_value=Decimal(stock_value),
        in_stock_count=in_stock,
        low_stock_count=len(low_rows),
        negative_count=negative,
        by_location=[LocationValue(location_id=i, name=n, value=Decimal(v), product_count=c, is_active=a, site_id=si, site_name=sn, kind=k)
                     for i, n, v, c, a, si, sn, k in by_loc],
        low_stock=[
            LowStockItem(product_id=p.id, name=p.name, sku=p.sku, unit=p.unit, base_unit=p.base_unit.value, unit_size=p.unit_size,
                         total_qty_base=Decimal(t), min_stock_base=p.min_stock_base)
            for p, t in low_rows[:10]
        ],
        low_at_location_count=len(low_loc_rows),
        low_at_location=[
            LowAtLocationItem(product_id=p.id, name=p.name, sku=p.sku, unit=p.unit, base_unit=p.base_unit.value, unit_size=p.unit_size,
                              total_qty_base=Decimal(q), min_stock_base=m, location_id=li, location_name=ln)
            for p, li, ln, q, m in low_loc_rows[:10]
        ],
        usage_days=USAGE_DAYS,
        forecast_days=FORECAST_DAYS,
        sites=_site_usage(db),
        daily_missing=[MissingCount(site_id=s.id, site_name=s.name, location_id=loc.id, business_date=d) for s, loc, d in daily.missing_yesterday(db)],
        counts_in_progress=in_progress,
        recent_activity=list_documents(user, db, limit=8).items,
        recent_inventories=list_inventories(user, db, limit=5, exclude_cancelled=True),
    )


def _site_usage(db) -> list[SiteUsage]:
    week = usage_service.fact_and_ideal(db, USAGE_DAYS, closed=True)  # closed days too (owner, reply 153)
    longer = usage_service.fact_and_ideal(db, FORECAST_DAYS, closed=True)  # whole days only (reply 145)
    stock = {(p, loc): Decimal(q) for p, loc, q in db.execute(select(StockBalance.product_id, StockBalance.location_id, StockBalance.qty_base))}
    mins = {(m.product_id, m.location_id): m.min_stock_base for m in db.scalars(select(ProductLocationMin))}
    products = {p.id: p for p in db.scalars(select(Product).where(Product.is_active))}
    rows = db.execute(
        select(Site, Location).join(Location, Location.site_id == Site.id)
        .where(Site.is_active, Location.is_active).order_by(Site.id, Location.kind)
    ).all()
    sites: dict[int, SiteUsage] = {}
    low_at: dict[int, set[int]] = {}
    for site, loc in rows:
        place = PlaceUsage(location_id=loc.id, name=loc.name, kind=loc.kind, top=[], running_out=[])
        sites.setdefault(site.id, SiteUsage(site_id=site.id, name=site.name, places=[])).places.append(place)
        order: dict[int, Decimal | None] = {}  # exact days left: sorts 0.2 before 0.9 though both show "0 d"
        pids = {pid for pid, at in (*week, *longer, *mins) if at == loc.id and pid in products}
        for pid in pids:
            p = products[pid]
            unit = {"product_id": p.id, "name": p.name, "sku": p.sku, "unit": p.unit, "base_unit": p.base_unit.value, "unit_size": p.unit_size}
            fact, ideal = week.get((pid, loc.id), (Decimal(0), Decimal(0)))
            if fact or ideal:
                place.top.append(UsageItem(**unit, fact_base=fact, ideal_base=ideal))
            here = stock.get((pid, loc.id), Decimal(0))
            daily = max(longer.get((pid, loc.id), (Decimal(0), Decimal(0)))[0], Decimal(0)) / FORECAST_DAYS
            exact = max(here, Decimal(0)) / daily if daily > 0 else None
            minimum = mins.get((pid, loc.id))
            low = minimum is not None and here <= minimum
            if low:
                low_at.setdefault(site.id, set()).add(pid)
            if low or (exact is not None and exact < USAGE_DAYS):  # same as floor(exact) < 7
                place.running_out.append(RunOutItem(**unit, total_qty_base=here, daily_base=daily.quantize(Decimal("0.001")),
                                                    days_left=math.floor(exact) if exact is not None else None, is_low=low,
                                                    min_stock_base=minimum))
                order[pid] = exact
        place.top.sort(key=lambda x: (-x.fact_base / x.unit_size, -x.ideal_base / x.unit_size, x.name.lower()))  # in bottles, kg, pcs
        place.top = place.top[:TOP]
        place.running_out.sort(key=lambda x: (order[x.product_id] is None, order[x.product_id] or 0, x.name.lower()))
        place.running_out = place.running_out[:TOP]
    for sid, s in sites.items():
        s.low_count = len(low_at.get(sid, ()))
    return list(sites.values())
