"""Work hours (owner, agent-room replies 501, 507): a shift is one person's work at one site, from a start to an end.

Several shifts a day; one that runs past midnight belongs to the hours day it started in: hours have a day of their
own, from 12:00 (owner, reply 511), and the app's business day (settings, 06:00) is not used here. No breaks (owner, 507: "нет"): the hours are end - start. A person's shifts
never overlap (an exclusion constraint, so two saves at once cannot both pass). Deleted shifts stay, marked, and count
for nothing: the hours are the basis of pay, so their trace stays. Who added and who last changed a shift is kept;
the earlier times are not (owner, 507: no edit log).
"""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class WorkShift(Base):
    __tablename__ = "work_shifts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    business_date: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
