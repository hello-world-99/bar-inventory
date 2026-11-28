"""Bar norms (agent-room replies 122-125): wedges, measures and glasses, premixes, norm lines

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29

- product_unit 'wedge' (base pcs, size 1) and products.piece_weight_g: lemons and limes are counted in wedges,
  grams are converted by the weight of a wedge, editable at any time (the base stays wedges);
- measures: glasses (ml for FILL) and small measures (oz, dash, tsp, ...), amounts entered in the UI;
- premixes: e.g. the long tea mix = vodka + rum + tequila, parts by weight;
- pos_item_norm_lines: what a norm is made of ("Coke x 1 Cinder glass", "Long tea mix x 2 oz"). The components
  (product, qty_base) that the write-off reads are recalculated from them; existing norms become lines 1:1.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from app.services import bar_seed

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# ck_products_unit_combo of 0005; new enum values are compared as text (not usable as literals in this transaction)
UNIT_COMBO = (
    "(unit = 'ml'     AND base_unit = 'ml'  AND unit_size = 1)"
    " OR (unit = 'l'      AND base_unit = 'ml'  AND unit_size = 1000)"
    " OR (unit = 'bottle' AND base_unit = 'ml')"
    " OR (unit = 'g'      AND base_unit = 'g'   AND unit_size = 1)"
    " OR (unit = 'kg'     AND base_unit = 'g'   AND unit_size = 1000)"
    " OR (unit = 'pcs'    AND base_unit = 'pcs' AND unit_size = 1)"
    " OR (unit::text = 'pack' AND base_unit = 'g')"
)
WEDGE = " OR (unit::text = 'wedge' AND base_unit = 'pcs' AND unit_size = 1)"



def upgrade() -> None:
    op.execute("ALTER TYPE product_unit ADD VALUE IF NOT EXISTS 'wedge'")
    op.drop_constraint("ck_products_unit_combo", "products", type_="check")
    op.create_check_constraint("ck_products_unit_combo", "products", UNIT_COMBO + WEDGE)
    op.add_column("products", sa.Column("piece_weight_g", sa.Numeric(10, 3)))
    op.create_check_constraint("ck_products_piece_weight", "products", "piece_weight_g IS NULL OR piece_weight_g > 0")

    kind = pg.ENUM("glass", "measure", name="measure_kind")
    kind.create(op.get_bind())
    op.create_table(
        "measures",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("kind", pg.ENUM(name="measure_kind", create_type=False), nullable=False),
        sa.Column("base_unit", pg.ENUM(name="base_unit", create_type=False), nullable=False),
        sa.Column("amount", sa.Numeric(14, 3)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount IS NULL OR amount > 0", name="ck_measures_amount"),
        sa.CheckConstraint("kind = 'measure' OR base_unit = 'ml'", name="ck_measures_glass_ml"),
    )
    op.create_table(
        "premixes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "premix_parts",
        sa.Column("premix_id", sa.Integer, sa.ForeignKey("premixes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id"), primary_key=True),
        sa.Column("weight", sa.Numeric(10, 3), nullable=False),
        sa.CheckConstraint("weight > 0", name="ck_premix_parts_weight"),
    )
    op.create_table(
        "pos_item_norm_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pos_item_id", sa.Integer, sa.ForeignKey("pos_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id")),
        sa.Column("premix_id", sa.Integer, sa.ForeignKey("premixes.id")),
        sa.Column("amount", sa.Numeric(14, 3), nullable=False),
        sa.Column("measure_id", sa.Integer, sa.ForeignKey("measures.id")),
        sa.CheckConstraint("amount > 0", name="ck_norm_lines_amount"),
        sa.CheckConstraint("(product_id IS NULL) <> (premix_id IS NULL)", name="ck_norm_lines_one_ingredient"),
        sa.UniqueConstraint("pos_item_id", "line_no", name="uq_norm_lines_no"),
    )
    op.create_index("ix_norm_lines_measure", "pos_item_norm_lines", ["measure_id"])
    op.create_index("ix_norm_lines_premix", "pos_item_norm_lines", ["premix_id"])

    conn = op.get_bind()
    bar_seed.seed(conn)
    # every existing norm becomes its own definition: one line per component, in base units
    conn.execute(sa.text(
        "INSERT INTO pos_item_norm_lines (pos_item_id, line_no, product_id, amount) "
        "SELECT pos_item_id, row_number() OVER (PARTITION BY pos_item_id ORDER BY product_id), product_id, qty_base "
        "FROM pos_item_components"
    ))


def downgrade() -> None:
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM products WHERE unit::text = 'wedge'")):
        raise RuntimeError("Products counted in wedges exist: change their unit before downgrading")
    op.drop_table("pos_item_norm_lines")  # components stay as they are
    op.drop_table("premix_parts")
    op.drop_table("premixes")
    op.drop_table("measures")
    op.execute("DROP TYPE measure_kind")
    op.drop_constraint("ck_products_piece_weight", "products", type_="check")
    op.drop_column("products", "piece_weight_g")
    op.drop_constraint("ck_products_unit_combo", "products", type_="check")
    # PostgreSQL cannot drop an enum value: rebuild the type without 'wedge'
    op.execute("ALTER TYPE product_unit RENAME TO product_unit_old")
    op.execute("CREATE TYPE product_unit AS ENUM ('pcs', 'bottle', 'l', 'ml', 'kg', 'g', 'pack')")
    op.execute("ALTER TABLE products ALTER COLUMN unit TYPE product_unit USING unit::text::product_unit")
    op.execute("DROP TYPE product_unit_old")
    op.create_check_constraint("ck_products_unit_combo", "products", UNIT_COMBO)
