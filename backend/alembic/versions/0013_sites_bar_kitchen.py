"""Sites (HQ, C2), each with its own bar and kitchen; POS reports per site, split by the item's station
(owner, agent-room replies 146-152)

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-11

- sites; locations.site_id + locations.kind (bar | kitchen): a location of a site is one of its places. One active
  bar and one active kitchen per site (partial unique index), so a POS report knows where each part goes.
- Existing locations: the one with more products in stock (then more movements, then the smaller id) becomes the
  kitchen of HQ, the next one the kitchen of C2 - renamed in place, the same id, so every document, count, POS day
  and minimum stays where it is (reply 149: "the bigger one is HQ, the smaller one C2"). The bars are new and empty.
  An empty database gets HQ and C2 with an empty bar and kitchen each. A third and further locations stay without
  a site.
- pos_items.station (kitchen | bar | skip) replaces not_kitchen: "not kitchen" items become bar items (reply 151,
  question 1, advice (a)); items with a norm go to the bar when most of their products are in bar categories.
- sales_imports.site_id (chosen at upload): one active report per site and day, the same sales once per site.
  sales_import_usage.location_id: where each written-off part went (the report's location for the old days).
- categories.area is dropped: usage is per place now (reply 149). A downgrade restores the column empty for user
  categories and with the built-in values for the seeded ones; values typed by hand are lost.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

KIND = pg.ENUM("bar", "kitchen", name="location_kind", create_type=False)
STATION = pg.ENUM("kitchen", "bar", "skip", name="pos_station", create_type=False)
AREA = pg.ENUM("kitchen", "bar", name="category_area", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    KIND.create(bind, checkfirst=True)
    STATION.create(bind, checkfirst=True)

    op.create_table(
        "sites",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_sites_name", "sites", [sa.text("lower(name)")], unique=True)
    op.add_column("locations", sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id")))
    op.add_column("locations", sa.Column("kind", KIND))
    op.create_check_constraint("ck_locations_site_kind", "locations", "(site_id IS NULL) = (kind IS NULL)")
    op.create_index("uq_locations_site_kind_active", "locations", ["site_id", "kind"], unique=True,
                    postgresql_where=sa.text("is_active AND site_id IS NOT NULL"))

    # --- existing locations -> kitchens of HQ and C2 (bigger first)
    ranked = bind.execute(sa.text("""
        SELECT l.id FROM locations l
        ORDER BY (SELECT count(*) FROM stock_balances b WHERE b.location_id = l.id AND b.qty_base > 0) DESC,
                 (SELECT count(*) FROM stock_movements m WHERE m.location_id = l.id) DESC,
                 l.id
        LIMIT 2
    """)).scalars().all()
    for i, site in enumerate(("HQ", "C2")):
        site_id = bind.execute(sa.text("INSERT INTO sites (name) VALUES (:n) RETURNING id"), {"n": site}).scalar_one()
        if i < len(ranked):
            # the old location may be inactive: it keeps its state, the new places are active
            bind.execute(sa.text("UPDATE locations SET site_id = :s, kind = 'kitchen', name = :n WHERE id = :id"),
                         {"s": site_id, "n": f"{site} Kitchen", "id": ranked[i]})
        else:
            bind.execute(sa.text("INSERT INTO locations (name, description, is_active, site_id, kind) VALUES (:n, '', true, :s, 'kitchen')"),
                         {"n": f"{site} Kitchen", "s": site_id})
        bind.execute(sa.text("INSERT INTO locations (name, description, is_active, site_id, kind) VALUES (:n, '', true, :s, 'bar')"),
                     {"n": f"{site} Bar", "s": site_id})

    # --- POS item station
    op.add_column("pos_items", sa.Column("station", STATION, nullable=False, server_default="kitchen"))
    op.execute("UPDATE pos_items SET station = 'bar' WHERE not_kitchen")
    op.execute("""
        UPDATE pos_items i SET station = 'bar'
        WHERE NOT i.not_kitchen AND (
            SELECT count(*) FILTER (WHERE c.area = 'bar') * 2 > count(*)
            FROM pos_item_components pc JOIN products p ON p.id = pc.product_id JOIN categories c ON c.id = p.category_id
            WHERE pc.pos_item_id = i.id)
    """)
    op.drop_column("pos_items", "not_kitchen")

    # --- POS reports per site
    op.add_column("sales_imports", sa.Column("site_id", sa.Integer, sa.ForeignKey("sites.id")))
    op.execute("UPDATE sales_imports s SET site_id = l.site_id FROM locations l WHERE l.id = s.location_id")
    op.execute("UPDATE sales_imports SET site_id = (SELECT min(id) FROM sites) WHERE site_id IS NULL")  # drafts, voided: HQ
    op.alter_column("sales_imports", "site_id", nullable=False)
    op.drop_index("uq_sales_imports_day_active", table_name="sales_imports")
    op.drop_index("uq_sales_imports_content_active", table_name="sales_imports")
    op.create_index("uq_sales_imports_day_active", "sales_imports", ["site_id", "sales_date"], unique=True,
                    postgresql_where=sa.text("status <> 'voided'"))
    op.create_index("uq_sales_imports_content_active", "sales_imports", ["site_id", "content_sha256"], unique=True,
                    postgresql_where=sa.text("status <> 'voided'"))
    op.create_index("ix_sales_imports_site_date", "sales_imports", ["site_id", "sales_date"])
    # posted / covered keep their location check: location_id stays for the days written off at one location
    op.drop_constraint("ck_sales_imports_posted", "sales_imports")
    op.drop_constraint("ck_sales_imports_covered", "sales_imports")
    op.create_check_constraint("ck_sales_imports_posted", "sales_imports", "status <> 'posted' OR write_off_id IS NOT NULL")
    op.create_check_constraint("ck_sales_imports_covered", "sales_imports", "status <> 'covered' OR covered_inventory_id IS NOT NULL")

    op.add_column("sales_import_usage", sa.Column("location_id", sa.Integer, sa.ForeignKey("locations.id")))
    op.execute("UPDATE sales_import_usage u SET location_id = s.location_id FROM sales_imports s WHERE s.id = u.import_id")
    op.alter_column("sales_import_usage", "location_id", nullable=False)

    op.drop_column("categories", "area")
    AREA.drop(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    AREA.create(bind, checkfirst=True)
    op.add_column("categories", sa.Column("area", AREA))
    op.execute("UPDATE categories SET area = 'kitchen' WHERE code IN ('kitchen', 'food_ingredients')")
    op.execute("UPDATE categories SET area = 'bar' WHERE code IN ('alcohol', 'soft_drinks')")

    op.drop_column("sales_import_usage", "location_id")
    op.drop_constraint("ck_sales_imports_posted", "sales_imports")
    op.drop_constraint("ck_sales_imports_covered", "sales_imports")
    op.create_check_constraint("ck_sales_imports_posted", "sales_imports",
                               "status <> 'posted' OR (write_off_id IS NOT NULL AND location_id IS NOT NULL)")
    op.create_check_constraint("ck_sales_imports_covered", "sales_imports",
                               "status <> 'covered' OR (covered_inventory_id IS NOT NULL AND location_id IS NOT NULL)")
    op.drop_index("ix_sales_imports_site_date", table_name="sales_imports")
    op.drop_index("uq_sales_imports_day_active", table_name="sales_imports")
    op.drop_index("uq_sales_imports_content_active", table_name="sales_imports")
    op.create_index("uq_sales_imports_day_active", "sales_imports", ["sales_date"], unique=True,
                    postgresql_where=sa.text("status <> 'voided'"))
    op.create_index("uq_sales_imports_content_active", "sales_imports", ["content_sha256"], unique=True,
                    postgresql_where=sa.text("status <> 'voided'"))
    op.drop_column("sales_imports", "site_id")

    op.add_column("pos_items", sa.Column("not_kitchen", sa.Boolean, nullable=False, server_default=sa.false()))
    op.execute("UPDATE pos_items SET not_kitchen = true WHERE station <> 'kitchen' AND NOT EXISTS "
               "(SELECT 1 FROM pos_item_components c WHERE c.pos_item_id = pos_items.id)")
    op.drop_column("pos_items", "station")

    # places nothing refers to (the bars made by the upgrade, if unused) go; the rest stay as plain locations
    op.execute("""
        DELETE FROM locations l WHERE l.site_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM stock_balances x WHERE x.location_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM stock_movements x WHERE x.location_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM stock_document_lines x WHERE l.id IN (x.location_from_id, x.location_to_id))
          AND NOT EXISTS (SELECT 1 FROM inventories x WHERE x.location_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM product_location_mins x WHERE x.location_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM sales_imports x WHERE x.location_id = l.id)
    """)
    op.drop_index("uq_locations_site_kind_active", table_name="locations")
    op.drop_constraint("ck_locations_site_kind", "locations")
    op.drop_column("locations", "kind")
    op.drop_column("locations", "site_id")
    op.drop_table("sites")
    STATION.drop(bind, checkfirst=True)
    KIND.drop(bind, checkfirst=True)
