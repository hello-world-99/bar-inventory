"""Bomb glass and its lower line are 150 ml; Tito's comes in 1 l bottles (owner, agent-room reply 280)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-14

Data only. The two bomb-glass measures get 150 ml where nobody has set an amount yet, as 0020/0022.
BAR-TITOS was seeded as 750 ml bottles; the owner: the vodka is Tito's 1 l. The size changes only while the product
has no movements, document lines or count lines, the same rule as the product card (units_locked): stored figures
are in ml, so before anything was counted or received nothing else depends on the bottle size. A product that already
has history is left as it is (it would need a rescale like 0016).
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE measures SET amount = 150 WHERE code IN ('bomb_glass', 'bomb_glass_lower') AND amount IS NULL")
    op.execute(
        "UPDATE products p SET unit_size = 1000 WHERE p.sku = 'BAR-TITOS' AND p.unit = 'bottle' AND p.unit_size = 750"
        " AND NOT EXISTS (SELECT 1 FROM stock_movements m WHERE m.product_id = p.id)"
        " AND NOT EXISTS (SELECT 1 FROM stock_document_lines l WHERE l.product_id = p.id)"
        " AND NOT EXISTS (SELECT 1 FROM inventory_lines i WHERE i.product_id = p.id)"
    )


def downgrade() -> None:
    pass  # cannot tell it from values set by hand
