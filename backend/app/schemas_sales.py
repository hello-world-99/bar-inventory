import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.models import BaseUnit, LocationKind, PosStation, SalesImportStatus, Unit
from app.schemas_docs import PositiveQty, QtyIn


class UsagePart(BaseModel):
    pos_code: str
    pos_name: str
    sold_qty: Decimal
    per_unit_base: Decimal
    qty_base: Decimal


class UsageItem(BaseModel):
    """A product's usage at one place: a product used at the bar and at the kitchen is two items."""

    product_id: int
    location_id: int | None  # None: the site has no active place of this kind (a draft cannot be written off)
    location_name: str | None
    location_kind: LocationKind | None
    product_name: str
    product_sku: str
    unit: Unit
    base_unit: BaseUnit
    unit_size: Decimal
    is_active: bool
    qty_base: Decimal
    unit_cost_base: Decimal
    amount: Decimal
    balance_base: Decimal | None  # at this place (drafts only)
    total_base: Decimal | None = None  # over all locations (drafts only): "running out" compares this to the minimum
    min_stock_base: Decimal
    # Not written off: this completed inventory counted it after the sales (drafts: would be skipped).
    covered_inventory_id: int | None = None
    covered_at: datetime | None = None
    written_off_base: Decimal | None = None  # what the write-off holds for this product here (written-off reports)
    ignored: bool = False  # its place was ignored when the report was written off: not written off (reply 288)
    parts: list[UsagePart]


class PosLineOut(BaseModel):
    pos_item_id: int | None
    code: str
    name: str
    qty: Decimal
    revenue: Decimal | None


class SalesImportSummary(BaseModel):
    id: uuid.UUID
    sales_date: date
    status: SalesImportStatus
    file_name: str
    total_qty: Decimal
    total_revenue: Decimal | None
    site_id: int
    site_name: str
    location_id: int | None  # days written off at one location before the sites (migration 0013)
    location_name: str | None
    write_off_id: uuid.UUID | None
    uploaded_by_name: str
    uploaded_at: datetime
    closed_by_name: str | None
    closed_at: datetime | None
    warning_count: int
    prepared_by: str | None = None
    ignored_places: list[LocationKind] = []  # places left out when it was written off (reply 288)


class SalesImportOut(SalesImportSummary):
    file_sha256: str
    covered_inventory_id: int | None
    warnings: list[dict[str, Any]]
    items: list[UsageItem]
    unmapped: list[PosLineOut]  # sold, no norm, not marked "skip"
    skipped: list[PosLineOut]  # marked "skip": never written off
    missing_places: list[LocationKind] = []  # the site has no active bar / kitchen for some sold items
    places: list[LocationKind] = []  # the places the usage is at: the ones "ignore" can choose
    line_count: int


class SalesImportList(BaseModel):
    default_sales_date: date  # the previous business day
    items: list[SalesImportSummary]


class PostLineIn(BaseModel):
    """A product's usage as corrected in the report before writing off (owner, 2026-11-25)."""

    product_id: int
    location_id: int | None = None  # needed only when the product is used at both places of the site
    qty_base: Decimal = Field(ge=0, max_digits=14, decimal_places=3)  # 0: do not write this product off
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)  # per product unit


class PostIn(BaseModel):
    document_id: uuid.UUID  # client-generated id of the write-off; a retry returns the same report
    allow_negative: bool = False
    acknowledge_unmapped: bool = False
    # places not written off (owner, reply 288): their usage stays in the report, marked ignored
    ignore: list[LocationKind] = Field(default_factory=list, max_length=2)
    lines: list[PostLineIn] = Field(default_factory=list, max_length=500)
    price_currency: Literal["KRW", "USD"] = "KRW"  # of lines[].unit_price
    prepared_by: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None  # who made the report; None keeps it


class CorrectIn(BaseModel):
    """Edit a written-off report: its write-off is reversed (reversal_id) and a new one posted (document_id)."""

    document_id: uuid.UUID
    reversal_id: uuid.UUID
    ignore: list[LocationKind] | None = Field(default=None, max_length=2)  # the full new set; None keeps it as it is
    lines: list[PostLineIn] = Field(default_factory=list, max_length=500)
    price_currency: Literal["KRW", "USD"] = "KRW"
    allow_negative: bool = False
    prepared_by: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None


class SetStockIn(BaseModel):
    """Set the stock of a product at a place of the report's site as it was at the START of the report's business day
    (owner, reply 289; date: reply 292). Posted as an inventory adjustment of the difference, dated at that moment."""

    id: uuid.UUID  # client-generated id of the adjustment; a retry returns the same report
    product_id: int
    location_id: int
    qty: Decimal = Field(ge=0, max_digits=14, decimal_places=3)
    qty_unit: Unit | None = None  # defaults to the product's own unit (bottles, l, pcs ...)


class PreparedByIn(BaseModel):
    prepared_by: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None


class VoidIn(BaseModel):
    reversal_id: uuid.UUID  # client-generated id of the reversal document


class ComponentOut(BaseModel):
    product_id: int
    product_name: str
    product_sku: str
    unit: Unit
    base_unit: BaseUnit
    unit_size: Decimal
    is_active: bool
    qty_base: Decimal


class NormLineOut(BaseModel):
    """A line of a norm (reply 123): `amount` measures, or base units of the ingredient when there is no measure."""

    product_id: int | None
    premix_id: int | None
    name: str  # of the product or the premix
    base_unit: BaseUnit  # of the ingredient (ml for a premix)
    unit: Unit | None  # of the product, for showing the amount
    unit_size: Decimal | None
    piece_weight_g: Decimal | None
    amount: Decimal
    measure_id: int | None
    measure_name: str | None
    measure_amount: Decimal | None  # base units in one measure


class PosItemOut(BaseModel):
    id: int
    code: str
    name: str
    station: PosStation
    components: list[ComponentOut]  # recalculated from the lines: the result, never edited directly
    lines: list[NormLineOut] = []
    updated_at: datetime


class RecipeOffer(BaseModel):
    pos_item_id: int
    code: str
    recipe: str
    lines: list[NormLineOut]
    components: list[ComponentOut]  # what the lines come to with the current measures and premixes


class NormLineIn(BaseModel):
    product_id: int | None = None
    premix_id: int | None = None
    qty: PositiveQty
    qty_unit: Unit | None = None  # without a measure: the unit of qty (default: the product's unit; ml for a premix)
    measure_id: int | None = None  # qty measures of this glass / measure


class PosItemIn(BaseModel):
    station: PosStation | None = None  # None: keep the item's station
    lines: list[NormLineIn] | None = Field(default=None, max_length=20)
    components: list[QtyIn] = Field(default_factory=list, max_length=20)  # older clients: plain lines, no measures


class StationIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=1000)
    station: PosStation


class PendingDays(BaseModel):
    location_id: int
    last_imported: date | None
    days: list[date]  # business days after the last imported one, up to today, without a posted/covered report
    more: int  # days beyond the list limit
