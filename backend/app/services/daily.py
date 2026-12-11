"""Daily kitchen count and its comparison with the POS file (owner, agent-room replies 184-188: variant "v + comparison").

In the evening a member of staff counts what is LEFT in the kitchen of a site: an ordinary inventory (the stock is set
to what was counted) marked with the business day. The POS day keeps writing off by the norms; a product the count has
already counted after the sales is covered, not written off twice (sales.post).

Comparison per product for one kitchen and one business day, computed on the fly so an edited POS day shows at once:
  fact  = start + in - end
          start: what yesterday's daily count counted (or, without one, the book stock at the start of the day);
          in:    receipts and transfers (in minus out, net of their reversals) between the start and the count;
          end:   what today's count counted;
  ideal = what the POS file of that site and day sends to this kitchen by the norms (draft days too);
  diff  = fact - ideal; red when it is at least one unit of the product and more than usage_diff_pct of ideal.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.api.v1.settings import load_settings
from app.core.units import QTY_QUANT
from app.models import (
    DocType,
    Inventory,
    InventoryLine,
    InventoryStatus,
    Location,
    LocationKind,
    PosItem,
    PosItemComponent,
    PosStation,
    Product,
    ProductLocationMin,
    SalesImport,
    SalesImportStatus,
    Site,
    StockDocument,
    StockMovement,
    User,
)
from app.services import inventory as inventory_service
from app.services import sales
from app.services.posting import error


def kitchen(db: Session, location_id: int, *, active: bool = False) -> tuple[Location, Site]:
    loc = db.get(Location, location_id)
    site = db.get(Site, loc.site_id) if loc is not None and loc.site_id is not None else None
    if loc is None or site is None or loc.kind != LocationKind.kitchen:
        raise error(422, "The daily count is for the kitchen of a location", "not_a_kitchen")
    if active and not (loc.is_active and site.is_active):
        raise error(422, "Unknown or inactive location", "inactive_location")
    return loc, site


def daily_count(db: Session, location_id: int, day: date) -> Inventory | None:
    return db.scalar(select(Inventory).where(Inventory.location_id == location_id, Inventory.business_date == day,
                                             Inventory.status != InventoryStatus.cancelled))


def start(db: Session, user: User, location_id: int) -> Inventory:
    """Today's count of a kitchen: its shelf (every product with stock there), the products of the kitchen norms and
    those with a minimum at this kitchen. Completed without zeroing: a product left uncounted keeps its stock."""
    loc, _site = kitchen(db, location_id, active=True)
    day = sales.current_business_day(db)
    inv = inventory_service.start(db, user, loc.id, f"Daily count {day.isoformat()}", business_date=day)
    have = set(db.scalars(select(InventoryLine.product_id).where(InventoryLine.inventory_id == inv.id)))
    norm = db.scalars(
        select(PosItemComponent.product_id).distinct()
        .join(PosItem, PosItem.id == PosItemComponent.pos_item_id)
        .join(Product, Product.id == PosItemComponent.product_id)
        .where(PosItem.station == PosStation.kitchen, Product.is_active)
        .order_by(PosItemComponent.product_id)
    )
    mins = db.scalars(
        select(ProductLocationMin.product_id).join(Product, Product.id == ProductLocationMin.product_id)
        .where(ProductLocationMin.location_id == loc.id, Product.is_active)
    )
    db.add_all(InventoryLine(inventory_id=inv.id, product_id=pid, expected_at_start_base=Decimal(0), version=1)
               for pid in sorted(set(norm) | set(mins)) if pid not in have)
    db.flush()
    return inv


# --------------------------------------------------------------- comparison
@dataclass
class Item:
    product: Product
    start: Decimal | None
    start_counted: bool  # start is yesterday's count, not the book stock
    inflow: Decimal | None
    end: Decimal | None
    fact: Decimal | None
    ideal: Decimal | None
    diff: Decimal | None
    red: bool


@dataclass
class Report:
    location: Location
    site: Site
    day: date
    count: Inventory | None
    previous: Inventory | None  # yesterday's completed daily count
    pos: SalesImport | None
    yesterday_pos_missing: bool  # book start while yesterday's POS day is not written off: fact may hold two days
    diff_pct: int
    items: list[Item]

    @property
    def pos_status(self) -> str:
        if self.pos is None:
            return "none"
        return "draft" if self.pos.status == SalesImportStatus.draft else "done"


def _inflow(db: Session, product_id: int, location_id: int, after: datetime, until: datetime, inclusive_start: bool) -> Decimal:
    orig = aliased(StockDocument)
    moving = or_(
        StockDocument.type.in_([DocType.receipt, DocType.transfer]),
        and_(StockDocument.type == DocType.reversal, orig.type.in_([DocType.receipt, DocType.transfer])),
    )
    lower = StockMovement.doc_date >= after if inclusive_start else StockMovement.doc_date > after
    v = db.scalar(
        select(func.coalesce(func.sum(StockMovement.delta_base), 0))
        .join(StockDocument, StockDocument.id == StockMovement.document_id)
        .outerjoin(orig, orig.id == StockDocument.reversal_of)
        .where(StockMovement.product_id == product_id, StockMovement.location_id == location_id, lower,
               StockMovement.doc_date <= until, moving)
    )
    return Decimal(v)


def _book_before(db: Session, product_id: int, location_id: int, moment: datetime) -> Decimal:
    v = db.scalar(select(func.coalesce(func.sum(StockMovement.delta_base), 0)).where(
        StockMovement.product_id == product_id, StockMovement.location_id == location_id, StockMovement.doc_date < moment))
    return Decimal(v)


def report(db: Session, location_id: int, day: date) -> Report:
    loc, site = kitchen(db, location_id)
    pct = load_settings(db).usage_diff_pct
    count = daily_count(db, loc.id, day)
    prev = daily_count(db, loc.id, day - timedelta(days=1))
    prev = prev if prev is not None and prev.status == InventoryStatus.completed else None
    pos = db.scalar(select(SalesImport).where(SalesImport.site_id == site.id, SalesImport.sales_date == day,
                                              SalesImport.status != SalesImportStatus.voided))
    ideal: dict[int, Decimal] = {}
    if pos is not None:
        for (pid, at), qty in sales.compute_usage(db, pos).totals().items():
            if at == loc.id:
                ideal[pid] = qty
    lines = {x.product_id: x for x in (count.lines if count is not None else [])}
    prev_lines = {x.product_id: x for x in (prev.lines if prev is not None else []) if x.counted_base is not None}
    pids = set(lines) | set(ideal)
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(pids)))} if pids else {}
    day_start = sales.day_start(db, day)

    items = []
    for pid in sorted(pids, key=lambda i: products[i].name.lower()):
        p = products[pid]
        line = lines.get(pid)
        end = line.counted_base if line is not None else None
        start = inflow = fact = None
        before = prev_lines.get(pid)
        if end is not None:
            if before is not None:
                start = before.counted_base
                inflow = _inflow(db, pid, loc.id, before.counted_at, line.counted_at, inclusive_start=False)
            else:
                start = _book_before(db, pid, loc.id, day_start)
                inflow = _inflow(db, pid, loc.id, day_start, line.counted_at, inclusive_start=True)
            fact = (start + inflow - end).quantize(QTY_QUANT)
        want = ideal.get(pid, Decimal(0)) if pos is not None else None
        diff = (fact - want).quantize(QTY_QUANT) if fact is not None and want is not None else None
        red = diff is not None and abs(diff) >= p.unit_size and abs(diff) * 100 > want * pct
        items.append(Item(p, start, before is not None, inflow, end, fact, want, diff, red))
    missing = False
    if prev is None and any(i.start is not None for i in items):
        missing = not db.scalar(select(func.count()).select_from(SalesImport).where(
            SalesImport.site_id == site.id, SalesImport.sales_date == day - timedelta(days=1), SalesImport.status.in_(sales.DONE)))
    return Report(loc, site, day, count, prev, pos, missing, pct, items)


def missing_yesterday(db: Session) -> list[tuple[Site, Location, date]]:
    """Kitchens of active sites whose evening count of yesterday was not completed (dashboard line, reply 185 p. 5).
    Only kitchens that have started doing it (any daily count before), so the line does not greet the first day."""
    day = sales.current_business_day(db) - timedelta(days=1)
    done = select(Inventory.location_id).where(Inventory.business_date == day, Inventory.status == InventoryStatus.completed)
    began = select(Inventory.location_id).where(Inventory.business_date < day, Inventory.status == InventoryStatus.completed)
    rows = db.execute(
        select(Site, Location).join(Location, Location.site_id == Site.id)
        .where(Site.is_active, Location.is_active, Location.kind == LocationKind.kitchen,
               Location.id.not_in(done), Location.id.in_(began))
        .order_by(Site.id)
    ).all()
    return [(s, loc, day) for s, loc in rows]

