"""POS sales imports: upload -> usage by the norms -> write-off (agent-room replies 30-32).

Every public function runs inside the caller's transaction and leaves the commit to the caller.

Rules:
  * a report belongs to a site, chosen at upload ("which bar the report is from", reply 147): one active (not
    voided) report per site and business day, and the same sales (content hash) only once per site - both are
    unique indexes, so concurrent uploads cannot slip past the checks;
  * each sold item is written off at the bar or the kitchen of that site, by the item's station (reply 148); one
    write-off document holds both places, and everything below is keyed by (product, location);
  * a draft shows the usage by the CURRENT norms; posting or covering freezes it in sales_import_usage;
  * the write-off is an ordinary 'write_off' document (reason 'sales') posted by posting.post_write_off, dated at
    the START of the sales business day. A product that a completed inventory counted at its location at or
    after that moment already lacks these sales in the count: it is skipped and marked as covered by that
    inventory (never "confirmed"); the rest is written off. Decided per (product, location) (reply 32 P3, 39 P2);
  * lock order: sales import row -> products -> balances (posting); inventory completion never locks imports.
"""

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

from app.api.v1.settings import load_settings
from app.core.permissions import Perm, has_perm
from app.core.units import QTY_QUANT, UnitError, base_qty_unit, to_base_for
from app.models import (
    Inventory,
    InventoryLine,
    InventoryStatus,
    Location,
    PosItem,
    PosStation,
    Product,
    SalesImport,
    SalesImportLine,
    SalesImportStatus,
    SalesImportUsage,
    Site,
    DocType,
    StockDocument,
    StockDocumentLine,
    StockMovement,
    Unit,
    User,
    WriteOffReason,
)
from app.schemas_docs import ReverseIn, ReverseKey, WriteOffIn, WriteOffLineIn
from app.schemas_sales import CorrectIn, PostIn, SetStockIn, VoidIn
from app.services import posting
from app.services.pos_xlsx import PosLine, PosReport, content_hash, file_date_warning, parse
from app.services.posting import error

ACTIVE = SalesImport.status != SalesImportStatus.voided
DONE = (SalesImportStatus.posted, SalesImportStatus.covered, SalesImportStatus.ignored)
MAX_AGE_DAYS = 366
PENDING_LIMIT = 31


# ------------------------------------------------------------ business days
def _day_settings(db: Session) -> tuple[ZoneInfo, time]:
    s = load_settings(db)
    return ZoneInfo(s.timezone), s.business_day_starts_at


def day_start(db: Session, d: date) -> datetime:
    tz, start = _day_settings(db)
    return datetime.combine(d, start, tz)


def business_day_of(db: Session, moment: datetime) -> date:
    tz, start = _day_settings(db)
    local = moment.astimezone(tz)
    return local.date() - timedelta(days=1) if local.time() < start else local.date()


def current_business_day(db: Session) -> date:
    return business_day_of(db, posting.db_now(db))


def default_sales_date(db: Session) -> date:
    return current_business_day(db) - timedelta(days=1)


# --------------------------------------------------------------------- usage
@dataclass
class Part:
    pos_code: str
    pos_name: str
    sold_qty: Decimal
    product_id: int
    per_unit_base: Decimal
    qty_base: Decimal
    covered_inventory_id: int | None = None  # skipped: a completed inventory already counted it
    covered_at: datetime | None = None
    unit_cost_base: Decimal | None = None
    location_id: int | None = None  # the bar or the kitchen of the site; None: the site has no such place now
    station: PosStation | None = None  # the kind of that place (bar / kitchen), by the product's place_kind
    ignored: bool = False  # its place was ignored when the report was written off (owner, reply 288): not written off


Pair = tuple[int, int]  # (product_id, location_id)


@dataclass
class Usage:
    parts: list[Part]
    unmapped: list[SalesImportLine]
    skipped: list[SalesImportLine]  # items marked "skip": never written off

    def totals(self) -> dict[Pair, Decimal]:
        """What is written off per (product, location); the parts of an ignored place are left out."""
        out: dict[Pair, Decimal] = defaultdict(Decimal)
        for p in self.parts:
            if not p.ignored:
                out[(p.product_id, p.location_id)] += p.qty_base
        return {k: v.quantize(QTY_QUANT) for k, v in out.items() if v > 0}

    def missing_places(self) -> list[str]:
        return sorted({p.station.value for p in self.parts if p.location_id is None and p.station is not None})

    def places(self) -> list[str]:
        """The kinds of place (bar, kitchen) this report uses: those an "ignore" can choose."""
        return sorted({p.station.value for p in self.parts if p.station is not None})

    def ignored_pairs(self) -> set[Pair]:
        return {(p.product_id, p.location_id) for p in self.parts if p.ignored}

    def ignore(self, kinds) -> None:
        """Mark the parts of these kinds of place (a full set: the others are written off)."""
        wanted = {PosStation(k) for k in kinds}
        for p in self.parts:
            p.ignored = p.station in wanted


def site_places(db: Session, site_id: int) -> dict[PosStation, int]:
    """The active bar and kitchen of a site: {station: location_id}."""
    rows = db.execute(select(Location.kind, Location.id).where(Location.site_id == site_id, Location.is_active)).all()
    return {PosStation(k.value): i for k, i in rows}


def _pos_items(db: Session, codes: list[str]) -> dict[str, PosItem]:
    rows = db.scalars(select(PosItem).options(selectinload(PosItem.components)).where(PosItem.code.in_(codes)))
    return {i.code: i for i in rows}


def compute_usage(db: Session, imp: SalesImport) -> Usage:
    items = _pos_items(db, [line.pos_code for line in imp.lines])
    frozen = imp.status in DONE
    used_codes = {u.pos_code for u in imp.usage}
    parts: list[Part] = []
    unmapped: list[SalesImportLine] = []
    skipped: list[SalesImportLine] = []
    places = {} if frozen else site_places(db, imp.site_id)
    kinds = {} if frozen else dict(db.execute(select(Product.id, Product.place_kind).where(
        Product.id.in_({c.product_id for i in items.values() for c in i.components}))).all())
    if frozen:
        loc_kinds = dict(db.execute(select(Location.id, Location.kind).where(Location.id.in_({u.location_id for u in imp.usage}))).all())
        parts = [Part(u.pos_code, u.pos_name, u.sold_qty, u.product_id, u.per_unit_base, u.qty_base, u.covered_inventory_id, u.covered_at,
                      u.unit_cost_base, u.location_id,
                      station=PosStation(loc_kinds[u.location_id].value) if loc_kinds.get(u.location_id) else None, ignored=u.ignored)
                 for u in imp.usage]
    for line in imp.lines:
        item = items.get(line.pos_code)
        if item is not None and item.station == PosStation.skip:
            skipped.append(line)
            continue
        if frozen:
            if line.pos_code not in used_codes and line.qty > 0:
                unmapped.append(line)
            continue
        if item is None or not item.components:
            if line.qty > 0:
                unmapped.append(line)
            continue
        sold = max(line.qty, Decimal(0))  # summed per code at parse time, then clamped (reply 32, N5)
        if sold == 0:
            continue
        for c in item.components:
            # each product from its own place at the site (owner, reply 238): a bar product in a dish comes off the bar
            station = PosStation(kinds[c.product_id].value)
            parts.append(Part(line.pos_code, line.pos_name, sold, c.product_id, c.qty_base, (sold * c.qty_base).quantize(QTY_QUANT),
                              location_id=places.get(station), station=station))
    return Usage(parts, unmapped, skipped)


def _snapshot(imp: SalesImport, usage: Usage) -> None:
    imp.usage = [
        SalesImportUsage(pos_code=p.pos_code, pos_name=p.pos_name, sold_qty=p.sold_qty, product_id=p.product_id, location_id=p.location_id,
                         per_unit_base=p.per_unit_base, qty_base=p.qty_base, covered_inventory_id=p.covered_inventory_id,
                         covered_at=p.covered_at, unit_cost_base=p.unit_cost_base, ignored=p.ignored)
        for p in usage.parts
    ]


# -------------------------------------------------------------------- upload
def _active(db: Session, *cond) -> SalesImport | None:
    return db.scalar(select(SalesImport).where(ACTIVE, *cond).with_for_update())


def _match_known_codes(db: Session, report: PosReport) -> None:
    """A POS that writes codes as numbers drops leading zeros (1783 for 001783): map such codes to a known POS
    item with the same digits, so its norm still applies (reply 39, N2). Unknown codes stay as they are."""
    known = {c.lstrip("0"): c for c in db.scalars(select(PosItem.code)) if c.isdigit()}
    merged: dict[str, PosLine] = {}
    for line in report.lines:
        if line.code.isdigit() and line.code not in known.values():
            line.code = known.get(line.code.lstrip("0"), line.code)
        prev = merged.get(line.code)
        if prev is None:
            merged[line.code] = line
        else:
            prev.qty += line.qty
            prev.revenue = None if prev.revenue is None or line.revenue is None else prev.revenue + line.revenue
    report.lines = list(merged.values())


def _who(user: User) -> str:
    return (user.full_name or user.username)[:100]


def upload(db: Session, user: User, import_id: uuid.UUID, sales_date: date, site_id: int, file_name: str, data: bytes,
           prepared_by: str | None = None) -> SalesImport:
    report = parse(data)  # ParseError -> 422 in the API
    _match_known_codes(db, report)
    chash = content_hash(report)
    fhash = hashlib.sha256(data).hexdigest()

    existing = db.get(SalesImport, import_id)
    if existing is not None:  # a retried upload
        if existing.content_sha256 == chash and existing.sales_date == sales_date and existing.site_id == site_id:
            return existing
        raise error(409, "A different sales import with this id already exists", "id_conflict")

    site = db.get(Site, site_id)
    if site is None or not site.is_active:
        raise error(422, "Unknown or inactive site", "inactive_site", site_id=site_id)
    today = current_business_day(db)
    if sales_date > today:
        raise error(422, "The sales date is in the future", "future_date")
    if sales_date < today - timedelta(days=MAX_AGE_DAYS):
        raise error(422, "The sales date is more than a year in the past", "date_too_old")

    same_day = _active(db, SalesImport.site_id == site_id, SalesImport.sales_date == sales_date)
    if same_day is not None:
        if same_day.status != SalesImportStatus.draft:
            raise error(409, f"Sales for {sales_date.isoformat()} are already {same_day.status.value}", "already_posted",
                        import_id=str(same_day.id), status=same_day.status.value)
        db.delete(same_day)  # an unposted draft of the same day is replaced by the new upload
        db.flush()
    same_content = _active(db, SalesImport.site_id == site_id, SalesImport.content_sha256 == chash)
    if same_content is not None:
        raise error(409, f"These sales were already imported for {same_content.sales_date.isoformat()}", "same_file",
                    import_id=str(same_content.id), sales_date=same_content.sales_date.isoformat())

    # Remember every POS item; the name follows the latest report. Sorted: concurrent uploads lock in one order.
    db.execute(
        pg_insert(PosItem)
        .values(sorted(({"code": line.code, "name": line.name} for line in report.lines), key=lambda r: r["code"]))
        .on_conflict_do_update(index_elements=[PosItem.code], set_={"name": pg_insert(PosItem).excluded.name})
    )
    warnings = list(report.warnings)
    if (w := file_date_warning(report, sales_date)) is not None:
        warnings.append(w)
    imp = SalesImport(
        id=import_id,
        sales_date=sales_date,
        site_id=site_id,
        file_name=file_name[:255],
        file_sha256=fhash,
        content_sha256=chash,
        status=SalesImportStatus.draft,
        total_qty=report.total_qty,
        total_revenue=report.total_revenue,
        warnings=warnings,
        uploaded_by=user.id,
        prepared_by=(prepared_by or "").strip()[:100] or _who(user),
    )
    imp.lines = [
        SalesImportLine(line_no=i, pos_code=line.code, pos_name=line.name, qty=line.qty, revenue=line.revenue)
        for i, line in enumerate(report.lines, 1)
    ]
    db.add(imp)
    db.flush()
    return imp


def _lock(db: Session, import_id: uuid.UUID) -> SalesImport:
    imp = db.scalar(
        select(SalesImport).where(SalesImport.id == import_id).with_for_update().execution_options(populate_existing=True)
    )
    if imp is None:
        raise error(404, "Sales import not found", "not_found")
    return imp


def covered_pairs(db: Session, moment: datetime, location_id: int, product_ids) -> dict[int, tuple[int, datetime]]:
    """Products whose stock at the location a COMPLETED inventory counted at or after `moment`: that count already
    reflects these sales, so writing them off would count them twice (reply 32 P3; decided per product, reply 39 P2).
    Returns product_id -> (inventory_id, counted_at) of the first such count."""
    rows = db.execute(
        select(InventoryLine.product_id, Inventory.id, InventoryLine.counted_at)
        .join(Inventory, Inventory.id == InventoryLine.inventory_id)
        .where(
            Inventory.status == InventoryStatus.completed,
            Inventory.location_id == location_id,
            InventoryLine.counted_base.is_not(None),
            InventoryLine.counted_at >= moment,
            InventoryLine.product_id.in_(sorted(set(product_ids))),
        )
        .order_by(InventoryLine.product_id, InventoryLine.counted_at)
    ).all()
    out: dict[int, tuple[int, datetime]] = {}
    for pid, inv_id, at in rows:
        out.setdefault(pid, (inv_id, at))
    return out


def covered_at_places(db: Session, moment: datetime, pairs) -> dict[Pair, tuple[int, datetime]]:
    """covered_pairs for (product, location) pairs at several locations: each location's own counts decide."""
    by_loc: dict[int, set[int]] = defaultdict(set)
    for pid, loc in pairs:
        by_loc[loc].add(pid)
    return {(pid, loc): c for loc, pids in sorted(by_loc.items()) for pid, c in covered_pairs(db, moment, loc, pids).items()}


def _pair_of(x, keys) -> Pair:
    """The (product, location) a corrected line refers to: its location, or the only place the product is at."""
    if x.location_id is not None:
        if (x.product_id, x.location_id) not in keys:
            raise error(422, "A corrected product is not part of this report at that place", "unknown_product", product_ids=[x.product_id])
        return x.product_id, x.location_id
    found = [k for k in keys if k[0] == x.product_id]
    if not found:
        raise error(422, "A corrected product is not part of this report", "unknown_product", product_ids=[x.product_id])
    if len(found) > 1:
        raise error(422, "The product is used at the bar and at the kitchen; say which place", "location_required", product_ids=[x.product_id])
    return found[0]


def _not_ignored(pair: Pair, usage: Usage) -> Pair:
    if pair in usage.ignored_pairs():
        raise error(422, "This product is at an ignored place: it is not written off, so its quantity cannot be corrected",
                    "ignored_place", product_ids=[pair[0]])
    return pair


def _wo_lines(products: dict[int, Product], qty: dict[Pair, Decimal]) -> list[WriteOffLineIn]:
    return [WriteOffLineIn(product_id=pid, qty=q, qty_unit=base_qty_unit(products[pid]), location_id=loc)
            for (pid, loc), q in sorted(qty.items())]


# ---------------------------------------------------------------------- post
def post(db: Session, user: User, import_id: uuid.UUID, body: PostIn) -> SalesImport:
    """Write off the usage at the bar and the kitchen of the report's site. Pairs already counted by a completed
    inventory after the sales are skipped and marked as covered; the rest is one write-off document. Nothing left
    -> status 'covered', no document."""
    imp = _lock(db, import_id)  # two clicks: the second waits here and then sees the first one's result
    if imp.status in DONE and imp.post_request_id == body.document_id:
        return imp  # retry of the same request
    if imp.status != SalesImportStatus.draft:
        raise error(409, f"This report is already {imp.status.value}", "not_draft", status=imp.status.value)
    site = db.get(Site, imp.site_id)
    if site is None or not site.is_active:
        raise error(422, "The report's site is inactive", "inactive_site", site_id=imp.site_id)
    if db.get(StockDocument, body.document_id) is not None:
        raise error(409, "A different document with this id already exists", "id_conflict")

    usage = compute_usage(db, imp)
    if missing := usage.missing_places():
        raise error(422, f"The site has no active {' or '.join(missing)}; add one under Locations", "no_place", kinds=missing)
    usage.ignore(body.ignore)
    if usage.unmapped and not body.acknowledge_unmapped:
        raise error(422, "Some sold items have no norm; set their norms or confirm writing off without them", "unmapped_items",
                    items=[{"code": line.pos_code, "name": line.pos_name, "qty": str(line.qty)} for line in usage.unmapped])
    totals = usage.totals()
    # everything is at ignored places: the day is closed without a write-off (owner, reply 299)
    all_ignored = not totals and bool(usage.ignored_pairs())
    if not totals and not all_ignored:
        raise error(422, "Nothing to write off: no sold item has a norm", "nothing_to_write_off")
    # Quantities corrected in the report: the difference is kept as a "manual correction" part of the breakdown.
    priced = any(x.unit_price is not None for x in body.lines)
    if priced and not has_perm(user.role, Perm.manage_catalog):  # prices are an admin function (reply 41, P1)
        raise error(403, "Only an administrator can change the cost of a write-off", "price_not_allowed")
    rate = posting.usd_rate(db) if body.price_currency == "USD" and priced else None
    price_in: dict[int, Decimal] = {}
    for x in body.lines:
        pid, loc = _not_ignored(_pair_of(x, set(totals) | usage.ignored_pairs()), usage)
        delta = (x.qty_base - totals[(pid, loc)]).quantize(QTY_QUANT)
        if delta != 0:
            usage.parts.append(Part("", "Manual correction", Decimal(0), pid, Decimal(0), delta, location_id=loc))
        if x.unit_price is not None:
            price_in[pid] = posting.to_won(x.unit_price, rate)
    totals = usage.totals()
    if not totals and not all_ignored:
        raise error(422, "Nothing to write off: every quantity is zero", "nothing_to_write_off")

    moment = day_start(db, imp.sales_date)
    # Same lock order as every posting (products FOR SHARE, then balances), so the coverage decided here cannot
    # change before the write-off: completing an inventory needs these balance locks too. Nothing to lock when
    # everything is ignored.
    products = posting._lock_products(db, {pid for pid, _ in totals}) if totals else {}
    if totals:
        posting._lock_balances(db, sorted(totals))
    covered = covered_at_places(db, moment, totals) if totals else {}
    remaining = {k: qty for k, qty in totals.items() if k not in covered}
    costs = {pid: (price_in[pid] / products[pid].unit_size).quantize(posting.COST_QUANT) if pid in price_in else posting.current_cost(products[pid])
             for pid in products}

    doc = None
    if remaining:
        wo = WriteOffIn(
            id=body.document_id,
            doc_date=moment,
            comment=f"POS sales {imp.sales_date.isoformat()}, {site.name}" + (f", file {imp.file_name}" if imp.file_name else ""),
            reason=WriteOffReason.sales,
            allow_negative=body.allow_negative,
            lines=_wo_lines(products, remaining),
        )
        # The remaining pairs are not covered (checked above under the same locks), which is exactly what the
        # usual backdate check looks for: nothing more to check.
        doc = posting.post_write_off(db, user, wo, posting.request_hash("sales_write_off", wo), pre_check=lambda _pairs: None,
                                     cost_overrides={pid: costs[pid] for pid, _ in remaining}, sales_import_id=imp.id)

    for p in usage.parts:
        p.unit_cost_base = costs.get(p.product_id)
        if (p.product_id, p.location_id) in covered:
            p.covered_inventory_id, p.covered_at = covered[(p.product_id, p.location_id)]
    imp.status = (SalesImportStatus.posted if doc else SalesImportStatus.covered if covered else SalesImportStatus.ignored)
    imp.write_off_id = doc.id if doc else None
    imp.covered_inventory_id = min((c[0] for c in covered.values()), default=None)
    imp.post_request_id = body.document_id
    if body.prepared_by is not None:
        imp.prepared_by = body.prepared_by or None
    imp.closed_by, imp.closed_at = user.id, posting.db_now(db)
    _snapshot(imp, usage)
    db.flush()
    return imp


def _written_off(db: Session, imp: SalesImport) -> dict[Pair, Decimal]:
    if imp.write_off_id is None:
        return {}
    rows = db.execute(select(StockDocumentLine.product_id, StockDocumentLine.location_from_id, StockDocumentLine.qty_base)
                      .where(StockDocumentLine.document_id == imp.write_off_id))
    return {(pid, loc): Decimal(q) for pid, loc, q in rows}


def _rewrite(db: Session, user: User, imp: SalesImport, old: dict[Pair, Decimal], target: dict[Pair, Decimal],
             price_in: dict[int, Decimal], old_cost: dict[int, Decimal], reversal_id: uuid.UUID, document_id: uuid.UUID | None,
             allow_negative: bool, comment: str):
    """Replace the day's write-off `old` by `target` (empty: void) in one transaction (replies 48 and 50):
    1. reverse the old write-off (the absorption check is skipped: counted pairs are compensated in step 2);
    2. compensate every (product, location) an inventory counted after the sales by (target - old) at the earliest
       affected count, so each count still sees exactly what it saw and the stock after it stays as counted;
    3. post the new write-off at the start of the day (none for a void).
    Shared by correct() and void() so they cannot drift apart. Returns (new write-off or None, covered, costs)."""
    moment = day_start(db, imp.sales_date)
    involved = set(target) | set(old)
    pids = {pid for pid, _ in involved}
    # lock order as everywhere: products FOR SHARE, then balances; coverage is decided under these locks
    products = posting._lock_products_any(db, pids) if not target else posting._lock_products(db, pids)
    if involved:  # nothing at all: a covered report whose places are all ignored now
        posting._lock_balances(db, sorted(involved))
    covered = covered_at_places(db, moment, involved) if involved else {}
    costs = {
        pid: (price_in[pid] / products[pid].unit_size).quantize(posting.COST_QUANT) if pid in price_in
        else old_cost[pid] if pid in old_cost else posting.current_cost(products[pid])
        for pid in pids
    }
    comp = {k: (target.get(k, Decimal(0)) - old.get(k, Decimal(0))).quantize(QTY_QUANT) for k in involved if k in covered}
    comp = {k: d for k, d in comp.items() if d != 0}

    if imp.write_off_id is not None:  # a covered report has no write-off to reverse (reply 292, P2)
        rev = ReverseIn(id=reversal_id, comment=comment)
        posting.reverse(db, user, imp.write_off_id, rev, posting.request_hash("reversal", ReverseKey(original=imp.write_off_id, body=rev)),
                        check_absorbed=False, from_sales_report=True, sales_import_id=imp.id)
    if comp:  # before the new write-off, so the running balance never dips falsely
        at = min(covered[k][1] for k in comp)
        inv_ids = sorted({covered[k][0] for k in comp})
        doc = StockDocument(
            id=uuid.uuid5(document_id or reversal_id, "compensation"),
            type=DocType.inventory_adjustment,
            doc_date=at,
            comment=f"{comment} after inventory " + ", ".join(f"#{i}" for i in inv_ids) + ": the counted stock stays as counted",
            created_by=user.id,
            allow_negative=False,
            sales_import_id=imp.id,
        )
        doc.lines = [
            StockDocumentLine(line_no=i, product_id=pid, location_from_id=None if d > 0 else loc, location_to_id=loc if d > 0 else None,
                              qty_base=d, unit_cost_base=costs[pid])
            for i, ((pid, loc), d) in enumerate(sorted(comp.items()), 1)
        ]
        posting._post(db, user, doc, [posting.Delta(pid, loc, d, costs[pid]) for (pid, loc), d in sorted(comp.items())], check_negative=False)
    new = None
    if target:
        wo = WriteOffIn(
            id=document_id,
            doc_date=moment,
            comment=f"POS sales {imp.sales_date.isoformat()} (corrected)" + (f", file {imp.file_name}" if imp.file_name else ""),
            reason=WriteOffReason.sales,
            allow_negative=allow_negative,
            lines=_wo_lines(products, target),
        )
        new = posting.post_write_off(db, user, wo, posting.request_hash("sales_write_off", wo), pre_check=lambda _pairs: None,
                                     cost_overrides={pid: costs[pid] for pid, _ in target}, sales_import_id=imp.id)
    return new, covered, costs


def correct(db: Session, user: User, import_id: uuid.UUID, body: CorrectIn) -> SalesImport:
    """Edit a written-off report in place: its write-off is reversed and a new one posted with the corrected
    quantities and prices, on the same date and places (owner, 2026-11-25).

    A product that an inventory counted after the sales can be corrected too (owner, reply 48): the count is the
    truth about the stock at that moment, so the stock after it must not change. The difference d = new - old of
    such a (product, location) is written off at the start of the day as usual and returned by a compensating
    adjustment dated at the count (the earliest affected count, which is not later than any of them): the stock
    changes only between the sales and the count, and the count's shortage shrinks by d.
    """
    imp = _lock(db, import_id)
    if imp.status in DONE and imp.post_request_id == body.document_id:
        return imp  # retry of the same request
    usage = compute_usage(db, imp)  # the frozen snapshot, earlier corrections and costs included
    was_ignored = usage.ignored_pairs()
    # A report whose written-off part is all covered by counts is 'covered', one with every place ignored 'ignored';
    # with an ignored place either can still be corrected, to write that place off later (reply 292, P2; reply 299).
    if not (imp.status == SalesImportStatus.posted
            or (imp.status in (SalesImportStatus.covered, SalesImportStatus.ignored) and was_ignored)):
        raise error(409, f"Only a written-off report can be corrected (this one is {imp.status.value})", "not_posted",
                    status=imp.status.value)
    if db.get(StockDocument, body.document_id) is not None:
        raise error(409, "A different document with this id already exists", "id_conflict")
    if body.prepared_by is not None:
        imp.prepared_by = body.prepared_by or None
    if body.ignore is not None:
        usage.ignore(body.ignore)  # the full new set (reply 292, P3)
    now_ignored = usage.ignored_pairs()
    if not body.lines and now_ignored == was_ignored:
        db.flush()
        return imp  # only the signature changed: no reversal for that

    current = usage.totals()
    keys = {(p.product_id, p.location_id) for p in usage.parts}
    old_cost = {p.product_id: p.unit_cost_base for p in usage.parts if p.unit_cost_base is not None}
    old = _written_off(db, imp)
    # what the new write-off holds: as before, without the places ignored now, with the ones no longer ignored
    target = {k: q for k, q in old.items() if k not in now_ignored}
    for k in was_ignored - now_ignored:
        if k in current:
            target[k] = current[k]
    priced = any(x.unit_price is not None for x in body.lines)
    # staff may correct quantities of a written-off day (reply 112), prices stay with admin/manager as in post()
    if priced and not has_perm(user.role, Perm.manage_catalog):
        raise error(403, "Only an administrator can change the cost of a write-off", "price_not_allowed")
    rate = posting.usd_rate(db) if body.price_currency == "USD" and priced else None
    price_in: dict[int, Decimal] = {}
    for x in body.lines:
        pid, loc = _not_ignored(_pair_of(x, keys), usage)
        delta = (x.qty_base - current.get((pid, loc), Decimal(0))).quantize(QTY_QUANT)
        if delta != 0:
            usage.parts.append(Part("", "Manual correction", Decimal(0), pid, Decimal(0), delta, location_id=loc))
        target[(pid, loc)] = x.qty_base.quantize(QTY_QUANT)
        if x.unit_price is not None:
            price_in[pid] = posting.to_won(x.unit_price, rate)
    target = {k: q for k, q in target.items() if q > 0}
    # every place ignored now: the day stays closed without a write-off, as posting it so would (reply 302, P4)
    all_ignored = not current and bool(now_ignored)
    if not target and not all_ignored:
        raise error(422, "Nothing would be written off; to cancel the whole day use Void, or leave out fewer places",
                    "nothing_to_write_off")

    new, covered, costs = _rewrite(db, user, imp, old, target, price_in, old_cost, body.reversal_id, body.document_id,
                                   body.allow_negative, f"Correction of POS sales {imp.sales_date.isoformat()}")
    target_pids = {pid for pid, _ in target}
    for p in usage.parts:
        if p.product_id in target_pids:
            p.unit_cost_base = costs[p.product_id]
        if (p.product_id, p.location_id) in covered and not p.ignored:  # an ignored place is not written off at all
            p.covered_inventory_id, p.covered_at = covered[(p.product_id, p.location_id)]
    # a covered / ignored report that now writes off an ignored place is 'posted'; one left with nothing 'ignored'
    imp.status = SalesImportStatus.posted if new else SalesImportStatus.ignored
    imp.write_off_id = new.id if new else None
    if new is None:
        imp.covered_inventory_id = None
    imp.post_request_id = body.document_id
    imp.closed_by, imp.closed_at = user.id, posting.db_now(db)
    _snapshot(imp, usage)
    db.flush()
    return imp


def set_prepared_by(db: Session, user: User, import_id: uuid.UUID, prepared_by: str | None) -> SalesImport:
    """Sign a report without touching the stock: drafts by whoever may post, closed reports by an admin."""
    imp = _lock(db, import_id)
    if imp.status != SalesImportStatus.draft and not has_perm(user.role, Perm.reverse_document):
        raise error(403, "Only an administrator can change the signature of a closed report", "forbidden")
    imp.prepared_by = prepared_by or None
    db.flush()
    return imp


def void(db: Session, user: User, import_id: uuid.UUID, body: VoidIn) -> SalesImport:
    """Cancel the day. A written-off day is rewritten to nothing: its write-off is reversed and the products an
    inventory counted after the sales are compensated, so the counts stay true (reply 50)."""
    imp = _lock(db, import_id)
    if imp.status == SalesImportStatus.voided:
        return imp
    if imp.status == SalesImportStatus.posted:
        usage = compute_usage(db, imp)
        old_cost = {p.product_id: p.unit_cost_base for p in usage.parts if p.unit_cost_base is not None}
        _rewrite(db, user, imp, _written_off(db, imp), {}, {}, old_cost, body.reversal_id, None, False,
                 f"Void of POS sales {imp.sales_date.isoformat()}")
    imp.status = SalesImportStatus.voided
    imp.closed_by, imp.closed_at = user.id, posting.db_now(db)
    db.flush()
    return imp


def discard(db: Session, import_id: uuid.UUID) -> None:
    imp = _lock(db, import_id)
    if imp.status != SalesImportStatus.draft:
        raise error(409, "Only an unposted report can be deleted", "not_draft", status=imp.status.value)
    db.execute(delete(SalesImport).where(SalesImport.id == imp.id))
    db.flush()


# ----------------------------------------------------------------- set stock
def set_stock(db: Session, user: User, import_id: uuid.UUID, body: SetStockIn) -> StockDocument | None:
    """Set the stock of a product at the bar or the kitchen of the report's site as it was at the START of the
    report's business day (owner, reply 289): the moment its sales are written off, so they come off what is entered
    and nothing is counted twice (reply 292). An inventory adjustment of the difference, dated at that moment, shows
    it in the movement journal. Returns None when the stock already was that.

    The stock at that moment is the current balance minus every movement of the pair dated at or after it (the day's
    own write-off is dated exactly then), read under the balance lock (reply 292, P4). A pair a completed inventory
    counted at or after that moment is refused: the count is the truth about it. The stock never goes below zero
    (owner, reply 96; P5)."""
    imp = db.get(SalesImport, import_id)
    if imp is None:
        raise error(404, "Sales import not found", "not_found")
    req_hash = posting.request_hash(f"sales_set_stock:{import_id}", body)
    if (existing := posting.find_existing(db, body.id, req_hash)) is not None:
        return existing  # retry of the same request
    if imp.status == SalesImportStatus.voided:
        raise error(409, "This report is voided", "voided")
    site = db.get(Site, imp.site_id)
    places = site_places(db, imp.site_id)
    if body.location_id not in places.values():
        raise error(422, "Choose the bar or the kitchen of the report's site", "not_a_place", location_id=body.location_id)
    p = posting._lock_products(db, [body.product_id])[body.product_id]
    try:
        target = to_base_for(body.qty, body.qty_unit or p.unit, p).quantize(QTY_QUANT)
    except UnitError as e:
        raise error(422, str(e), "bad_unit", product_id=p.id) from None
    if target > posting.MAX_LINE_QTY_BASE:
        raise error(422, "The quantity is too large", "qty_too_large", product_id=p.id)

    moment = day_start(db, imp.sales_date)
    pair = (p.id, body.location_id)
    balance = posting._lock_balances(db, [pair])[pair]
    if (hit := covered_pairs(db, moment, body.location_id, [p.id])):
        raise error(409, f"'{p.name}' was counted on {hit[p.id][1].isoformat()}, after the start of this day: the count is its stock",
                    "counted_after", product_id=p.id, inventory_id=hit[p.id][0])
    # An earlier "set stock" of this day is dated at the same moment and is part of what was there (not linked to the
    # report: its author is whoever set it); everything else at or after the moment came later.
    earlier_set = and_(StockMovement.doc_date == moment, StockDocument.type == DocType.inventory_adjustment,
                       StockDocument.sales_import_id.is_(None))
    later = db.scalar(select(func.coalesce(func.sum(StockMovement.delta_base), 0))
                      .join(StockDocument, StockDocument.id == StockMovement.document_id)
                      .where(StockMovement.product_id == p.id, StockMovement.location_id == body.location_id,
                             StockMovement.doc_date >= moment, ~earlier_set))
    was = (balance.qty_base - later).quantize(QTY_QUANT)
    delta = (target - was).quantize(QTY_QUANT)
    if delta == 0:
        return None
    cost = posting.current_cost(p)
    doc = StockDocument(
        id=body.id,
        type=DocType.inventory_adjustment,
        doc_date=moment,
        comment=f"Stock set from POS report {imp.sales_date.isoformat()}, {site.name}: {was.normalize():f} -> {target.normalize():f} "
                f"{base_qty_unit(p).value} at the start of the day",
        created_by=user.id,
        request_hash=req_hash,
        allow_negative=False,
    )
    doc.lines = [StockDocumentLine(line_no=1, product_id=p.id, location_from_id=body.location_id if delta < 0 else None,
                                   location_to_id=body.location_id if delta > 0 else None, qty_base=delta, unit_cost_base=cost)]
    return posting._post(db, user, doc, [posting.Delta(p.id, body.location_id, delta, cost)], check_negative=True)


# -------------------------------------------------------------- pending days
def pending_days(db: Session, location_id: int) -> tuple[date | None, list[date], int]:
    """Business days since the last report of this location's site written off (or covered) that have no such report.

    Shown before completing an inventory: sales of those days are still in the expected quantity, so the count
    would show them as a shortage (reply 32, P3). Places outside the sites and sites that never had a POS report
    written off get no warning."""
    loc = db.get(Location, location_id)
    if loc is None or loc.site_id is None or not db.get(Site, loc.site_id).is_active:  # an archived site waits for nothing
        return None, [], 0
    of_site = (SalesImport.site_id == loc.site_id, SalesImport.status.in_(DONE))
    last = db.scalar(select(func.max(SalesImport.sales_date)).where(*of_site))
    if last is None:
        return None, [], 0
    today = current_business_day(db)
    done = set(db.scalars(select(SalesImport.sales_date).where(*of_site, SalesImport.sales_date > last)))
    days = [last + timedelta(days=i) for i in range(1, (today - last).days + 1)]
    days = [d for d in days if d not in done]
    return last, days[:PENDING_LIMIT], max(0, len(days) - PENDING_LIMIT)
