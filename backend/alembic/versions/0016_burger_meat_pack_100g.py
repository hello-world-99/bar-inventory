"""Burger meat: one pack is 100 g (owner, agent-room replies 219-223, variant b)

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-14

KIT-BURGER-MEAT was set up as packs of 200 g. The owner: a pack is 100 g, and what was entered as 32 packs is 32
packs = 3200 g. Quantities were typed in packs and stored in grams, so every stored gram figure of this product is
halved (and costs per gram doubled), keeping the pack counts: movements and their running balances, document lines,
balances, count lines, minimums. Norms and POS usage are real grams per sold item and stay. The append-only trigger of
stock_movements is switched off for this one product update only. Nothing happens when the product is not there.
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

SKU = "KIT-BURGER-MEAT"


def _scale(size_from: int, size_to: int) -> None:
    f = f"{size_to}.0 / {size_from}"  # grams per pack: new / old
    pid = f"(SELECT id FROM products WHERE sku = '{SKU}' AND unit = 'pack' AND unit_size = {size_from})"
    op.execute("ALTER TABLE stock_movements DISABLE TRIGGER trg_stock_movements_append_only")
    op.execute("ALTER TABLE stock_document_lines DISABLE TRIGGER trg_stock_document_lines_draft_only")
    op.execute(f"UPDATE stock_movements SET delta_base = delta_base * {f}, balance_after = balance_after * {f}, "
               f"unit_cost_base = unit_cost_base / ({f}) WHERE product_id IN {pid}")
    op.execute(f"UPDATE stock_document_lines SET qty_base = qty_base * {f}, unit_cost_base = unit_cost_base / ({f}) "
               f"WHERE product_id IN {pid}")
    op.execute("ALTER TABLE stock_document_lines ENABLE TRIGGER trg_stock_document_lines_draft_only")
    op.execute("ALTER TABLE stock_movements ENABLE TRIGGER trg_stock_movements_append_only")
    op.execute(f"UPDATE stock_balances SET qty_base = qty_base * {f} WHERE product_id IN {pid}")
    op.execute(f"UPDATE inventory_lines SET expected_at_start_base = expected_at_start_base * {f}, "
               f"counted_base = counted_base * {f}, expected_at_count_base = expected_at_count_base * {f}, "
               f"unit_cost_base = unit_cost_base / ({f}) WHERE product_id IN {pid}")
    op.execute(f"UPDATE product_location_mins SET min_stock_base = min_stock_base * {f} WHERE product_id IN {pid}")
    op.execute(f"UPDATE products SET min_stock_base = min_stock_base * {f}, unit_size = {size_to} WHERE id IN {pid}")


def upgrade() -> None:
    _scale(200, 100)


def downgrade() -> None:
    _scale(100, 200)
