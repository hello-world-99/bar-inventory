"""Bar recipes by drink name (agent-room reply 122).

The owner's cocktail recipes live in a data file kept OFF the public repository (RECIPES_FILE, by default
app/data/recipes.local.json, git-ignored; app/data/recipes.example.json shows the format). Norms are keyed by
POS code, but most drinks have never been sold yet, so a recipe is matched by NAME: a POS item without a norm whose
name matches a recipe gets that recipe OFFERED as its norm (one click in the norm dialog, never applied silently).

File format (JSON):
  "measures":    {"oz": ["ml", 30], "lime_wedge": ["pcs", null], ...}   amount of ONE measure in a base unit;
                 null = not known yet. ml, g and pcs are built in (factor 1).
  "ingredients": {"titos": {"name": "Tito's vodka", "sku": "BAR-TITOS", "category": "alcohol",
                            "unit": "bottle", "base_unit": "ml", "size": 750}, ...}
                 sku null = the owner has not said which bottle yet; size null = bottle size unknown.
  "drinks":      [{"name": "Moscow Mule", "aliases": ["Moscow mule"], "parts": [["titos", "2 oz"], ...]}]
                 a part is "<number> <measure>" or "<measure>" (= 1), e.g. "fill_copper".

A recipe is offered only when every part resolves: the measure is known, the ingredient has a SKU and an active
product with that SKU exists in the matching base unit. Products are found by SKU whether `seed_products` made them
or someone created them by hand.
"""

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.units import QTY_QUANT
from app.models import BaseUnit, Category, Product, Unit

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "data" / "recipes.local.json"
BUILTIN = {"ml": ("ml", Decimal(1)), "g": ("g", Decimal(1)), "pcs": ("pcs", Decimal(1))}


class RecipeError(ValueError):
    pass


@dataclass
class Ingredient:
    key: str
    name: str
    sku: str | None
    category: str
    unit: str
    base_unit: str
    size: Decimal | None


@dataclass
class Part:
    ingredient: str
    qty: Decimal
    measure: str


@dataclass
class Drink:
    name: str
    aliases: list[str]
    parts: list[Part]


@dataclass
class Library:
    measures: dict[str, tuple[str, Decimal | None]]
    ingredients: dict[str, Ingredient]
    drinks: list[Drink]
    by_name: dict[str, Drink] = field(default_factory=dict)

    def match(self, pos_name: str) -> Drink | None:
        return self.by_name.get(normalize(pos_name))


def normalize(name: str) -> str:
    """'Dark & Stormy' == 'dark and stormy' == 'Dark&Stormy'; "Jane’s" == "Jane's" == "Janes"."""
    s = unicodedata.normalize("NFKC", name).lower().replace("&", " and ")
    s = re.sub(r"[’'`]", "", s)
    return " ".join(re.sub(r"[^0-9a-z]+", " ", s).split())


def _dec(v, what: str) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise RecipeError(f"{what}: not a number: {v!r}") from None
    if d <= 0:
        raise RecipeError(f"{what}: must be positive")
    return d


def _part(drink: str, raw) -> Part:
    if not (isinstance(raw, list) and len(raw) == 2 and all(isinstance(x, str) for x in raw)):
        raise RecipeError(f"{drink}: a part must be [ingredient, \"<qty> <measure>\"], got {raw!r}")
    words = raw[1].split()
    if len(words) == 1:
        return Part(raw[0], Decimal(1), words[0])
    if len(words) == 2:
        return Part(raw[0], _dec(words[0], f"{drink}/{raw[0]}"), words[1])
    raise RecipeError(f"{drink}/{raw[0]}: bad quantity {raw[1]!r}")


def parse_library(data: dict) -> Library:
    measures: dict[str, tuple[str, Decimal | None]] = dict(BUILTIN)
    for k, v in (data.get("measures") or {}).items():
        if not (isinstance(v, list) and len(v) == 2 and v[0] in BUILTIN):
            raise RecipeError(f"measure {k}: expected [\"ml\"|\"g\"|\"pcs\", amount or null]")
        measures[k] = (v[0], _dec(v[1], f"measure {k}"))

    ingredients: dict[str, Ingredient] = {}
    for k, v in (data.get("ingredients") or {}).items():
        base = v.get("base_unit")
        if base not in BUILTIN:
            raise RecipeError(f"ingredient {k}: base_unit must be ml, g or pcs")
        unit = v.get("unit") or base
        if unit not in Unit.__members__:
            raise RecipeError(f"ingredient {k}: unknown unit {unit!r}")
        ingredients[k] = Ingredient(k, v.get("name") or k, v.get("sku") or None, v.get("category") or "other", unit, base,
                                    _dec(v.get("size"), f"ingredient {k} size"))

    drinks: list[Drink] = []
    by_name: dict[str, Drink] = {}
    for d in data.get("drinks") or []:
        name = d.get("name")
        if not name:
            raise RecipeError(f"a drink without a name: {d!r}")
        parts = [_part(name, p) for p in d.get("parts") or []]
        if not parts:
            raise RecipeError(f"{name}: no parts")
        for p in parts:
            if p.ingredient not in ingredients:
                raise RecipeError(f"{name}: unknown ingredient {p.ingredient!r}")
            if p.measure not in measures:
                raise RecipeError(f"{name}: unknown measure {p.measure!r}")
        drink = Drink(name, list(d.get("aliases") or []), parts)
        for n in [name, *drink.aliases]:
            key = normalize(n)
            if key in by_name and by_name[key] is not drink:
                raise RecipeError(f"the name {n!r} belongs to two recipes: {by_name[key].name} and {name}")
            by_name[key] = drink
        drinks.append(drink)
    return Library(measures, ingredients, drinks, by_name)


_cache: dict[str, tuple[float, Library]] = {}


def recipes_path() -> Path:
    return Path(os.environ.get("RECIPES_FILE") or DEFAULT_FILE)


def load(path: Path | None = None) -> Library | None:
    """The library, or None when there is no recipes file. Re-read when the file changes."""
    path = path or recipes_path()
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        return None
    hit = _cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    lib = parse_library(json.loads(path.read_text(encoding="utf-8")))
    _cache[str(path)] = (mtime, lib)
    return lib


# ------------------------------------------------------------------ resolve
def _products_by_sku(db: Session, skus: set[str]) -> dict[str, Product]:
    rows = db.scalars(select(Product).where(Product.is_active, func.lower(Product.sku).in_([s.lower() for s in skus])))
    return {p.sku.lower(): p for p in rows}


def resolve(db: Session, lib: Library, drink: Drink, products: dict[str, Product] | None = None
            ) -> tuple[list[tuple[Product, Decimal]], list[str]]:
    """(product, qty in its base unit) per product, and the reasons it cannot be offered (empty = it can)."""
    if products is None:
        products = _products_by_sku(db, {i.sku for i in lib.ingredients.values() if i.sku})
    missing: list[str] = []
    out: dict[int, tuple[Product, Decimal]] = {}
    for part in drink.parts:
        ing = lib.ingredients[part.ingredient]
        base, amount = lib.measures[part.measure]
        if amount is None:
            missing.append(f"{part.measure}: amount unknown")
            continue
        if ing.sku is None:
            missing.append(f"{ing.name}: which product?")
            continue
        p = products.get(ing.sku.lower())
        if p is None:
            missing.append(f"{ing.name}: no product {ing.sku}")
            continue
        if p.base_unit.value != base:
            missing.append(f"{ing.name}: {part.measure} is in {base}, the product in {p.base_unit.value}")
            continue
        prev = out.get(p.id, (p, Decimal(0)))[1]
        out[p.id] = (p, prev + part.qty * amount)
    comps = [(p, q.quantize(QTY_QUANT)) for p, q in out.values()]
    missing += [f"{p.name}: rounds to zero" for p, q in comps if q <= 0]
    return comps, sorted(set(missing))


# --------------------------------------------------------------------- seed
def seed_products(db: Session, lib: Library) -> tuple[list[str], list[str]]:
    """Create the catalog products of ingredients whose SKU and size are known. Existing SKUs are left alone.
    No stock and no prices. Returns (created, skipped with the reason). The caller commits."""
    created, skipped = [], []
    cats = {c.code: c.id for c in db.scalars(select(Category).where(Category.code.is_not(None)))}
    existing = _products_by_sku(db, {i.sku for i in lib.ingredients.values() if i.sku})
    for ing in lib.ingredients.values():
        if ing.sku is None:
            skipped.append(f"{ing.name}: which product?")
            continue
        if ing.sku.lower() in existing:
            continue
        size = Decimal(1) if ing.unit == ing.base_unit else ing.size
        if size is None:
            skipped.append(f"{ing.name}: size unknown")
            continue
        if ing.category not in cats:
            skipped.append(f"{ing.name}: unknown category {ing.category}")
            continue
        p = Product(name=ing.name, sku=ing.sku, category_id=cats[ing.category], unit=Unit(ing.unit),
                    base_unit=BaseUnit(ing.base_unit), unit_size=size)
        db.add(p)
        existing[ing.sku.lower()] = p
        created.append(f"{ing.name} ({ing.sku})")
    db.flush()
    return created, skipped
