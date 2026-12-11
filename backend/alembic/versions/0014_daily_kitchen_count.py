"""Daily kitchen count (owner, agent-room replies 184-188, variant "v + comparison")

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11

- inventories.business_date: set for the evening count of a site's kitchen; one such count per kitchen and business
  day (cancelled ones aside). Ordinary counts keep it null.
- settings.usage_diff_pct: a product is red in the daily comparison when fact and the POS file differ by more than
  this percent (and by at least one unit of the product).
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inventories", sa.Column("business_date", sa.Date, nullable=True))
    op.create_index(
        "uq_inventories_daily", "inventories", ["location_id", "business_date"], unique=True,
        postgresql_where=sa.text("business_date IS NOT NULL AND status <> 'cancelled'"),
    )
    op.add_column("settings", sa.Column("usage_diff_pct", sa.SmallInteger, nullable=False, server_default="10"))


def downgrade() -> None:
    op.drop_column("settings", "usage_diff_pct")
    op.drop_index("uq_inventories_daily", table_name="inventories")
    op.drop_column("inventories", "business_date")
