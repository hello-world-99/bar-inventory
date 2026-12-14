"""A POS report whose every place is ignored is closed without a write-off: status 'ignored' (owner, agent-room reply 299)

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-15

The day counts as done (pending days, re-upload) and its places can still be written off later by a correction.
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Usable only after this migration's transaction commits (env.py runs one transaction per migration), as 0010.
    op.execute("ALTER TYPE sales_import_status ADD VALUE IF NOT EXISTS 'ignored'")


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value. The old code could not close such a day, so it goes back to a draft (no
    # document, nothing in stock to undo); then the type is rebuilt with everything that compares the status.
    op.execute("DELETE FROM sales_import_usage WHERE import_id IN (SELECT id FROM sales_imports WHERE status = 'ignored')")
    op.execute("UPDATE sales_imports SET status = 'draft', closed_by = NULL, closed_at = NULL, post_request_id = NULL WHERE status = 'ignored'")
    op.execute("DROP INDEX uq_sales_imports_day_active")
    op.execute("DROP INDEX uq_sales_imports_content_active")
    op.execute("ALTER TABLE sales_imports DROP CONSTRAINT ck_sales_imports_posted")
    op.execute("ALTER TABLE sales_imports DROP CONSTRAINT ck_sales_imports_covered")
    op.execute("ALTER TABLE sales_imports ALTER COLUMN status DROP DEFAULT")
    op.execute("ALTER TYPE sales_import_status RENAME TO sales_import_status_old")
    op.execute("CREATE TYPE sales_import_status AS ENUM ('draft', 'posted', 'covered', 'voided')")
    op.execute("ALTER TABLE sales_imports ALTER COLUMN status TYPE sales_import_status USING status::text::sales_import_status")
    op.execute("ALTER TABLE sales_imports ALTER COLUMN status SET DEFAULT 'draft'")
    op.execute("DROP TYPE sales_import_status_old")
    op.execute("ALTER TABLE sales_imports ADD CONSTRAINT ck_sales_imports_posted CHECK (status <> 'posted' OR write_off_id IS NOT NULL)")
    op.execute("ALTER TABLE sales_imports ADD CONSTRAINT ck_sales_imports_covered CHECK (status <> 'covered' OR covered_inventory_id IS NOT NULL)")
    op.execute("CREATE UNIQUE INDEX uq_sales_imports_day_active ON sales_imports (site_id, sales_date) WHERE status <> 'voided'")
    op.execute("CREATE UNIQUE INDEX uq_sales_imports_content_active ON sales_imports (site_id, content_sha256) WHERE status <> 'voided'")
