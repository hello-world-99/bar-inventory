"""A POS item first seen in a report is a bar item by default (agent-room replies 216-218)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-14

Items are created by the upload of a POS (Excel) report with the server default of pos_items.station. It was
'kitchen', so every new drink (beer, whisky, cocktails) landed on the kitchen; most items of the owner's reports are
drinks and food is set up by hand with a norm anyway. Only the default changes: existing items keep their station.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("pos_items", "station", server_default="bar")


def downgrade() -> None:
    op.alter_column("pos_items", "station", server_default="kitchen")
