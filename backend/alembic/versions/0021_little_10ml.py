"""A "little" is a third of an oz, 10 ml (owner, agent-room reply 250)

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-14

Data only, as 0020: set where nobody has set an amount yet (a measure without an amount is in no norm).
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE measures SET amount = 10 WHERE code = 'little' AND amount IS NULL")


def downgrade() -> None:
    pass  # cannot tell it from an amount set by hand
