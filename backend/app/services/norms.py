"""POS norms from their lines (agent-room replies 123-125).

A norm is defined by lines: `amount` measures of a product or a premix, e.g. "Coke x 1 Cinder glass", "Long tea
mix x 2 oz", "Lemon x 1" (no measure: base units of the ingredient; premixes are in ml). The components
(product, qty_base) that compute_usage, posting and corrections read are RECALCULATED from the lines:

  * when the norm is saved, and when a measure or a premix it uses changes - in the same transaction, so a draft
    report shows the new usage at once while written-off days keep their frozen snapshot;
  * every recalculation takes one transaction-level advisory lock first (norm saves, measure and premix edits are
    rare admin actions): they never interleave or deadlock. Posting does not take it - it reads the components of
    all items in one statement, which sees either the old or the new set of every item, never a mix;
  * a norm can never quietly lose usage: a measure without an amount or an empty premix is refused when saving
    the norm (422), and clearing a measure or emptying a premix that a norm uses is refused (409);
  * units must match: a measure in ml only for products kept in ml, in g only for g; premix parts are ml products.

Rounding: each line is rounded to 0.001 of the base unit (0.75 oz = 22.5 ml, a third of a premix), and the parts of
a premix may differ from its volume by 0.001. That is accepted, not "fixed".
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.units import QTY_QUANT
from app.models import Measure, NormLine, PosItem, PosItemComponent, Premix, PremixPart, Product
from app.models.catalog import BaseUnit
from app.services.posting import error

LOCK_KEY = 7_122_125  # pg_advisory_xact_lock key of norm recalculations (replies 122-125)


def lock(db: Session) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})


@dataclass
class Line:
    product_id: int | None
    premix_id: int | None
    amount: Decimal
    measure_id: int | None


class Refs:
    """Measures, premixes (with parts) and products a set of lines refers to, loaded once."""

    def __init__(self, db: Session, lines: list[Line]):
        self.measures = {m.id: m for m in db.scalars(select(Measure).where(Measure.id.in_({x.measure_id for x in lines} - {None})))}
        self.premixes = {
            p.id: p for p in db.scalars(select(Premix).options(selectinload(Premix.parts)).where(Premix.id.in_({x.premix_id for x in lines} - {None})))
        }
        ids = {x.product_id for x in lines} | {pp.product_id for p in self.premixes.values() for pp in p.parts}
        self.products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids - {None})))}


def _ingredient_name(line: Line, refs: Refs) -> str:
    if line.product_id is not None:
        p = refs.products.get(line.product_id)
        return p.name if p else f"product #{line.product_id}"
    m = refs.premixes.get(line.premix_id)
    return m.name if m else f"premix #{line.premix_id}"


def expand(lines: list[Line], refs: Refs) -> dict[int, Decimal]:
    """product_id -> qty_base per sold unit. Raises 422 for anything that cannot be computed."""
    out: dict[int, Decimal] = defaultdict(Decimal)
    for line in lines:
        name = _ingredient_name(line, refs)
        if line.amount <= 0:
            raise error(422, f"The amount of '{name}' must be positive", "zero_qty")
        if line.product_id is not None:
            p = refs.products.get(line.product_id)
            if p is None or not p.is_active:
                raise error(422, "Unknown or inactive product(s)", "inactive_product", product_ids=[line.product_id])
            base = p.base_unit
        else:
            mix = refs.premixes.get(line.premix_id)
            if mix is None:
                raise error(422, "Unknown premix", "unknown_premix", premix_id=line.premix_id)
            if not mix.parts:
                raise error(422, f"The premix '{mix.name}' has no parts yet: choose its bottles first", "premix_empty", premix_id=mix.id)
            base = BaseUnit.ml
        if line.measure_id is None:
            qty = line.amount  # base units of the ingredient (ml for a premix)
        else:
            m = refs.measures.get(line.measure_id)
            if m is None:
                raise error(422, "Unknown measure", "unknown_measure", measure_id=line.measure_id)
            if m.amount is None:
                raise error(422, f"Enter how much one '{m.name}' is first", "measure_unknown", measure_id=m.id)
            if m.base_unit != base:
                raise error(422, f"'{m.name}' is in {m.base_unit.value}, '{name}' is kept in {base.value}", "unit_mismatch", measure_id=m.id)
            qty = line.amount * m.amount
        if line.product_id is not None:
            out[line.product_id] += qty.quantize(QTY_QUANT)
            continue
        total = sum((pp.weight for pp in mix.parts), Decimal(0))
        for pp in mix.parts:
            part = refs.products[pp.product_id]
            if part.base_unit != BaseUnit.ml or not part.is_active:
                raise error(422, f"'{part.name}' in the premix '{mix.name}' must be an active product kept in ml", "unit_mismatch",
                            product_id=part.id)
            out[pp.product_id] += (qty * pp.weight / total).quantize(QTY_QUANT)
    zero = [refs.products[i].name for i, q in out.items() if q <= 0]
    if zero:
        raise error(422, f"The quantity of '{zero[0]}' rounds to zero", "zero_qty")
    return dict(out)


def _lines_of(item: PosItem) -> list[Line]:
    return [Line(x.product_id, x.premix_id, x.amount, x.measure_id) for x in item.lines]


def save_lines(db: Session, item: PosItem, lines: list[Line]) -> None:
    """Replace the lines of a locked item and recalculate its components. The caller holds `lock`."""
    totals = expand(lines, Refs(db, lines)) if lines else {}
    item.lines = []
    item.components = []
    db.flush()  # delete the old rows first: a product kept in the norm reuses the same primary key
    item.lines = [NormLine(line_no=i, product_id=x.product_id, premix_id=x.premix_id, amount=x.amount, measure_id=x.measure_id)
                  for i, x in enumerate(lines, 1)]
    item.components = [PosItemComponent(product_id=pid, qty_base=q) for pid, q in sorted(totals.items())]
    item.updated_at = func.now()
    db.flush()


def users(db: Session, measure_id: int | None = None, premix_id: int | None = None, lock_rows: bool = False) -> list[PosItem]:
    """POS items whose norm uses the measure or the premix, in id order (the lock order)."""
    cond = NormLine.measure_id == measure_id if measure_id is not None else NormLine.premix_id == premix_id
    q = (select(PosItem).where(PosItem.id.in_(select(NormLine.pos_item_id).where(cond)))
         .options(selectinload(PosItem.lines), selectinload(PosItem.components)).order_by(PosItem.id))
    if lock_rows:
        q = q.with_for_update().execution_options(populate_existing=True)
    return list(db.scalars(q))


def recalculate(db: Session, items: list[PosItem]) -> None:
    """Recalculate the components of locked items from their lines (after a measure or a premix changed)."""
    for item in items:
        save_lines(db, item, _lines_of(item))


def used_counts(db: Session) -> tuple[dict[int, int], dict[int, int]]:
    """POS items per measure and per premix."""
    def count(col):
        rows = db.execute(select(col, func.count(func.distinct(NormLine.pos_item_id))).where(col.is_not(None)).group_by(col))
        return {k: n for k, n in rows}
    return count(NormLine.measure_id), count(NormLine.premix_id)


def products_in_norms(db: Session, product_id: int) -> bool:
    """The product is a line of a norm or a part of a premix (its base unit must not change then)."""
    return bool(db.scalar(select(func.count()).select_from(NormLine).where(NormLine.product_id == product_id))
                or db.scalar(select(func.count()).select_from(PremixPart).where(PremixPart.product_id == product_id))
                or db.scalar(select(func.count()).select_from(PosItemComponent).where(PosItemComponent.product_id == product_id)))

