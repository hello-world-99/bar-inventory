"""Daily shopping checklist (owner, agent-room replies 355-358). See app/models/shopping.py.

Each site has its own stores, items and marks (reply 358, variant (b)); every view takes the site.

Rules agreed with the reviewer (reply 357):
  P1  the day is the business day of the settings (sales.current_business_day): marks for a later day are refused;
  P2  a mark and "bought" never overwrite each other: re-marking "buy" keeps "bought"; "skip" or clearing a bought
      mark is 409, as is "bought" on a mark that is not "buy";
  P3  the first mark of a cell is one INSERT ... ON CONFLICT: two simultaneous first taps do not fail;
  P4  "not bought from earlier days": a "buy" of the last 7 days, not bought, whose item has no later mark up to the
      day shown (a later mark, buy or skip, replaces it). One ticked that day stays in the list until the day ends;
  P5  every kind has V/X; a count item may also say how many are left, with V or with X.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.api.errors import constraint_name, integrity_to_http
from app.models import ShopItem, ShopMark, ShopMarkKind, ShopMarkStatus, ShopStore, Site, User
from app.services import sales
from app.services.posting import error

CARRY_DAYS = 7
MAX_AGE_DAYS = 366
MAX_VARIANTS = 8


# ------------------------------------------------------------------- days
def today(db: Session) -> date:
    return sales.current_business_day(db)


def check_day(db: Session, day: date) -> date:
    t = today(db)
    if day > t:
        raise error(422, "This business day has not started yet", "future_day", today=t.isoformat())
    if day < t - timedelta(days=MAX_AGE_DAYS):
        raise error(422, "This day is too long ago", "too_old")
    return t


def site(db: Session, site_id: int) -> Site:
    s = db.get(Site, site_id)
    if s is None:
        raise error(404, "Unknown site", "unknown_site")
    return s


# ---------------------------------------------------------------- catalog
def stores(db: Session, site_id: int, *, hidden: bool) -> list[tuple[ShopStore, list[ShopItem]]]:
    site(db, site_id)
    q = select(ShopStore).where(ShopStore.site_id == site_id).order_by(ShopStore.sort_order, ShopStore.id)
    iq = (select(ShopItem).join(ShopStore, ShopStore.id == ShopItem.store_id).where(ShopStore.site_id == site_id)
          .order_by(ShopItem.sort_order, ShopItem.id))
    if not hidden:
        q = q.where(ShopStore.is_active)
        iq = iq.where(ShopItem.is_active)
    by_store: dict[int, list[ShopItem]] = {}
    for it in db.scalars(iq):
        by_store.setdefault(it.store_id, []).append(it)
    return [(s, by_store.get(s.id, [])) for s in db.scalars(q)]


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        if constraint_name(e) in ("uq_shop_stores_site_name", "uq_shop_items_store_name"):
            raise error(409, "That name is already taken", "duplicate_name") from None
        raise integrity_to_http(e) from None  # reply 360, M2: any other constraint says which


def _name(name: str, limit: int) -> str:
    n = " ".join(name.split())
    if not n:
        raise error(422, "The name is empty", "empty_name")
    return n[:limit]


def _variants(kind: ShopMarkKind, variants: list[str]) -> list[str]:
    out: list[str] = []
    for v in variants:
        v = v.strip()
        if not v or len(v) > 16:
            raise error(422, "A variant is a short code of 1-16 characters", "bad_variant")
        if v.lower() in (o.lower() for o in out):
            raise error(422, f"Variant {v} is given twice", "bad_variant")
        out.append(v)
    if len(out) > MAX_VARIANTS:
        raise error(422, f"At most {MAX_VARIANTS} variants", "bad_variant")
    if kind == ShopMarkKind.variant and not out:
        raise error(422, "An item with variants needs at least one", "variants_required")
    if kind != ShopMarkKind.variant and out:
        raise error(422, "Only an item of kind 'variant' has variants", "variants_not_allowed")
    return out


def _next_order(db: Session, model, *where) -> int:
    return (db.scalar(select(func.max(model.sort_order)).where(*where)) or 0) + 1


def create_store(db: Session, site_id: int, name: str, note: str) -> ShopStore:
    if not site(db, site_id).is_active:
        raise error(422, "This site is archived", "inactive_site")
    s = ShopStore(site_id=site_id, name=_name(name, 64), note=note.strip(),
                  sort_order=_next_order(db, ShopStore, ShopStore.site_id == site_id), is_active=True)
    db.add(s)
    _commit(db)
    return s


def update_store(db: Session, store_id: int, changes: dict) -> ShopStore:
    s = db.get(ShopStore, store_id)
    if s is None:
        raise error(404, "Unknown store", "not_found")
    if "name" in changes:
        s.name = _name(changes["name"], 64)
    if "note" in changes:
        s.note = changes["note"].strip()
    if "is_active" in changes:
        s.is_active = changes["is_active"]
    _commit(db)
    return s


def create_item(db: Session, store_id: int, name: str, kind: ShopMarkKind, variants: list[str]) -> ShopItem:
    store = db.get(ShopStore, store_id)
    if store is None:
        raise error(422, "Unknown store", "unknown_store")
    if not (store.is_active and site(db, store.site_id).is_active):  # reply 360, M1: it would not be seen
        raise error(422, "This store is hidden or its site archived: show it first", "inactive_store")
    it = ShopItem(store_id=store_id, name=_name(name, 100), mark_kind=kind, variants=_variants(kind, variants),
                  sort_order=_next_order(db, ShopItem, ShopItem.store_id == store_id), is_active=True)
    db.add(it)
    _commit(db)
    return it


def update_item(db: Session, item_id: int, changes: dict) -> ShopItem:
    it = db.get(ShopItem, item_id)
    if it is None:
        raise error(404, "Unknown item", "not_found")
    if "store_id" in changes and changes["store_id"] != it.store_id:
        to = db.get(ShopStore, changes["store_id"])
        if to is None:
            raise error(422, "Unknown store", "unknown_store")
        if to.site_id != db.get(ShopStore, it.store_id).site_id:  # its marks stay in their site's history
            raise error(422, "An item moves only between the stores of its site", "other_site")
        it.store_id = changes["store_id"]
        it.sort_order = _next_order(db, ShopItem, ShopItem.store_id == it.store_id)  # to the end of its new store
    if "name" in changes:
        it.name = _name(changes["name"], 100)
    if "mark_kind" in changes or "variants" in changes:
        kind = changes.get("mark_kind", it.mark_kind)
        default = it.variants if kind == ShopMarkKind.variant else []  # a kind without variants drops them
        it.variants = _variants(kind, changes.get("variants", default))
        it.mark_kind = kind
    if "is_active" in changes:
        it.is_active = changes["is_active"]
    _commit(db)
    return it


def move(db: Session, model, obj_id: int, up: bool) -> None:
    """One place up or down among its siblings (hidden ones included); the order is renumbered 1..n first."""
    obj = db.get(model, obj_id)
    if obj is None:
        raise error(404, "Not found", "not_found")
    q = select(model).order_by(model.sort_order, model.id).with_for_update()
    q = q.where(ShopItem.store_id == obj.store_id) if model is ShopItem else q.where(ShopStore.site_id == obj.site_id)
    rows = list(db.scalars(q))
    i = next(n for n, r in enumerate(rows) if r.id == obj_id)
    j = i - 1 if up else i + 1
    if 0 <= j < len(rows):
        rows[i], rows[j] = rows[j], rows[i]
    for n, r in enumerate(rows, 1):
        r.sort_order = n
    db.commit()


# ------------------------------------------------------------------ marks
def _cell(db: Session, day: date, item_id: int) -> ShopMark | None:
    return db.scalar(select(ShopMark).where(ShopMark.business_date == day, ShopMark.item_id == item_id))


def set_mark(db: Session, user: User, day: date, item_id: int, status: ShopMarkStatus, variants: list[str],
             left_qty: Decimal | None, note: str) -> ShopMark:
    check_day(db, day)
    item = db.get(ShopItem, item_id)
    if item is None:
        raise error(404, "Unknown item", "not_found")
    store = db.get(ShopStore, item.store_id)
    if not (item.is_active and store.is_active and site(db, store.site_id).is_active) and _cell(db, day, item_id) is None:
        raise error(409, "This item is hidden; it cannot be marked again", "hidden_item")

    wanted = {v.lower() for v in variants}
    unknown = wanted - {v.lower() for v in item.variants}
    if unknown:
        raise error(422, f"Unknown variant: {', '.join(sorted(unknown))}", "unknown_variant")
    chosen = [v for v in item.variants if v.lower() in wanted] if status == ShopMarkStatus.buy else []
    if item.mark_kind == ShopMarkKind.variant and status == ShopMarkStatus.buy and not chosen:
        raise error(422, "Choose which one to buy", "variant_required")
    if left_qty is not None and item.mark_kind != ShopMarkKind.count:
        raise error(422, "Only a count item says how many are left", "left_qty_not_allowed")

    values = dict(status=status, variants=chosen, left_qty=left_qty, note=" ".join(note.split())[:200],
                  item_name=item.name, store_name=store.name, marked_by=user.id)
    ins = pg_insert(ShopMark).values(business_date=day, item_id=item_id, **values)
    # P2: "bought" is not in the update, so it survives a re-mark; a bought mark is not turned into "skip" (409)
    stmt = ins.on_conflict_do_update(
        constraint="uq_shop_marks_day_item",
        set_={**{k: getattr(ins.excluded, k) for k in values}, "marked_at": func.now()},
        where=or_(ShopMark.bought_at.is_(None), ins.excluded.status == ShopMarkStatus.buy),
    ).returning(ShopMark.id)
    mark_id = db.scalar(stmt)
    if mark_id is None:
        db.rollback()
        raise error(409, "It is already bought: untick \"bought\" first", "bought")
    db.commit()
    return db.get(ShopMark, mark_id, populate_existing=True)


def clear_mark(db: Session, day: date, item_id: int) -> None:
    check_day(db, day)
    gone = db.scalar(ShopMark.__table__.delete()
                     .where(ShopMark.business_date == day, ShopMark.item_id == item_id, ShopMark.bought_at.is_(None))
                     .returning(ShopMark.id))
    if gone is None and _cell(db, day, item_id) is not None:
        db.rollback()
        raise error(409, "It is already bought: untick \"bought\" first", "bought")
    db.commit()


def set_bought(db: Session, user: User, day: date, item_id: int, bought: bool) -> ShopMark:
    check_day(db, day)
    values = ({"bought_at": func.coalesce(ShopMark.bought_at, func.now()), "bought_by": func.coalesce(ShopMark.bought_by, user.id)}
              if bought else {"bought_at": None, "bought_by": None})
    mark_id = db.scalar(update(ShopMark)
                        .where(ShopMark.business_date == day, ShopMark.item_id == item_id, ShopMark.status == ShopMarkStatus.buy)
                        .values(**values).returning(ShopMark.id))
    if mark_id is None:
        db.rollback()
        raise error(409, "Only an item marked to buy can be bought", "not_to_buy")
    db.commit()
    return db.get(ShopMark, mark_id, populate_existing=True)


# ------------------------------------------------------------------ views
@dataclass
class StoreBlock:
    store: ShopStore
    rows: list[tuple[ShopItem, ShopMark | None]] = field(default_factory=list)


def _blocks(db: Session, pairs: list[tuple[ShopItem, ShopMark | None]]) -> list[StoreBlock]:
    """Group (item, mark) by the item's store, in the order of the paper."""
    store_ids = {it.store_id for it, _ in pairs}
    st = {s.id: s for s in db.scalars(select(ShopStore).where(ShopStore.id.in_(store_ids)))} if store_ids else {}
    pairs = sorted(pairs, key=lambda p: (st[p[0].store_id].sort_order, st[p[0].store_id].id, p[0].sort_order, p[0].id,
                                         p[1].business_date if p[1] else date.min))
    out: dict[int, StoreBlock] = {}
    for it, m in pairs:
        out.setdefault(it.store_id, StoreBlock(st[it.store_id])).rows.append((it, m))
    return list(out.values())


def _of_site(site_id: int):
    return ShopItem.store_id.in_(select(ShopStore.id).where(ShopStore.site_id == site_id))


def checklist(db: Session, site_id: int, day: date) -> list[StoreBlock]:
    """Active items, and hidden ones that have a mark that day (reply 357, N2)."""
    site(db, site_id)
    marks = {m.item_id: m for m in db.scalars(select(ShopMark).join(ShopItem, ShopItem.id == ShopMark.item_id)
                                              .where(ShopMark.business_date == day, _of_site(site_id)))}
    items = db.scalars(select(ShopItem).join(ShopStore, ShopStore.id == ShopItem.store_id).where(
        ShopStore.site_id == site_id, or_(ShopItem.is_active & ShopStore.is_active, ShopItem.id.in_(marks.keys()))))
    return _blocks(db, [(it, marks.get(it.id)) for it in items])


def shopping_list(db: Session, site_id: int, day: date) -> tuple[list[StoreBlock], list[StoreBlock]]:
    """(the day's marks to buy, P4 carried from earlier days), each by store."""
    site(db, site_id)
    now_rows = list(db.execute(select(ShopItem, ShopMark).join(ShopMark, ShopMark.item_id == ShopItem.id)
                               .where(ShopMark.business_date == day, ShopMark.status == ShopMarkStatus.buy,
                                      _of_site(site_id))).tuples())
    later = aliased(ShopMark)
    carried = list(db.execute(
        select(ShopItem, ShopMark).join(ShopMark, ShopMark.item_id == ShopItem.id).where(
            _of_site(site_id),
            ShopMark.status == ShopMarkStatus.buy,
            ShopMark.business_date >= day - timedelta(days=CARRY_DAYS),
            ShopMark.business_date < day,
            or_(ShopMark.bought_at.is_(None),  # or ticked during the day shown
                ShopMark.bought_at.between(sales.day_start(db, day), sales.day_start(db, day + timedelta(days=1)))),
            ~exists().where(later.item_id == ShopMark.item_id, later.business_date > ShopMark.business_date,
                            later.business_date <= day),
        )).tuples())
    return _blocks(db, now_rows), _blocks(db, carried)


def week(db: Session, site_id: int, start: date) -> tuple[list[date], list[StoreBlock], dict[tuple[int, date], ShopMark]]:
    """Seven days from `start` (the UI passes a Monday, like the paper): active items and those marked that week."""
    site(db, site_id)
    days = [start + timedelta(days=n) for n in range(7)]
    marks = {(m.item_id, m.business_date): m for m in db.scalars(
        select(ShopMark).join(ShopItem, ShopItem.id == ShopMark.item_id)
        .where(ShopMark.business_date >= days[0], ShopMark.business_date <= days[-1], _of_site(site_id)))}
    marked = {item_id for item_id, _ in marks}
    items = db.scalars(select(ShopItem).join(ShopStore, ShopStore.id == ShopItem.store_id).where(
        ShopStore.site_id == site_id, or_(ShopItem.is_active & ShopStore.is_active, ShopItem.id.in_(marked))))
    return days, _blocks(db, [(it, None) for it in items]), marks


def user_names(db: Session, ids: set[int]) -> dict[int, str]:
    ids.discard(None)  # type: ignore[arg-type]
    if not ids:
        return {}
    return {u.id: (u.full_name or u.username) for u in db.scalars(select(User).where(User.id.in_(ids)))}
