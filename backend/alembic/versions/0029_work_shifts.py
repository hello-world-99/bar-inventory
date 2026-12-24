"""Work hours: shifts (owner, agent-room replies 501, 507; plan 504 with the reviewer's corrections 505)

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-24

- work_shifts: one person's shift at one site, start and end (timestamptz), its business day (the day it started in,
  the day starting at settings.business_day_starts_at), a note. No breaks (owner, 507).
- A person's shifts do not overlap: an exclusion constraint over tstzrange(started_at, ended_at) for the shifts not
  deleted, so two saves at the same moment cannot both pass (reviewer, 505). Needs btree_gist (for user_id WITH =);
  it is a trusted extension, the database owner creates it. Downgrade leaves the extension: other objects may use it.
- Deleted shifts stay (deleted_at, deleted_by): hours are the basis of pay. Who added and who last changed a shift.
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "work_shifts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("business_date", sa.Date, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("ended_at > started_at", name="ck_work_shifts_positive"),
        sa.CheckConstraint("ended_at - started_at <= interval '16 hours'", name="ck_work_shifts_max_length"),
        sa.CheckConstraint("(updated_at IS NULL) = (updated_by IS NULL)", name="ck_work_shifts_updated_by"),
        sa.CheckConstraint("(deleted_at IS NULL) = (deleted_by IS NULL)", name="ck_work_shifts_deleted_by"),
    )
    op.execute(
        "ALTER TABLE work_shifts ADD CONSTRAINT ex_work_shifts_overlap "
        "EXCLUDE USING gist (user_id WITH =, tstzrange(started_at, ended_at) WITH &&) WHERE (deleted_at IS NULL)"
    )
    op.create_index("ix_work_shifts_day", "work_shifts", ["business_date"])


def downgrade() -> None:
    op.drop_table("work_shifts")
