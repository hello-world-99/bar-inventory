"""Bar recipes by drink name (agent-room replies 122-125).

The owner's cocktail recipes live in a data file kept OFF the public repository (RECIPES_FILE, by default
app/data/recipes.local.json, git-ignored; app/data/recipes.example.json shows the format). Norms are keyed by
POS code, but most drinks have never been sold yet, so a recipe is matched by NAME: a POS item without a norm whose
name matches a recipe gets that recipe OFFERED as its norm (one click in the norm dialog, never applied silently).

The file holds only the recipes. Every value the owner may change is entered in the UI (reply 123): glasses and
measures (table `measures`, referenced by code), premixes (`premixes`, by code), bottle sizes and wedge weights
(the product card).

File format (JSON):
  "ingredients": {"titos": {"name": "Tito's vodka", "sku": "BAR-TITOS", "category": "alcohol",
                            "unit": "bottle", "base_unit": "ml", "size": 750},
                  "longtea_mix": {"name": "Long tea mix", "premix": "longtea_mix"}, ...}
                 sku null = the owner has not said which bottle yet; size is only used by `seed_products`.
  "drinks":      [{"name": "Moscow Mule", "aliases": ["Moscow mule"], "parts": [["titos", "2 oz"], ...]}]
                 a part is "<number> <measure code>" or "<measure code>" (= 1), e.g. "copper_cup" (FILL);
                 ml, g, pcs and wedge mean base units of the ingredient.

A recipe is offered only when its norm can be computed now: every ingredient is an active product (by SKU) or a
premix with parts, every measure exists and has an amount, and the units match (app/services/norms.py).
"""

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import BaseUnit, Category, LocationKind, Measure, PosItem, PosStation, Premix, Product, Unit
from app.services import norms

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "data" / "recipes.local.json"
BASE_WORDS = {"ml": "ml", "g": "g", "pcs": "pcs", "wedge": "pcs"}  # no measure: base units of the ingredient


class RecipeError(ValueError):
    pass


@dataclass
class Ingredient:
    key: str
    name: str
    sku: str | None
    premix: str | None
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
    if not d.is_finite() or d <= 0:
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
    ingredients: dict[str, Ingredient] = {}
    for k, v in (data.get("ingredients") or {}).items():
        if v.get("premix"):
            ingredients[k] = Ingredient(k, v.get("name") or k, None, v["premix"], "other", "ml", "ml", None)
            continue
        base = v.get("base_unit")
        if base not in ("ml", "g", "pcs"):
            raise RecipeError(f"ingredient {k}: base_unit must be ml, g or pcs")
        unit = v.get("unit") or base
        if unit not in Unit.__members__:
            raise RecipeError(f"ingredient {k}: unknown unit {unit!r}")
        ingredients[k] = Ingredient(k, v.get("name") or k, v.get("sku") or None, None, v.get("category") or "other", unit, base,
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
            if not re.fullmatch(r"[a-z0-9_]{1,32}", p.measure):
                raise RecipeError(f"{name}: bad measure code {p.measure!r}")
        drink = Drink(name, list(d.get("aliases") or []), parts)
        for n in [name, *drink.aliases]:
            key = normalize(n)
            if key in by_name and by_name[key] is not drink:
                raise RecipeError(f"the name {n!r} belongs to two recipes: {by_name[key].name} and {name}")
            by_name[key] = drink
        drinks.append(drink)
    return Library(ingredients, drinks, by_name)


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
class Catalog:
    """Products by SKU, measures and premixes by code: loaded once per request."""

    def __init__(self, db: Session, lib: Library):
        skus = [i.sku.lower() for i in lib.ingredients.values() if i.sku]
        self.products = {p.sku.lower(): p for p in db.scalars(select(Product).where(Product.is_active, func.lower(Product.sku).in_(skus)))}
        self.measures = {m.code: m for m in db.scalars(select(Measure))}
        self.premixes = {p.code: p for p in db.scalars(select(Premix))}


def resolve(db: Session, lib: Library, drink: Drink, cat: Catalog | None = None
            ) -> tuple[list[norms.Line], dict[int, Decimal], list[str]]:
    """The norm lines of the recipe, what they come to per product, and why it cannot be offered (empty = it can)."""
    cat = cat or Catalog(db, lib)
    lines: list[norms.Line] = []
    missing: list[str] = []
    for part in drink.parts:
        ing = lib.ingredients[part.ingredient]
        measure_id = None
        if part.measure not in BASE_WORDS:
            m = cat.measures.get(part.measure)
            if m is None:
                missing.append(f"measure '{part.measure}' does not exist")
                continue
            if m.amount is None:
                missing.append(f"{m.name}: amount not entered")
            measure_id = m.id
        if ing.premix:
            mix = cat.premixes.get(ing.premix)
            if mix is None:
                missing.append(f"premix '{ing.premix}' does not exist")
                continue
            if measure_id is None and part.measure != "ml":
                missing.append(f"{ing.name}: a premix is measured in ml")
                continue
            lines.append(norms.Line(None, mix.id, part.qty, measure_id))
            continue
        if ing.sku is None:
            missing.append(f"{ing.name}: which product?")
            continue
        p = cat.products.get(ing.sku.lower())
        if p is None:
            missing.append(f"{ing.name}: no product {ing.sku}")
            continue
        if measure_id is None and (BASE_WORDS[part.measure] != p.base_unit.value or (part.measure == "wedge") != (p.unit == Unit.wedge)):
            missing.append(f"{ing.name}: '{part.measure}' but the product is counted in {p.unit.value}")
            continue
        lines.append(norms.Line(p.id, None, part.qty, measure_id))
    if missing:
        return lines, {}, sorted(set(missing))
    try:
        return lines, norms.expand(lines, norms.Refs(db, lines)), []
    except HTTPException as e:
        return lines, {}, [e.detail["message"] if isinstance(e.detail, dict) else str(e.detail)]


# --------------------------------------------------------------------- seed
def seed_products(db: Session, lib: Library) -> tuple[list[str], list[str]]:
    """Create the catalog products of ingredients whose SKU and size are known. Existing SKUs are left alone.
    No stock and no prices. Returns (created, skipped with the reason). The caller commits."""
    created, skipped = [], []
    cats = {c.code: c.id for c in db.scalars(select(Category).where(Category.code.is_not(None)))}
    skus = [i.sku.lower() for i in lib.ingredients.values() if i.sku]
    existing = {p.sku.lower() for p in db.scalars(select(Product).where(Product.is_active, func.lower(Product.sku).in_(skus)))}
    for ing in lib.ingredients.values():
        if ing.premix:
            continue
        if ing.sku is None:
            skipped.append(f"{ing.name}: which product?")
            continue
        if ing.sku.lower() in existing:
            continue
        size = Decimal(1) if ing.unit in (ing.base_unit, "wedge") else ing.size
        if size is None:
            skipped.append(f"{ing.name}: size unknown")
            continue
        if ing.category not in cats:
            skipped.append(f"{ing.name}: unknown category {ing.category}")
            continue
        # recipe ingredients are bar products, limes and syrups too (place_kind, reply 238; by the category a food
        # ingredient would land in the kitchen)
        db.add(Product(name=ing.name, sku=ing.sku, category_id=cats[ing.category], unit=Unit(ing.unit),
                       base_unit=BaseUnit(ing.base_unit), unit_size=size, place_kind=LocationKind.bar))
        existing.add(ing.sku.lower())
        created.append(f"{ing.name} ({ing.sku})")
    db.flush()
    return created, skipped


# -------------------------------------------------------------------- apply
def apply_norms(db: Session, lib: Library) -> tuple[list[str], list[str]]:
    """Set the norm of every POS item that has none and whose name matches a complete recipe, exactly as "Use
    recipe" in the norm dialog does, on the bar (reply 266). Items with a norm or marked skip are left alone.
    Returns (set, waiting with the reason). The caller commits."""
    norms.lock(db)
    cat = Catalog(db, lib)
    done, waiting = [], []
    items = db.scalars(select(PosItem).where(PosItem.station != PosStation.skip).order_by(func.lower(PosItem.name)))
    for item in items:
        if item.components:
            continue
        drink = lib.match(item.name)
        if drink is None:
            continue
        lines, _, missing = resolve(db, lib, drink, cat)
        if missing:
            waiting.append(f"{item.name} ({item.code}): " + "; ".join(missing))
            continue
        norms.save_lines(db, item, lines)
        item.station = PosStation.bar
        done.append(f"{item.name} ({item.code}) = {drink.name}")
    db.flush()
    return done, waiting

