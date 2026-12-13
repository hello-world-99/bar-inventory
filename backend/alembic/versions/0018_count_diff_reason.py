"""A reason for the difference of a counted line (owner, agent-room replies 221/231; reviewer, 222)

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-14

Count reports compare expected with counted per line; an admin or a manager writes why they differ. The reason only
explains: it never changes the stock or the adjustment of the count. Columns only, nothing else is touched.
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inventory_lines", sa.Column("diff_reason", sa.String(500), nullable=True))
    op.add_column("inventory_lines", sa.Column("diff_reason_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True))
    op.add_column("inventory_lines", sa.Column("diff_reason_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("inventory_lines", "diff_reason_at")
    op.drop_column("inventory_lines", "diff_reason_by")
    op.drop_column("inventory_lines", "diff_reason")
