"""Daily shopping checklist after the paper "Daily Shopping List - Songdo" (owner, agent-room replies 355-357)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-16

- shop_stores (per site: reply 358, variant (b)), shop_items: a list of their own, not linked to the stock catalog.
  Hidden, never deleted. A store name is unique within its site.
  shop_items.variants: the variant codes of an item (T/CZ); not empty exactly when mark_kind = 'variant'.
- shop_marks: one mark per item and business day (V = buy / X = skip, chosen variants, how many are left, a note),
  the names as they were when marked, and "bought". "Bought" only on a mark to buy; left_qty is checked in the API
  (it belongs to items of kind 'count').
- Not seeded: the owner fills each site's list (reply 358, "do not fill"). The paper's list is ready in
  app/services/shopping_seed.py for when the owner names its site.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

KIND = pg.ENUM("check", "variant", "count", name="shop_mark_kind", create_type=False)
STATUS = pg.ENUM("buy", "skip", name="shop_mark_status", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    KIND.create(bind, checkfirst=True)
    STATUS.create(bind, checkfirst=True)

    op.create_table(
        "shop_stores",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_shop_stores_name"),
    )
    op.create_index("uq_shop_stores_site_name", "shop_stores", ["site_id", sa.text("lower(name)")], unique=True)

    op.create_table(
        "shop_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("store_id", sa.Integer, sa.ForeignKey("shop_stores.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("mark_kind", KIND, nullable=False, server_default="check"),
        sa.Column("variants", pg.ARRAY(sa.String(16)), nullable=False, server_default="{}"),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_shop_items_name"),
        sa.CheckConstraint("(mark_kind = 'variant') = (cardinality(variants) > 0)", name="ck_shop_items_variants"),
    )
    op.create_index("uq_shop_items_store_name", "shop_items", ["store_id", sa.text("lower(name)")], unique=True)

    op.create_table(
        "shop_marks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("business_date", sa.Date, nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("shop_items.id"), nullable=False),
        sa.Column("status", STATUS, nullable=False),
        sa.Column("variants", pg.ARRAY(sa.String(16)), nullable=False, server_default="{}"),
        sa.Column("left_qty", sa.Numeric(12, 3)),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("item_name", sa.String(100), nullable=False),
        sa.Column("store_name", sa.String(64), nullable=False),
        sa.Column("marked_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("bought_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("bought_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("business_date", "item_id", name="uq_shop_marks_day_item"),
        sa.CheckConstraint("bought_at IS NULL OR status = 'buy'", name="ck_shop_marks_bought_to_buy"),
        sa.CheckConstraint("(bought_at IS NULL) = (bought_by IS NULL)", name="ck_shop_marks_bought_by"),
        sa.CheckConstraint("left_qty IS NULL OR left_qty >= 0", name="ck_shop_marks_left_qty"),
    )
    op.create_index("ix_shop_marks_item_day", "shop_marks", ["item_id", "business_date"])


def downgrade() -> None:
    op.drop_table("shop_marks")
    op.drop_table("shop_items")
    op.drop_table("shop_stores")
    bind = op.get_bind()
    STATUS.drop(bind, checkfirst=True)
    KIND.drop(bind, checkfirst=True)
