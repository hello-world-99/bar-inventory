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
    InventoryStatus,
    Location,
    LocationKind,
    Product,
    SalesImport,
    SalesImportStatus,
    Site,
    StockDocument,
    StockMovement,
    User,
)
from app.services import inventory as inventory_service
from app.services import sales
from app.services.posting import db_now, error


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
    """Today's count of a kitchen (its list: inventory.start). Completed without zeroing: a product left uncounted
    keeps its stock."""
    loc, _site = kitchen(db, location_id, active=True)
    day = sales.current_business_day(db)
    inv = inventory_service.start(db, user, loc.id, f"Daily count {day.isoformat()}", business_date=day)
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


def _previous(db: Session, location_id: int, day: date) -> Inventory | None:
    prev = daily_count(db, location_id, day - timedelta(days=1))
    return prev if prev is not None and prev.status == InventoryStatus.completed else None


def _pos(db: Session, site: Site, loc: Location, day: date) -> tuple[SalesImport | None, dict[int, Decimal]]:
    """The POS day of the site (draft or done) and what it sends to this kitchen by the norms."""
    pos = db.scalar(select(SalesImport).where(SalesImport.site_id == site.id, SalesImport.sales_date == day,
                                              SalesImport.status != SalesImportStatus.voided))
    ideal: dict[int, Decimal] = {}
    if pos is not None:
        for (pid, at), qty in sales.compute_usage(db, pos).totals().items():
            if at == loc.id:
                ideal[pid] = qty
    return pos, ideal


def _start_inflow(db: Session, pid: int, loc: Location, day_start: datetime, before, until: datetime) -> tuple[Decimal, Decimal]:
    """Start of the day (yesterday's counted value, else the book stock before the day) and what came in up to `until`."""
    if before is not None:
        return before.counted_base, _inflow(db, pid, loc.id, before.counted_at, until, inclusive_start=False)
    return _book_before(db, pid, loc.id, day_start), _inflow(db, pid, loc.id, day_start, until, inclusive_start=True)


def pos_expected(db: Session, inv: Inventory) -> tuple[str, date, dict[int, Decimal]] | None:
    """Expected of a kitchen count by the POS file of its business day (owner, reply 201: "the expected value from
    today's Excel report"; reply 206: any count of a kitchen, not only the evening one). The day is the count's
    business_date, else the business day it was started in. Per line: start + in - what the file uses (in up to its
    count, or up to now while not counted). Display only: completing still sets the stock to what was counted.
    None for a place that is not a kitchen of a site; status "none" (no file yet) gives no values."""
    loc = db.get(Location, inv.location_id)
    site = db.get(Site, loc.site_id) if loc is not None and loc.site_id is not None else None
    if loc is None or site is None or loc.kind != LocationKind.kitchen:
        return None
    day = inv.business_date or sales.business_day_of(db, inv.started_at)
    pos, ideal = _pos(db, site, loc, day)
    if pos is None:
        return "none", day, {}
    prev = _previous(db, loc.id, day)
    prev_lines = {x.product_id: x for x in (prev.lines if prev is not None else []) if x.counted_base is not None}
    day_start = sales.day_start(db, day)
    now = db_now(db)
    pids = [x.product_id for x in inv.lines]
    if not pids:
        return ("draft" if pos.status == SalesImportStatus.draft else "done"), day, {}
    # a few grouped queries for the whole count instead of two per line (count reports list them, reply 222)
    book = dict(db.execute(
        select(StockMovement.product_id, func.sum(StockMovement.delta_base))
        .where(StockMovement.location_id == loc.id, StockMovement.product_id.in_(pids), StockMovement.doc_date < day_start)
        .group_by(StockMovement.product_id)
    ).all())
    lows = [day_start] + [x.counted_at for x in prev_lines.values()]
    orig = aliased(StockDocument)
    moving = or_(
        StockDocument.type.in_([DocType.receipt, DocType.transfer]),
        and_(StockDocument.type == DocType.reversal, orig.type.in_([DocType.receipt, DocType.transfer])),
    )
    ins: dict[int, list[tuple[datetime, Decimal]]] = {}
    for pid, delta, at in db.execute(
        select(StockMovement.product_id, StockMovement.delta_base, StockMovement.doc_date)
        .join(StockDocument, StockDocument.id == StockMovement.document_id)
        .outerjoin(orig, orig.id == StockDocument.reversal_of)
        .where(StockMovement.location_id == loc.id, StockMovement.product_id.in_(pids), StockMovement.doc_date >= min(lows),
               StockMovement.doc_date <= now, moving)
    ):
        ins.setdefault(pid, []).append((at, delta))
    out: dict[int, Decimal] = {}
    for line in inv.lines:
        pid = line.product_id
        until = line.counted_at if line.counted_base is not None and line.counted_at is not None else now
        before = prev_lines.get(pid)
        if before is not None:  # as _start_inflow: after yesterday's count, up to this one
            start = before.counted_base
            inflow = sum((d for at, d in ins.get(pid, []) if before.counted_at < at <= until), Decimal(0))
        else:
            start = Decimal(book.get(pid) or 0)
            inflow = sum((d for at, d in ins.get(pid, []) if day_start <= at <= until), Decimal(0))
        out[pid] = (start + inflow - ideal.get(pid, Decimal(0))).quantize(QTY_QUANT)
    return ("draft" if pos.status == SalesImportStatus.draft else "done"), day, out


def report(db: Session, location_id: int, day: date) -> Report:
    loc, site = kitchen(db, location_id)
    pct = load_settings(db).usage_diff_pct
    count = daily_count(db, loc.id, day)
    prev = _previous(db, loc.id, day)
    pos, ideal = _pos(db, site, loc, day)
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
            start, inflow = _start_inflow(db, pid, loc, day_start, before, line.counted_at)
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

