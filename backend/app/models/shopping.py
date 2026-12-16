"""Daily shopping checklist after the paper "Daily Shopping List - Songdo" (owner, agent-room replies 355-357).

Each site has its own list (owner, reply 358: variant (b)): stores belong to a site, items to a store. The list is
its own, not the stock catalog (owner: "a separate list"). Every role fills
the checklist of a business day: one mark per item and day (V = buy, X = not needed, a variant such as T/CZ, or a
count of what is left); the marks to buy make the shopping list, where each is ticked "bought". Items and stores
are hidden, never deleted: the history refers to them and keeps the names they had when marked.
"""

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import ARRAY, Boolean, Date, DateTime, Enum, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ShopMarkKind(str, enum.Enum):
    check = "check"  # V / X
    variant = "variant"  # V with one or more of the item's variants (T/CZ), or X
    count = "count"  # V / X and, optionally, how many are left ("Chicken snacks (# left)")


class ShopMarkStatus(str, enum.Enum):
    buy = "buy"  # V
    skip = "skip"  # X


class ShopStore(Base):
    __tablename__ = "shop_stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    name: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ShopItem(Base):
    """Stays in the site of its store: it moves only between the stores of one site."""

    __tablename__ = "shop_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("shop_stores.id"))
    name: Mapped[str] = mapped_column(String(100))
    mark_kind: Mapped[ShopMarkKind] = mapped_column(Enum(ShopMarkKind, name="shop_mark_kind"), default=ShopMarkKind.check)
    variants: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ShopMark(Base):
    __tablename__ = "shop_marks"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date)
    item_id: Mapped[int] = mapped_column(ForeignKey("shop_items.id"))
    status: Mapped[ShopMarkStatus] = mapped_column(Enum(ShopMarkStatus, name="shop_mark_status"))
    variants: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    left_qty: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    note: Mapped[str] = mapped_column(String(200), default="")
    item_name: Mapped[str] = mapped_column(String(100))  # as it was when marked
    store_name: Mapped[str] = mapped_column(String(64))
    marked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    bought_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    bought_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
