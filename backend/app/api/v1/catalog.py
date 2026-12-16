"""Categories, sites and their locations, products (requirements 2.2, 2.3; sites: replies 146-152)."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Select, and_, case, delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession, require
from app.api.errors import integrity_to_http
from app.core.permissions import Perm
from app.core.units import BASE_OF, UnitError, resolve_unit_size
from app.services import history as history_service
from app.services import norms
from app.services import usage as usage_service
from app.services.posting import to_won, usd_rate
from app.models import (
    Category,
    DocStatus,
    Inventory,
    InventoryLine,
    InventoryStatus,
    Location,
    LocationKind,
    Product,
    ProductLocationMin,
    SalesImport,
    SalesImportUsage,
    ShopItem,
    ShopMark,
    ShopStore,
    Site,
    StockBalance,
    StockDocument,
    StockDocumentLine,
    StockMovement,
    Unit,
    User,
)
from app.schemas_catalog import (
    CategoryCreate,
    CategoryOut,
    CategoryUpdate,
    LocationBalance,
    LocationCreate,
    LocationMin,
    LocationOut,
    LocationUpdate,
    ProductCreate,
    SiteCreate,
    SiteOut,
    SitePlace,
    SiteUpdate,
    ProductHistory,
    ProductDetail,
    ProductOut,
    ProductPage,
    ProductUpdate,
)

router = APIRouter(tags=["catalog"])
Manager = Annotated[User, Depends(require(Perm.manage_catalog))]
SiteAdmin = Annotated[User, Depends(require(Perm.manage_sites))]
Viewer = Annotated[User, Depends(require(Perm.view))]
ActiveFilter = Literal["active", "inactive", "all"]


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise integrity_to_http(e) from None


def _active_clause(col, active: ActiveFilter):
    return {"active": col.is_(True), "inactive": col.is_(False), "all": True}[active]


# ====================================================================== categories
@router.get("/categories", response_model=list[CategoryOut])
def list_categories(_: Viewer, db: DbSession, active: ActiveFilter = "active") -> list[Category]:
    q = select(Category).where(_active_clause(Category.is_active, active)).order_by(Category.id)
    return list(db.scalars(q))


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(body: CategoryCreate, _: Manager, db: DbSession) -> Category:
    c = Category(name=body.name, is_active=True)
    db.add(c)
    _commit(db)
    return c


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(category_id: int, body: CategoryUpdate, _: Manager, db: DbSession) -> Category:
    c = db.get(Category, category_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Category not found")
    if body.name is not None and body.name != c.name:
        if c.code is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Built-in categories cannot be renamed (they are translated)")
        c.name = body.name
    if body.is_active is not None:
        c.is_active = body.is_active
    _commit(db)
    return c


# ======================================================================= locations
def _location_out(db: Session, locs: list[Location]) -> list[LocationOut]:
    if not locs:
        return []
    ids = [loc.id for loc in locs]
    counts = dict(
        db.execute(
            select(StockBalance.location_id, func.count())
            .where(StockBalance.location_id.in_(ids), StockBalance.qty_base != 0)
            .group_by(StockBalance.location_id)
        ).all()
    )
    active_inv = set(
        db.scalars(
            select(Inventory.location_id).where(
                Inventory.location_id.in_(ids), Inventory.status == InventoryStatus.in_progress
            )
        )
    )
    site_ids = {loc.site_id for loc in locs if loc.site_id is not None}
    sites = dict(db.execute(select(Site.id, Site.name).where(Site.id.in_(site_ids))).all()) if site_ids else {}
    out = []
    for loc in locs:
        o = LocationOut.model_validate(loc)
        o.site_name = sites.get(loc.site_id)
        o.product_count = counts.get(loc.id, 0)
        o.has_active_inventory = loc.id in active_inv
        out.append(o)
    return out


@router.get("/locations", response_model=list[LocationOut])
def list_locations(_: Viewer, db: DbSession, active: ActiveFilter = "active") -> list[LocationOut]:
    q = select(Location).where(_active_clause(Location.is_active, active)).order_by(func.lower(Location.name))
    return _location_out(db, list(db.scalars(q)))


@router.post("/locations", response_model=LocationOut, status_code=status.HTTP_201_CREATED)
def create_location(body: LocationCreate, _: SiteAdmin, db: DbSession) -> LocationOut:
    # a site's bar and kitchen come with the site and stay (owner, reply 162): no more places are added to a site
    if body.site_id is not None or body.kind is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "fixed_places", "message": "A site's bar and kitchen come with the site; no more can be added"})
    loc = Location(name=body.name, description=body.description, is_active=True)
    db.add(loc)
    _commit(db)
    return _location_out(db, [loc])[0]


@router.patch("/locations/{location_id}", response_model=LocationOut)
def update_location(location_id: int, body: LocationUpdate, _: SiteAdmin, db: DbSession) -> LocationOut:
    loc = db.get(Location, location_id, with_for_update=True)
    if loc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")
    # a site's bar and kitchen are fixed (owner, replies 162 and 168): no renaming, no deactivating. Turning one back
    # on is the only change left, the way to repair a place that was deactivated before that rule.
    if loc.site_id is not None and body.model_dump(exclude_unset=True) != {"is_active": True}:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "fixed_places", "message": "A site's bar and kitchen cannot be changed"})
    if loc.site_id is not None and not db.get(Site, loc.site_id).is_active:
        # an archived site's bar and kitchen come back only with the site (Restore, reply 181)
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "site_archived", "message": "This location is archived; restore it instead"})
    if body.is_active is False and loc.is_active:
        busy = db.scalar(
            select(exists().where(Inventory.location_id == loc.id, Inventory.status == InventoryStatus.in_progress))
        )
        if busy:
            raise HTTPException(status.HTTP_409_CONFLICT, "Finish or cancel the inventory in progress first")
    for field in ("name", "description", "is_active"):
        value = getattr(body, field)
        if value is not None:
            setattr(loc, field, value)
    _commit(db)
    return _location_out(db, [loc])[0]


# =========================================================================== sites
def _site_out(db: Session, sites: list[Site]) -> list[SiteOut]:
    places: dict[int, list[SitePlace]] = {}
    rows = db.scalars(select(Location).where(Location.site_id.in_([s.id for s in sites])).order_by(Location.kind, Location.is_active.desc(), Location.id))
    for loc in rows:
        places.setdefault(loc.site_id, []).append(SitePlace.model_validate(loc))
    return [SiteOut(id=s.id, name=s.name, is_active=s.is_active, places=places.get(s.id, [])) for s in sites]


@router.get("/sites", response_model=list[SiteOut])
def list_sites(_: Viewer, db: DbSession, active: ActiveFilter = "active") -> list[SiteOut]:
    return _site_out(db, list(db.scalars(select(Site).where(_active_clause(Site.is_active, active)).order_by(Site.id))))


@router.post("/sites", response_model=SiteOut, status_code=status.HTTP_201_CREATED)
def create_site(body: SiteCreate, _: SiteAdmin, db: DbSession) -> SiteOut:
    """A site comes with its bar and its kitchen (owner, reply 146: separate accounting for each of them)."""
    site = Site(name=body.name, is_active=True)
    db.add(site)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise integrity_to_http(e) from None
    for kind in (LocationKind.bar, LocationKind.kitchen):
        db.add(Location(name=f"{body.name} {kind.value.capitalize()}"[:64], description="", is_active=True, site_id=site.id, kind=kind))
    _commit(db)
    return _site_out(db, [site])[0]


@router.patch("/sites/{site_id}", response_model=SiteOut)
def update_site(site_id: int, body: SiteUpdate, _: SiteAdmin, db: DbSession) -> SiteOut:
    """Renaming a site leaves the names of its places alone; an inactive site takes no new POS reports."""
    site = db.get(Site, site_id, with_for_update=True)
    if site is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Site not found")
    if body.name is not None:
        site.name = body.name
    if body.is_active is False and site.is_active:
        _archive(db, site)  # same checks as the Archive button
    elif body.is_active and not site.is_active:
        _restore(db, site)
    _commit(db)
    return _site_out(db, [site])[0]


def _locked_site(db: Session, site_id: int) -> Site:
    site = db.get(Site, site_id, with_for_update=True)
    if site is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Site not found")
    return site


def _not_last(db: Session, site: Site, action: str) -> None:
    if site.is_active and not db.scalar(select(exists().where(Site.is_active, Site.id != site.id))):
        # without a site the Stock menu is empty and POS reports have nowhere to go (reply 178)
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "last_site", "message": f"{site.name} is the only location; it cannot be {action}"})


def _archive(db: Session, site: Site) -> None:
    """Hide a site with history and its bar and kitchen (owner, reply 180); documents and the journal stay."""
    _not_last(db, site, "archived")
    places = list(db.scalars(select(Location.id).where(Location.site_id == site.id)))
    held = db.scalar(select(func.count()).select_from(StockBalance).where(StockBalance.location_id.in_(places), StockBalance.qty_base != 0)) or 0
    if held:
        # hidden stock would still count in the product's total and its overall minimum, with nowhere to see it
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "site_has_stock", "count": held,
                                                       "message": f"{site.name} still holds stock: move or write off {held} item(s) first"})
    if db.scalar(select(exists().where(Inventory.location_id.in_(places), Inventory.status == InventoryStatus.in_progress))):
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "site_counting", "message": f"A count is in progress at {site.name}; complete or cancel it first"})
    drafts = (select(StockDocumentLine.id).join(StockDocument, StockDocument.id == StockDocumentLine.document_id)
              .where(StockDocument.status == DocStatus.draft,
                     or_(StockDocumentLine.location_from_id.in_(places), StockDocumentLine.location_to_id.in_(places))))
    if db.scalar(select(exists(drafts))):
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "site_drafts", "message": f"{site.name} has draft documents; post or delete them first"})
    site.is_active = False
    for loc in db.scalars(select(Location).where(Location.id.in_(places), Location.is_active)):
        loc.is_active = False


def _restore(db: Session, site: Site) -> None:
    """Bring an archived site back with one bar and one kitchen (the latest of each)."""
    site.is_active = True
    for kind in (LocationKind.bar, LocationKind.kitchen):
        if db.scalar(select(exists().where(Location.site_id == site.id, Location.kind == kind, Location.is_active))):
            continue
        latest = db.scalar(select(Location).where(Location.site_id == site.id, Location.kind == kind).order_by(Location.id.desc()).limit(1))
        if latest is not None:
            latest.is_active = True


@router.post("/sites/{site_id}/archive", response_model=SiteOut)
def archive_site(site_id: int, _: SiteAdmin, db: DbSession) -> SiteOut:
    site = _locked_site(db, site_id)
    if site.is_active:
        _archive(db, site)
        _commit(db)
    return _site_out(db, [site])[0]


@router.post("/sites/{site_id}/restore", response_model=SiteOut)
def restore_site(site_id: int, _: SiteAdmin, db: DbSession) -> SiteOut:
    site = _locked_site(db, site_id)
    if not site.is_active:
        _restore(db, site)
        _commit(db)
    return _site_out(db, [site])[0]


def _site_in_use(db: Session, site_id: int, places: list[int]) -> str | None:
    """What keeps a site from being deleted: anything recorded at it (its history stays readable)."""
    checks = [
        ("stock movements", exists().where(StockMovement.location_id.in_(places))),
        ("documents", exists().where(or_(StockDocumentLine.location_from_id.in_(places), StockDocumentLine.location_to_id.in_(places)))),
        ("counts", exists().where(Inventory.location_id.in_(places))),
        ("POS days", exists().where(or_(SalesImport.site_id == site_id, SalesImport.location_id.in_(places)))),
        ("POS days", exists().where(SalesImportUsage.location_id.in_(places))),
        ("stock", exists().where(StockBalance.location_id.in_(places), StockBalance.qty_base != 0)),
        ("shopping list", exists().where(ShopMark.item_id == ShopItem.id, ShopItem.store_id == ShopStore.id, ShopStore.site_id == site_id)),
    ]
    found = [name for name, cond in checks if db.scalar(select(cond))]
    return ", ".join(dict.fromkeys(found)) or None


@router.delete("/sites/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(site_id: int, _: SiteAdmin, db: DbSession) -> None:
    """Delete a site with its bar and kitchen (owner, reply 177) - only one with nothing recorded at it."""
    site = _locked_site(db, site_id)
    _not_last(db, site, "deleted")
    places = list(db.scalars(select(Location.id).where(Location.site_id == site_id)))
    used = _site_in_use(db, site_id, places)
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "site_in_use", "message": f"{site.name} has history ({used}); it cannot be deleted. Use Archive to hide it"})
    if places:
        db.execute(delete(ProductLocationMin).where(ProductLocationMin.location_id.in_(places)))
        db.execute(delete(StockBalance).where(StockBalance.location_id.in_(places)))  # zero rows only, checked above
        db.execute(delete(Location).where(Location.id.in_(places)))
    # its shopping stores and items without a single mark (checked above) go with it
    stores = select(ShopStore.id).where(ShopStore.site_id == site_id).scalar_subquery()
    db.execute(delete(ShopItem).where(ShopItem.store_id.in_(stores)))
    db.execute(delete(ShopStore).where(ShopStore.site_id == site_id))
    db.delete(site)
    _commit(db)


# ======================================================================== products
_totals = (
    select(StockBalance.product_id, func.sum(StockBalance.qty_base).label("total"))
    .group_by(StockBalance.product_id)
    .subquery()
)
_total = func.coalesce(_totals.c.total, 0)
_value = _total * Product.purchase_price / Product.unit_size
_low_total = and_(Product.min_stock_base > 0, _total <= Product.min_stock_base)
# A per-location minimum (reply 138) at an active location: low when the stock there is at or below it.
_low_at_location = (
    select(ProductLocationMin.product_id)
    .join(Location, Location.id == ProductLocationMin.location_id)
    .where(
        ProductLocationMin.product_id == Product.id,
        Location.is_active,
        func.coalesce(
            select(StockBalance.qty_base)
            .where(StockBalance.product_id == ProductLocationMin.product_id, StockBalance.location_id == ProductLocationMin.location_id)
            .scalar_subquery(),
            0,
        )
        <= ProductLocationMin.min_stock_base,
    )
    .exists()
)
_low = or_(_low_total, _low_at_location)
# Units are frozen once any quantity in base units refers to the product: posted movements,
# draft/posted document lines or inventory lines (changing bottle -> kg would turn stored ml into g).
_locked = or_(
    exists().where(StockMovement.product_id == Product.id),
    exists().where(StockDocumentLine.product_id == Product.id),
    exists().where(InventoryLine.product_id == Product.id),
)

SORTS = {
    "name": func.lower(Product.name),
    "sku": func.lower(Product.sku),
    "category": Category.name,
    "total_qty": _total,
    "stock_value": _value,
    "price": Product.purchase_price,
}


def _product_query() -> Select:
    return (
        select(
            Product,
            _total.label("total_qty_base"),
            _value.label("stock_value"),
            case((_low, True), else_=False).label("is_low_stock"),
            _locked.label("units_locked"),
        )
        .join(Category, Product.category_id == Category.id)
        .outerjoin(_totals, _totals.c.product_id == Product.id)
    )


def _to_out(row, cls=ProductOut):
    p: Product = row[0]
    return cls(
        **{k: getattr(p, k) for k in ProductOut.model_fields if hasattr(p, k) and k not in {"category_code", "category_name"}},
        category_code=p.category.code,
        category_name=p.category.name,
        total_qty_base=Decimal(row.total_qty_base).quantize(Decimal("0.001")),
        # Unrounded (6 dp); money is rounded only for display, per settings.currency_decimals.
        stock_value=Decimal(row.stock_value).quantize(Decimal("0.000001")),
        is_low_stock=row.is_low_stock,
        units_locked=row.units_locked,
    )


@router.get("/products", response_model=ProductPage)
def list_products(
    _: Viewer,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=128)] = None,
    category_id: int | None = None,
    location_id: Annotated[int | None, Query(description="only products with a balance row at this location")] = None,
    active: ActiveFilter = "active",
    low_stock: bool = False,
    sort: Literal["name", "sku", "category", "total_qty", "stock_value", "price"] = "name",
    order: Literal["asc", "desc"] = "asc",
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
    used_days: Annotated[int | None, Query(description="usage over the last 1, 7 or 30 business days")] = None,
    site_id: Annotated[int | None, Query(description="stock and minimums of this site's bar and kitchen (here_*)")] = None,
    place: Annotated[LocationKind | None, Query(description="with site_id: only its bar or its kitchen")] = None,
) -> ProductPage:
    stmt = _product_query().where(_active_clause(Product.is_active, active))
    here: list[int] = []
    if site_id is not None:
        here = list(db.scalars(select(Location.id).where(Location.site_id == site_id, Location.is_active,
                                                         *([Location.kind == place] if place else []))))
        if place is not None:  # bar or kitchen: the products that place keeps (a balance row or a minimum there)
            stmt = stmt.where(or_(
                exists().where(StockBalance.product_id == Product.id, StockBalance.location_id.in_(here)),
                exists().where(ProductLocationMin.product_id == Product.id, ProductLocationMin.location_id.in_(here)),
            ))
    if q:
        term = q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{term}%"
        stmt = stmt.where(
            or_(
                func.lower(Product.name).like(like, escape="\\"),
                func.lower(Product.sku).like(like, escape="\\"),
                Product.barcode == q.strip(),
            )
        )
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    if location_id is not None:
        stmt = stmt.where(
            exists().where(StockBalance.product_id == Product.id, StockBalance.location_id == location_id)
        )
    if low_stock and site_id is None:
        stmt = stmt.where(_low)
    if site_id is not None:
        return _site_page(db, stmt, here, low_stock, used_days)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    key = SORTS[sort]
    stmt = stmt.order_by(key.desc() if order == "desc" else key.asc(), Product.id).limit(limit).offset(offset)
    usage_service.check_period(used_days)
    items = [_to_out(r) for r in db.execute(stmt)]
    if used_days:
        used = usage_service.usage(db, used_days, by_location=False)
        for it in items:
            it.used_base, it.count_loss_base = used.get((it.id,), (Decimal(0), Decimal(0)))
    return ProductPage(items=items, total=total)


def _site_page(db: Session, stmt, here: list[int], low_only: bool, used_days: int | None) -> ProductPage:
    """Products of one site: the shared catalog with the stock and the minimums of the site's places (reply 173)."""
    items = [_to_out(r) for r in db.execute(stmt.order_by(func.lower(Product.name), Product.id))]
    ids = [i.id for i in items]
    stock = {(p, loc): Decimal(q) for p, loc, q in db.execute(
        select(StockBalance.product_id, StockBalance.location_id, StockBalance.qty_base)
        .where(StockBalance.product_id.in_(ids), StockBalance.location_id.in_(here)))}
    mins = {(m.product_id, m.location_id): m.min_stock_base for m in db.scalars(
        select(ProductLocationMin).where(ProductLocationMin.product_id.in_(ids), ProductLocationMin.location_id.in_(here)))}
    for it in items:
        it.here_qty_base = sum((stock.get((it.id, loc), Decimal(0)) for loc in here), Decimal(0))
        set_mins = [mins[(it.id, loc)] for loc in here if (it.id, loc) in mins]
        it.here_min_base = sum(set_mins, Decimal(0)) if set_mins else None
        it.here_low = any(stock.get((it.id, loc), Decimal(0)) <= m for (pid, loc), m in mins.items() if pid == it.id)
    if low_only:
        items = [i for i in items if i.here_low]
    usage_service.check_period(used_days)
    if used_days:
        used = usage_service.usage(db, used_days, by_location=True)
        for it in items:
            it.used_base = sum((used.get((it.id, loc), (Decimal(0), Decimal(0)))[0] for loc in here), Decimal(0))
            it.count_loss_base = sum((used.get((it.id, loc), (Decimal(0), Decimal(0)))[1] for loc in here), Decimal(0))
    return ProductPage(items=items, total=len(items))


def _get_product_row(db: Session, product_id: int):
    row = db.execute(_product_query().where(Product.id == product_id)).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    return row


@router.get("/products/{product_id}/history", response_model=ProductHistory)
def product_history(product_id: int, _: Viewer, db: DbSession, days: int = 30) -> ProductHistory:
    """Stock at the end of each business day (the chart on the product card, reply 98)."""
    history_service.check_period(days)
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    return ProductHistory(product_id=product.id, min_stock_base=product.min_stock_base, **history_service.history(db, product.id, days))


@router.get("/products/{product_id}", response_model=ProductDetail)
def get_product(product_id: int, _: Viewer, db: DbSession) -> ProductDetail:
    out = _to_out(_get_product_row(db, product_id), ProductDetail)
    rows = db.execute(
        select(Location.id, Location.name, Location.is_active, StockBalance.qty_base)
        .join(StockBalance, StockBalance.location_id == Location.id)
        .where(StockBalance.product_id == product_id)
        .order_by(func.lower(Location.name))
    )
    out.balances = [
        LocationBalance(location_id=i, location_name=n, location_active=a, qty_base=qty) for i, n, a, qty in rows
    ]
    out.location_mins = [
        LocationMin(location_id=i, min_stock_base=m)
        for i, m in db.execute(
            select(ProductLocationMin.location_id, ProductLocationMin.min_stock_base).where(ProductLocationMin.product_id == product_id)
            .order_by(ProductLocationMin.location_id)
        )
    ]
    return out


def _set_location_mins(db: Session, p: Product, mins: list[LocationMin]) -> None:
    """Replace the product's per-location minimums; a location must be active unless it already had one."""
    ids = [m.location_id for m in mins]
    if len(set(ids)) != len(ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "One minimum per location")
    current = {m.location_id: m for m in p.location_mins}
    active = set(db.scalars(select(Location.id).where(Location.id.in_(ids), Location.is_active))) if ids else set()
    bad = [i for i in ids if i not in active and i not in current]
    if bad:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown or inactive location")
    for loc_id, row in list(current.items()):
        if loc_id not in ids:
            p.location_mins.remove(row)
    for m in mins:
        if m.location_id in current:
            current[m.location_id].min_stock_base = m.min_stock_base
        else:
            p.location_mins.append(ProductLocationMin(location_id=m.location_id, min_stock_base=m.min_stock_base))


def _check_category(db: Session, category_id: int) -> None:
    c = db.get(Category, category_id)
    if c is None or not c.is_active:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Category not found or inactive")


KITCHEN_CATEGORIES = ("kitchen", "food_ingredients")


def kind_by_category(db: Session, category_id: int) -> LocationKind:
    """The default place of a new product (0019): kitchen categories -> the kitchen, everything else -> the bar."""
    c = db.get(Category, category_id)
    return LocationKind.kitchen if c is not None and c.code in KITCHEN_CATEGORIES else LocationKind.bar


def _check_weights(full, empty) -> None:
    if full is not None and empty is not None and full <= empty:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Full bottle weight must exceed empty weight")


def _check_piece_weight(unit: Unit, piece_weight) -> None:
    if piece_weight is not None and unit != Unit.wedge:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The weight of a wedge is only for products counted in wedges")


@router.post("/products", response_model=ProductDetail, status_code=status.HTTP_201_CREATED)
def create_product(body: ProductCreate, user: Manager, db: DbSession) -> ProductDetail:
    _check_category(db, body.category_id)
    _check_weights(body.full_weight_g, body.empty_weight_g)
    _check_piece_weight(body.unit, body.piece_weight_g)
    try:
        size = resolve_unit_size(body.unit, body.unit_size)
    except UnitError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
    price = to_won(body.purchase_price, usd_rate(db) if body.price_currency == "USD" else None)
    p = Product(
        name=body.name,
        sku=body.sku,
        category_id=body.category_id,
        unit=body.unit,
        base_unit=BASE_OF[body.unit],
        unit_size=size,
        purchase_price=price,
        price_updated_at=func.now() if price else None,
        min_stock_base=body.min_stock_base,
        barcode=body.barcode,
        full_weight_g=body.full_weight_g,
        empty_weight_g=body.empty_weight_g,
        piece_weight_g=body.piece_weight_g,
        place_kind=body.place_kind or kind_by_category(db, body.category_id),
        is_active=True,
    )
    db.add(p)
    _set_location_mins(db, p, body.location_mins)
    _commit(db)
    return get_product(p.id, user, db)


@router.patch("/products/{product_id}", response_model=ProductDetail)
def update_product(product_id: int, body: ProductUpdate, user: Manager, db: DbSession) -> ProductDetail:
    p = db.get(Product, product_id, with_for_update=True)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    sent = body.model_fields_set

    if "unit" in sent or "unit_size" in sent:
        new_unit = body.unit or p.unit
        if body.unit is None and "unit" in sent:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unit cannot be null")
        size_in = body.unit_size if "unit_size" in sent else (p.unit_size if new_unit == p.unit else None)
        try:
            new_size = resolve_unit_size(new_unit, size_in)
        except UnitError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
        if new_unit != p.unit or new_size != p.unit_size:
            if db.scalar(select(_locked).where(Product.id == p.id)):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Units cannot change once the product is used in documents or counts; "
                    "create a new product and deactivate this one",
                )
            if BASE_OF[new_unit] != p.base_unit and norms.products_in_norms(db, p.id):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "The product is in a POS norm or a premix, which are in its current unit; remove it there first",
                )
            p.unit, p.base_unit, p.unit_size = new_unit, BASE_OF[new_unit], new_size
            if new_unit != Unit.wedge:
                p.piece_weight_g = None

    for field in ("name", "sku", "min_stock_base"):
        if field in sent:
            value = getattr(body, field)
            if value is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{field} cannot be null")
            setattr(p, field, value)
    if "category_id" in sent:
        if body.category_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "category_id cannot be null")
        if body.category_id != p.category_id:
            _check_category(db, body.category_id)
        p.category_id = body.category_id
    price = None
    if "purchase_price" in sent and body.purchase_price is not None:
        price = to_won(body.purchase_price, usd_rate(db) if body.price_currency == "USD" else None)
    if price is not None and price != p.purchase_price:
        p.purchase_price = price
        p.price_updated_at = func.now()  # a manual price wins over receipts dated earlier
    if "place_kind" in sent and body.place_kind is not None and body.place_kind != p.place_kind:
        held = db.scalar(
            select(func.count()).select_from(StockBalance).join(Location, Location.id == StockBalance.location_id)
            .where(StockBalance.product_id == p.id, Location.kind == p.place_kind, StockBalance.qty_base != 0)
        )
        if held:  # it would lie in a place of the other kind (reply 239)
            raise HTTPException(status.HTTP_409_CONFLICT, {"code": "place_has_stock", "message":
                                f"{p.name} is still in stock at the {p.place_kind.value}; count it to zero there first"})
        p.place_kind = body.place_kind
    for field in ("barcode", "full_weight_g", "empty_weight_g", "piece_weight_g"):  # nullable: explicit null clears
        if field in sent:
            setattr(p, field, getattr(body, field))
    _check_piece_weight(p.unit, p.piece_weight_g)  # editable at any time: the base stays wedges
    if "location_mins" in sent and body.location_mins is not None:
        _set_location_mins(db, p, body.location_mins)
    if "is_active" in sent and body.is_active is not None:
        p.is_active = body.is_active
    _check_weights(p.full_weight_g, p.empty_weight_g)
    _commit(db)
    db.expire_all()
    return get_product(p.id, user, db)
