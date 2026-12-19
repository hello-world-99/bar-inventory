"""Shopping list without stores: one list of items per site (owner, agent-room reply 380; plan 381, reviewer 382)

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-19

- shop_items.site_id from the item's store; the order is the old one, stores one after another
  (store order, then the item order within it), renumbered 1..n per site.
- Items of a hidden store become hidden items: they were not in the checklist and stay out of it.
- Two items of one site with the same name (case ignored): the later ones get " (Store)" appended, cut to fit
  varchar(100); if that is taken too, " (Store 2)", " (Store 3)", ... (reviewer, reply 382 U1).
- shop_marks.store_name (a snapshot) and shop_stores with the stores' notes are dropped: the owner chose (a),
  "the notes go" (reply 384).

Downgrade puts every site's items into one store "Items" (marks get store_name "Items"). It does NOT bring back
the old stores or their notes: the way back to them is the dump taken before the deploy.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

NAME_LEN = 100


def _unique_name(name: str, store: str, taken: set[str]) -> str:
    n = 1
    while True:
        suffix = f" ({store})" if n == 1 else f" ({store} {n})"
        candidate = name[: NAME_LEN - len(suffix)].rstrip() + suffix
        if candidate.lower() not in taken:
            return candidate
        n += 1


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column("shop_items", sa.Column("site_id", sa.Integer, nullable=True))
    op.execute("UPDATE shop_items i SET site_id = s.site_id FROM shop_stores s WHERE s.id = i.store_id")
    op.execute("UPDATE shop_items i SET is_active = false FROM shop_stores s WHERE s.id = i.store_id AND NOT s.is_active")
    op.execute("""
        WITH o AS (
            SELECT i.id, row_number() OVER (PARTITION BY s.site_id ORDER BY s.sort_order, s.id, i.sort_order, i.id) AS n
            FROM shop_items i JOIN shop_stores s ON s.id = i.store_id
        )
        UPDATE shop_items SET sort_order = o.n FROM o WHERE o.id = shop_items.id
    """)

    rows = bind.execute(sa.text(
        "SELECT i.id, i.site_id, i.name, s.name FROM shop_items i JOIN shop_stores s ON s.id = i.store_id "
        "ORDER BY i.site_id, i.sort_order, i.id")).all()
    taken: dict[int, set[str]] = {}
    for _, site_id, name, _ in rows:
        taken.setdefault(site_id, set()).add(name.lower())
    seen: dict[int, set[str]] = {}
    for item_id, site_id, name, store in rows:
        s = seen.setdefault(site_id, set())
        if name.lower() in s:  # a later item with a name already used in this site
            new = _unique_name(name, store, taken[site_id])
            taken[site_id].add(new.lower())
            bind.execute(sa.text("UPDATE shop_items SET name = :n WHERE id = :i"), {"n": new, "i": item_id})
            name = new
        s.add(name.lower())

    op.alter_column("shop_items", "site_id", nullable=False)
    op.create_foreign_key("fk_shop_items_site", "shop_items", "sites", ["site_id"], ["id"])
    op.drop_index("uq_shop_items_store_name", table_name="shop_items")
    op.create_index("uq_shop_items_site_name", "shop_items", ["site_id", sa.text("lower(name)")], unique=True)
    op.drop_column("shop_items", "store_id")
    op.drop_column("shop_marks", "store_name")
    op.drop_table("shop_stores")


def downgrade() -> None:
    op.create_table(
        "shop_stores",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_shop_stores_name"),
    )
    op.create_index("uq_shop_stores_site_name", "shop_stores", ["site_id", sa.text("lower(name)")], unique=True)
    op.execute("INSERT INTO shop_stores (site_id, name, sort_order) SELECT DISTINCT site_id, 'Items', 1 FROM shop_items")
    op.add_column("shop_items", sa.Column("store_id", sa.Integer, nullable=True))
    op.execute("UPDATE shop_items i SET store_id = s.id FROM shop_stores s WHERE s.site_id = i.site_id")
    op.alter_column("shop_items", "store_id", nullable=False)
    op.create_foreign_key("shop_items_store_id_fkey", "shop_items", "shop_stores", ["store_id"], ["id"])
    op.drop_index("uq_shop_items_site_name", table_name="shop_items")
    op.create_index("uq_shop_items_store_name", "shop_items", ["store_id", sa.text("lower(name)")], unique=True)
    op.drop_constraint("fk_shop_items_site", "shop_items", type_="foreignkey")
    op.drop_column("shop_items", "site_id")
    op.add_column("shop_marks", sa.Column("store_name", sa.String(64), nullable=False, server_default="Items"))
    op.alter_column("shop_marks", "store_name", server_default=None)
