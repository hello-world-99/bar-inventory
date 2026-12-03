"""Category area (kitchen / bar) and per-location minimums (agent-room replies 135-138)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-03

- categories.area: which part of the venue a category belongs to; the dashboard splits usage by it.
  Built-in categories get kitchen (kitchen, food_ingredients) or bar (alcohol, soft_drinks); the rest stay NULL.
- product_location_mins: an optional minimum of a product at one location, on top of products.min_stock_base.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

AREA = pg.ENUM("kitchen", "bar", name="category_area", create_type=False)


def upgrade() -> None:
    AREA.create(op.get_bind(), checkfirst=True)
    op.add_column("categories", sa.Column("area", AREA))
    op.execute("UPDATE categories SET area = 'kitchen' WHERE code IN ('kitchen', 'food_ingredients')")
    op.execute("UPDATE categories SET area = 'bar' WHERE code IN ('alcohol', 'soft_drinks')")
    op.create_table(
        "product_location_mins",
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("location_id", sa.Integer, sa.ForeignKey("locations.id"), primary_key=True),
        sa.Column("min_stock_base", sa.Numeric(14, 3), nullable=False),
        sa.CheckConstraint("min_stock_base > 0", name="ck_product_location_mins_positive"),
    )


def downgrade() -> None:
    op.drop_table("product_location_mins")
    op.drop_column("categories", "area")
    AREA.drop(op.get_bind(), checkfirst=True)
