"""Glasses, measures and premixes of the bar norms (agent-room replies 123-125). Everyone reads them; the catalog
permission edits them. An edit recalculates the norms that use it (app/services/norms.py)."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import DbSession, require
from app.core.permissions import Perm
from app.models import BaseUnit, Measure, MeasureKind, Premix, PremixPart, Product, User
from app.schemas_bar import MeasureCreate, MeasureOut, MeasureUpdate, PremixIn, PremixOut, PremixPartOut
from app.services import norms
from app.services.posting import error

router = APIRouter(tags=["bar"])
Viewer = Annotated[User, Depends(require(Perm.view))]
Manager = Annotated[User, Depends(require(Perm.manage_catalog))]


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise error(409, "That name is already taken", "duplicate_name") from None


def _code(db: Session, model, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:28] or "x"
    code, n = base, 1
    while db.scalar(select(model.id).where(model.code == code)):
        n += 1
        code = f"{base}_{n}"
    return code


# ------------------------------------------------------------------ measures
def _measures(db: Session, *where) -> list[MeasureOut]:
    used, _ = norms.used_counts(db)
    rows = db.scalars(select(Measure).where(*where).order_by(Measure.kind, func.lower(Measure.name)))
    return [MeasureOut(id=m.id, code=m.code, name=m.name, kind=m.kind, base_unit=m.base_unit, amount=m.amount,
                       used_in=used.get(m.id, 0), updated_at=m.updated_at) for m in rows]


@router.get("/measures", response_model=list[MeasureOut])
def list_measures(_: Viewer, db: DbSession) -> list[MeasureOut]:
    return _measures(db)


@router.post("/measures", response_model=MeasureOut, status_code=201)
def create_measure(body: MeasureCreate, _: Manager, db: DbSession) -> MeasureOut:
    if body.kind == MeasureKind.glass and body.base_unit != BaseUnit.ml:
        raise error(422, "A glass is measured in ml", "unit_mismatch")
    m = Measure(code=_code(db, Measure, body.name), name=body.name, kind=body.kind, base_unit=body.base_unit, amount=body.amount)
    db.add(m)
    _commit(db)
    return _measures(db, Measure.id == m.id)[0]


@router.patch("/measures/{measure_id}", response_model=MeasureOut)
def update_measure(measure_id: int, body: MeasureUpdate, _: Manager, db: DbSession) -> MeasureOut:
    try:
        norms.lock(db)
        m = db.get(Measure, measure_id, with_for_update=True)
        if m is None:
            raise HTTPException(404, "Measure not found")
        if "name" in body.model_fields_set and body.name:
            m.name = body.name
        if "amount" in body.model_fields_set and body.amount != m.amount:
            items = norms.users(db, measure_id=m.id, lock_rows=True)
            if body.amount is None and items:
                raise error(409, f"'{m.name}' is used in {len(items)} norm(s): it needs an amount", "measure_in_use",
                            pos_items=[i.name for i in items])
            m.amount = body.amount
            db.flush()
            norms.recalculate(db, items)
    except HTTPException:
        db.rollback()
        raise
    _commit(db)
    return _measures(db, Measure.id == measure_id)[0]


# ------------------------------------------------------------------ premixes
def _premixes(db: Session, *where) -> list[PremixOut]:
    _, used = norms.used_counts(db)
    rows = list(db.scalars(select(Premix).where(*where).options(selectinload(Premix.parts)).order_by(func.lower(Premix.name))))
    ids = {pp.product_id for p in rows for pp in p.parts}
    names = dict(db.execute(select(Product.id, Product.name).where(Product.id.in_(ids))).all())
    return [PremixOut(id=p.id, code=p.code, name=p.name, used_in=used.get(p.id, 0), updated_at=p.updated_at,
                      parts=[PremixPartOut(product_id=pp.product_id, weight=pp.weight, product_name=names[pp.product_id]) for pp in p.parts])
            for p in rows]


def _set_parts(db: Session, mix: Premix, body: PremixIn) -> None:
    ids = [x.product_id for x in body.parts]
    if len(set(ids)) != len(ids):
        raise error(422, "Each product can appear only once in a premix", "duplicate_product")
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids)))}
    bad = [i for i in ids if i not in products or not products[i].is_active or products[i].base_unit != BaseUnit.ml]
    if bad:
        raise error(422, "A premix is made of active products kept in ml", "unit_mismatch", product_ids=bad)
    mix.parts = []
    db.flush()
    mix.parts = [PremixPart(product_id=x.product_id, weight=x.weight) for x in body.parts]
    mix.updated_at = func.now()
    db.flush()


@router.get("/premixes", response_model=list[PremixOut])
def list_premixes(_: Viewer, db: DbSession) -> list[PremixOut]:
    return _premixes(db)


@router.post("/premixes", response_model=PremixOut, status_code=201)
def create_premix(body: PremixIn, _: Manager, db: DbSession) -> PremixOut:
    if not body.name:
        raise error(422, "A premix needs a name", "bad_name")
    try:
        mix = Premix(code=_code(db, Premix, body.name), name=body.name)
        db.add(mix)
        db.flush()
        if body.parts:
            _set_parts(db, mix, body)
    except HTTPException:
        db.rollback()
        raise
    _commit(db)
    return _premixes(db, Premix.id == mix.id)[0]


@router.put("/premixes/{premix_id}", response_model=PremixOut)
def update_premix(premix_id: int, body: PremixIn, _: Manager, db: DbSession) -> PremixOut:
    try:
        norms.lock(db)
        mix = db.scalar(select(Premix).where(Premix.id == premix_id).options(selectinload(Premix.parts)).with_for_update())
        if mix is None:
            raise HTTPException(404, "Premix not found")
        if body.name:
            mix.name = body.name
        if body.parts is not None:
            items = norms.users(db, premix_id=mix.id, lock_rows=True)
            if not body.parts and items:
                raise error(409, f"'{mix.name}' is used in {len(items)} norm(s): it needs its bottles", "premix_in_use",
                            pos_items=[i.name for i in items])
            _set_parts(db, mix, body)
            norms.recalculate(db, items)
    except HTTPException:
        db.rollback()
        raise
    _commit(db)
    return _premixes(db, Premix.id == premix_id)[0]
