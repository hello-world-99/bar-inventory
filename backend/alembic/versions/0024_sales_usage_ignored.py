"""A place of a POS report can be left out when it is written off: "ignore bar / kitchen" (owner, agent-room reply 288)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-15

The snapshot of a closed report keeps the usage of the ignored place, marked `ignored`: it is shown in the report but
not written off, and a correction of the report can write it off later. A column only; every existing row is false.
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_import_usage", sa.Column("ignored", sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("sales_import_usage", "ignored")
