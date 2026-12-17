"""Audit, reply 374 F5 (owner's case 5, "order -1 pcs"): no request takes a negative quantity or amount.

Two sweeps:
  * every Decimal field of every request body of the API carries a lower bound of 0 (ge=0 or gt=0) - a new field
    without one fails here, not in production;
  * the main inputs refuse -1 (and 0 where a quantity must be positive) at the API, by the field itself.
"""

import types
import typing
import uuid
from decimal import Decimal

import annotated_types
import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from app.main import app

# Decimal inputs that may be negative on purpose. Empty now; add one only with a reason.
MAY_BE_NEGATIVE: set[str] = set()


def _decimal_fields(model: type[BaseModel], path: str, seen: set[type]) -> typing.Iterator[tuple[str, list]]:
    if model in seen:
        return
    seen.add(model)
    for name, f in model.model_fields.items():
        yield from _walk(f.annotation, list(f.metadata), f"{path}.{name}", seen)


def _walk(tp, metadata: list, path: str, seen: set[type]) -> typing.Iterator[tuple[str, list]]:
    origin = typing.get_origin(tp)
    if origin is typing.Annotated:
        base, *extra = typing.get_args(tp)
        yield from _walk(base, metadata + list(extra), path, seen)
    elif origin in (typing.Union, types.UnionType, list, tuple, set, dict):
        for arg in typing.get_args(tp):
            yield from _walk(arg, metadata, path, seen)
    elif tp is Decimal:
        yield path, metadata
    elif isinstance(tp, type) and issubclass(tp, BaseModel):
        yield from _decimal_fields(tp, tp.__name__, seen)


def _lower_bound(metadata: list) -> Decimal | None:
    for m in metadata:
        if isinstance(m, FieldInfo):  # Annotated[Decimal, Field(gt=0)] inside an Optional or a list
            if (b := _lower_bound(list(m.metadata))) is not None:
                return b
            continue
        for attr in ("ge", "gt"):
            v = getattr(m, attr, None)
            if v is not None:
                return Decimal(v)
        if isinstance(m, annotated_types.Interval) and (m.ge is not None or m.gt is not None):
            return Decimal(m.ge if m.ge is not None else m.gt)
    return None


def test_every_decimal_input_has_a_lower_bound_of_zero():
    seen: set[type] = set()
    fields: dict[str, list] = {}
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for param in route.dependant.body_params + route.dependant.query_params:
            for path, meta in _walk(param.field_info.annotation, list(param.field_info.metadata),
                                    f"{route.path}:{param.name}", seen):
                fields[path] = meta
    assert len(fields) > 20, "the sweep found too few Decimal inputs: it is not looking where it should"
    def unsafe(meta: list) -> bool:
        b = _lower_bound(meta)
        return b is None or b < 0

    unbounded = sorted(p for p, meta in fields.items() if p not in MAY_BE_NEGATIVE and unsafe(meta))
    assert unbounded == [], "\n".join(unbounded)


P = "/api/v1"
ID = str(uuid.uuid4())


def _line(qty: str) -> dict:
    return {"product_id": 1, "location_id": 1, "from_location_id": 1, "to_location_id": 2, "qty": qty}


CASES = [
    # (method, path, body for a quantity, the field's location in the error, minimum allowed)
    ("post", f"{P}/receipts", lambda q: {"id": ID, "lines": [_line(q)]}, ("lines", 0, "qty"), "positive"),
    ("post", f"{P}/write-offs", lambda q: {"id": ID, "reason": "spoilage", "lines": [_line(q)]}, ("lines", 0, "qty"), "positive"),
    ("post", f"{P}/transfers", lambda q: {"id": ID, "lines": [_line(q)]}, ("lines", 0, "qty"), "positive"),
    ("put", f"{P}/inventories/1/lines/1", lambda q: {"parts": [{"qty": q}]}, ("parts", 0, "qty"), "zero"),
    ("put", f"{P}/shopping/days/2026-12-17/items/1", lambda q: {"status": "buy", "left_qty": q}, ("left_qty",), "zero"),
]


def _qty_errors(r, loc: tuple) -> list:
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    if not isinstance(detail, list):  # the body passed validation; a service rule refused it
        return []
    return [e for e in detail if tuple(e["loc"][1:]) == loc]


@pytest.mark.parametrize("method,path,body,loc,minimum", CASES, ids=[c[1] for c in CASES])
def test_minus_one_is_refused_by_the_field(client, admin_h, method, path, body, loc, minimum):
    for bad in ["-1", "-0.001", "1e20", "NaN", "Infinity"] + (["0"] if minimum == "positive" else []):
        r = getattr(client, method)(path, json=body(bad), headers=admin_h)
        assert _qty_errors(r, loc), f"{path} took qty={bad}: {r.status_code} {r.text}"
    # the sweep is not vacuous: a good value passes this field (the request may fail later on unknown ids)
    r = getattr(client, method)(path, json=body("1"), headers=admin_h)
    if r.status_code == 422:
        assert not _qty_errors(r, loc), r.text
