"""A dash is 1 ml (owner, agent-room reply 245)

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-14

Data only: the dash measure gets 1 ml where nobody has set an amount yet. Draft POS days follow at once; days already
written off keep what they wrote off.
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE measures SET amount = 1 WHERE code = 'dash' AND amount IS NULL")


def downgrade() -> None:
    pass  # cannot tell a dash set here from one set by hand
