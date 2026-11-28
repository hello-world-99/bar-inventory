"""Bar norms (agent-room replies 122-125): measures and glasses, premixes, and the lines a POS norm is made of.

A norm is defined by lines ("Coke x 1 Cinder glass", "Long tea mix x 2 oz", "Lemon x 1 wedge"); the components
(product, qty_base) that the write-off reads are recalculated from them by app/services/norms.py whenever a line,
a measure or a premix changes. Written-off days keep their frozen usage.
"""

import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.models.catalog import BaseUnit


class MeasureKind(str, enum.Enum):
    glass = "glass"  # FILL: ml of the glass
    measure = "measure"  # oz, dash, tsp, ...


class Measure(Base):
    __tablename__ = "measures"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)  # referenced by the recipes file
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[MeasureKind] = mapped_column(Enum(MeasureKind, name="measure_kind"))
    base_unit: Mapped[BaseUnit] = mapped_column(Enum(BaseUnit, name="base_unit"))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))  # of base_unit in one measure; None = not entered
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Premix(Base):
    __tablename__ = "premixes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    parts: Mapped[list["PremixPart"]] = relationship(cascade="all, delete-orphan", order_by="PremixPart.product_id")


class PremixPart(Base):
    """ml of the product in one ml of the premix = weight / sum of the weights (1 : 1 : 1 by default)."""

    __tablename__ = "premix_parts"

    premix_id: Mapped[int] = mapped_column(ForeignKey("premixes.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    weight: Mapped[Decimal] = mapped_column(Numeric(10, 3))


class NormLine(Base):
    """One line of a norm: `amount` measures (or base units of the ingredient when measure_id is NULL) of a product
    or a premix (premixes are in ml)."""

    __tablename__ = "pos_item_norm_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    pos_item_id: Mapped[int] = mapped_column(ForeignKey("pos_items.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    premix_id: Mapped[int | None] = mapped_column(ForeignKey("premixes.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    measure_id: Mapped[int | None] = mapped_column(ForeignKey("measures.id"))
