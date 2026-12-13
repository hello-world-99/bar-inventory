"""A cinder glass and a small Guinness glass are filled with about 100 ml (owner, agent-room replies 270-273)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-14

Data only, as 0020: the FILL measures get the amount poured where nobody has set one yet (a measure without an amount
is in no norm). The glasses themselves hold 0.3 l; the measure is what is poured into them.
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE measures SET amount = 100 WHERE code IN ('cinder_glass', 'guinness_glass') AND amount IS NULL")


def downgrade() -> None:
    pass  # cannot tell it from an amount set by hand
