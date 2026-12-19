"""No venue name: the owner does not want one ("Удалить поле совсем", agent-room reply 424)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-20

settings.venue_name was not shown anywhere but in Settings, and Settings no longer had it (reply 420).
Downgrade adds the column back as it was in 0001 (varchar(128), not null, default 'My Bar'): the value that was
there is not restored; it is in the dump taken before the deploy.
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("settings", "venue_name")


def downgrade() -> None:
    op.add_column("settings", sa.Column("venue_name", sa.String(128), nullable=False, server_default="My Bar"))
