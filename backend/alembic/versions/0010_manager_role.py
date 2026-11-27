"""Role 'manager': everything an admin can do except users and settings (owner, reply 110)

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-27
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Usable only after this migration's transaction commits (env.py runs one transaction per migration).
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'manager'")


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value: managers become staff (the safe side), then the type is rebuilt.
    op.execute("UPDATE users SET role = 'staff' WHERE role = 'manager'")
    op.execute("ALTER TYPE user_role RENAME TO user_role_old")
    op.execute("CREATE TYPE user_role AS ENUM ('admin', 'staff')")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE user_role USING role::text::user_role")
    op.execute("DROP TYPE user_role_old")
