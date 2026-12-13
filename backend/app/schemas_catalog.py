from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.catalog import BaseUnit, LocationKind, Unit

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Sku = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Barcode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[0-9A-Za-z\-]+$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Qty = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]
Weight = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=1)]
PieceWeight = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=3)]  # g in one wedge
PositiveQty = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ categories
class CategoryOut(ORM):
    id: int
    code: str | None
    name: str
    is_active: bool


class CategoryCreate(BaseModel):
    name: Name


class CategoryUpdate(BaseModel):
    name: Name | None = None
    is_active: bool | None = None


class LocationMin(ORM):
    """A product's own minimum at one location, on top of its overall minimum (reply 138)."""

    location_id: int
    min_stock_base: PositiveQty


# ------------------------------------------------------------------- locations
class LocationOut(ORM):
    id: int
    name: str
    description: str
    is_active: bool
    site_id: int | None
    site_name: str | None = None
    kind: LocationKind | None  # the bar or the kitchen of the site; None: a place outside the sites
    product_count: int = 0  # products with a non-zero balance here
    has_active_inventory: bool = False


class LocationCreate(BaseModel):
    name: Name
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = ""
    # refused when sent (409 fixed_places): a site's bar and kitchen come only with the site (owner, reply 162)
    site_id: int | None = None
    kind: LocationKind | None = None


# ----------------------------------------------------------------------- sites
class SitePlace(ORM):
    id: int
    name: str
    kind: LocationKind
    is_active: bool


class SiteOut(ORM):
    id: int
    name: str
    is_active: bool
    places: list[SitePlace] = []  # its bar and kitchen, inactive ones included


class SiteCreate(BaseModel):
    name: Name  # the site gets "<name> Bar" and "<name> Kitchen"


class SiteUpdate(BaseModel):
    name: Name | None = None
    is_active: bool | None = None


class LocationUpdate(BaseModel):
    name: Name | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = None
    is_active: bool | None = None


# -------------------------------------------------------------------- products
class LocationBalance(BaseModel):
    location_id: int
    location_name: str
    location_active: bool
    qty_base: Decimal


class ProductOut(ORM):
    id: int
    name: str
    sku: str
    category_id: int
    category_code: str | None
    category_name: str
    unit: Unit
    base_unit: BaseUnit
    unit_size: Decimal
    purchase_price: Decimal
    price_updated_at: datetime | None
    min_stock_base: Decimal
    barcode: str | None
    full_weight_g: Decimal | None
    empty_weight_g: Decimal | None
    piece_weight_g: Decimal | None = None
    place_kind: LocationKind  # bar or kitchen (reply 238)
    is_active: bool
    total_qty_base: Decimal = Decimal("0")
    stock_value: Decimal = Decimal("0")  # current-price valuation (architecture section 4)
    is_low_stock: bool = False
    units_locked: bool = False  # unit/base_unit/unit_size are frozen once the product has movements
    # Usage over all places in the requested period (`used_days`); None when not requested (app/services/usage.py)
    used_base: Decimal | None = None
    count_loss_base: Decimal | None = None
    # With site_id (the Products tab of a site, reply 172): stock and minimums of its bar / kitchen only
    here_qty_base: Decimal | None = None
    here_min_base: Decimal | None = None  # sum of the minimums set at those places; None: none set
    here_low: bool | None = None  # at or below the minimum at any of those places


class ProductDetail(ProductOut):
    balances: list[LocationBalance] = []
    location_mins: list[LocationMin] = []


class HistoryPoint(BaseModel):
    day: date  # business day
    balance: Decimal  # over all places at the end of the day, base units
    qty_in: Decimal  # came in that day (receipts, count surpluses, ...); transfers between places are neither
    qty_out: Decimal  # went out that day (write-offs, POS sales, count shortages, ...)


class HistoryPlace(BaseModel):
    location_id: int
    location_name: str
    balances: list[Decimal]  # one per point


class ProductHistory(BaseModel):
    product_id: int
    min_stock_base: Decimal
    days: int
    points: list[HistoryPoint]
    places: list[HistoryPlace]


class ProductCreate(BaseModel):
    name: ProductName
    sku: Sku
    category_id: int
    unit: Unit
    unit_size: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)] | None = None
    purchase_price: Money = Decimal("0")
    price_currency: Literal["KRW", "USD"] = "KRW"  # USD: converted to won at the current rate (reply 34)
    min_stock_base: Qty = Decimal("0")
    barcode: Barcode | None = None
    full_weight_g: Weight | None = None
    empty_weight_g: Weight | None = None
    piece_weight_g: PieceWeight | None = None
    place_kind: LocationKind | None = None  # None: by the category (kitchen categories -> kitchen, else bar)
    location_mins: list[LocationMin] = []


class ProductUpdate(BaseModel):
    name: ProductName | None = None
    sku: Sku | None = None
    category_id: int | None = None
    unit: Unit | None = None
    unit_size: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)] | None = None
    purchase_price: Money | None = None
    price_currency: Literal["KRW", "USD"] = "KRW"
    min_stock_base: Qty | None = None
    barcode: Barcode | None = None
    full_weight_g: Weight | None = None
    empty_weight_g: Weight | None = None
    piece_weight_g: PieceWeight | None = None
    location_mins: list[LocationMin] | None = None  # sent: replaces all of them ([] clears)
    place_kind: LocationKind | None = None
    is_active: bool | None = None


class ProductPage(BaseModel):
    items: list[ProductOut]
    total: int
