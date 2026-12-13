"""Each product lives in the bar or in the kitchen (owner, agent-room reply 238; reviewer, 239)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-14

products.place_kind: a bar product never goes into a kitchen and the other way round; posting refuses such a movement
(places outside the sites are free). Filled from the category: 'kitchen' and 'food_ingredients' are kitchen products,
everything else bar products. The migration stops instead of moving anything if some stock already lies in a place of
the other kind.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

KIND = pg.ENUM("bar", "kitchen", name="location_kind", create_type=False)


def upgrade() -> None:
    op.add_column("products", sa.Column("place_kind", KIND, nullable=True))
    op.execute("""
        UPDATE products p SET place_kind = CASE WHEN c.code IN ('kitchen', 'food_ingredients') THEN 'kitchen' ELSE 'bar' END::location_kind
        FROM categories c WHERE c.id = p.category_id
    """)
    # plain-SQL seeds (recipes: bar products) insert without it; the kitchen seed sets its products itself
    op.alter_column("products", "place_kind", nullable=False, server_default="bar")
    wrong = op.get_bind().execute(sa.text("""
        SELECT p.sku, l.name FROM stock_balances b JOIN products p ON p.id = b.product_id JOIN locations l ON l.id = b.location_id
        WHERE l.kind IS NOT NULL AND l.kind <> p.place_kind AND b.qty_base <> 0 ORDER BY p.sku, l.name
    """)).all()
    if wrong:
        raise RuntimeError("Stock lies in a place of the other kind, set those products' place by hand first: "
                           + ", ".join(f"{sku} at {name}" for sku, name in wrong))


def downgrade() -> None:
    op.drop_column("products", "place_kind")
