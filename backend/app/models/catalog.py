import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Unit(str, enum.Enum):
    """Unit of a product as named in the requirements: purchase, price and default display unit."""

    pcs = "pcs"
    bottle = "bottle"
    pack = "pack"  # a pack of a fixed weight, e.g. 200 g of meat (base g, size per product)
    wedge = "wedge"  # lemons, limes: counted in wedges (base pcs = wedges), grams via piece_weight_g (reply 123)
    l = "l"  # noqa: E741
    ml = "ml"
    kg = "kg"
    g = "g"


class BaseUnit(str, enum.Enum):
    """Storage unit of every quantity (qty_base)."""

    ml = "ml"
    g = "g"
    pcs = "pcs"


class LocationKind(str, enum.Enum):
    """A place of a site (owner, replies 146-149): each site has one active bar and one active kitchen."""

    bar = "bar"
    kitchen = "kitchen"


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    # i18n key for seeded categories (alcohol, soft_drinks, ...); NULL for user-defined ones.
    code: Mapped[str | None] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Site(Base):
    """A venue (HQ, C2) with its own bar and kitchen; created by an admin only (owner, reply 147)."""

    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Location(Base):
    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(255), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # both set (a bar or the kitchen of a site) or both NULL (a place outside the sites)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    kind: Mapped[LocationKind | None] = mapped_column(Enum(LocationKind, name="location_kind"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    sku: Mapped[str] = mapped_column(String(64))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    unit: Mapped[Unit] = mapped_column(Enum(Unit, name="product_unit"))
    base_unit: Mapped[BaseUnit] = mapped_column(Enum(BaseUnit, name="base_unit"))
    unit_size: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    price_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    min_stock_base: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    barcode: Mapped[str | None] = mapped_column(String(64))
    full_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    empty_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    # g in one wedge (unit "wedge"): converts counts typed in grams; editable at any time, the base stays wedges
    piece_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    # the bar or the kitchen: it is never kept in a place of the other kind (owner, reply 238; 0019)
    place_kind: Mapped[LocationKind] = mapped_column(Enum(LocationKind, name="location_kind"), server_default="bar")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    category: Mapped[Category] = relationship()
    location_mins: Mapped[list["ProductLocationMin"]] = relationship(cascade="all, delete-orphan", order_by="ProductLocationMin.location_id")


class ProductLocationMin(Base):
    """Optional minimum of a product at one location, checked on top of the product's overall minimum (reply 138)."""

    __tablename__ = "product_location_mins"
    __table_args__ = (CheckConstraint("min_stock_base > 0", name="ck_product_location_mins_positive"),)

    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id"), primary_key=True)
    min_stock_base: Mapped[Decimal] = mapped_column(Numeric(14, 3))
