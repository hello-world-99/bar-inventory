from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.models import BaseUnit, MeasureKind

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


class MeasureOut(BaseModel):
    id: int
    code: str
    name: str
    kind: MeasureKind
    base_unit: BaseUnit
    amount: Decimal | None
    used_in: int  # POS items whose norm uses it
    updated_at: datetime


class MeasureCreate(BaseModel):
    name: Name
    kind: MeasureKind
    base_unit: BaseUnit = BaseUnit.ml  # a glass is always ml
    amount: Amount | None = None


class MeasureUpdate(BaseModel):
    name: Name | None = None
    amount: Amount | None = None  # explicit null clears it (refused while a norm uses it)


class PremixPartIO(BaseModel):
    product_id: int
    weight: Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=3)] = Decimal(1)


class PremixPartOut(PremixPartIO):
    product_name: str


class PremixOut(BaseModel):
    id: int
    code: str
    name: str
    parts: list[PremixPartOut]
    used_in: int
    updated_at: datetime


class PremixIn(BaseModel):
    name: Name | None = None
    parts: list[PremixPartIO] | None = Field(default=None, max_length=20)
