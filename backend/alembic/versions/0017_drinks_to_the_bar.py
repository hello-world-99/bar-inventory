"""POS drinks belong to the bar (owner, agent-room reply 227: "drinks are the bar")

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-14

The live database was set up again on 2026-12-14 and the first POS report created every item on the kitchen (the
default then; 0015 makes it the bar). Every kitchen item whose norm has nothing from a kitchen category ('kitchen',
'food_ingredients') moves to the bar: the drinks, and dishes that have no norm yet - those write nothing off, and the
norm dialog suggests the kitchen as soon as kitchen products are put into their norm. Items with a kitchen norm stay.
The downgrade cannot tell which items were moved and leaves them.
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE pos_items i SET station = 'bar', updated_at = now()
        WHERE i.station = 'kitchen' AND NOT EXISTS (
            SELECT 1 FROM pos_item_components pc
            JOIN products p ON p.id = pc.product_id JOIN categories c ON c.id = p.category_id
            WHERE pc.pos_item_id = i.id AND c.code IN ('kitchen', 'food_ingredients'))
    """)


def downgrade() -> None:
    pass
