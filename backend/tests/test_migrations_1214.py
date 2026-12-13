"""Data migrations of 2026-12-14: burger meat packs of 100 g (0016) and POS drinks on the bar (0017)."""

import os
from decimal import Decimal

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from tests.conftest import BACKEND_DIR, TEST_DB_URL
from tests.test_posting import assert_journal_consistent, balance
from tests.test_sales import P, kitchen, stock_up, upload  # noqa: F401  (fixture)


def test_burger_meat_halves_and_drinks_move_to_the_bar(engine, db, client, admin_h, kitchen):
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    meat, loc = kitchen["KIT-BURGER-MEAT"], kitchen["loc"]
    try:
        # the live state before 0016/0017, made through the API of today's schema: packs of 200 g ...
        with engine.begin() as c:
            c.execute(text("UPDATE products SET unit_size = 200 WHERE id = :p"), {"p": meat})
        stock_up(client, admin_h, kitchen, {"KIT-BURGER-MEAT": 6400, "KIT-FRIES": 1000})  # "32 packs" of 200 g
        r = client.patch(f"{P}/products/{meat}", json={"location_mins": [{"location_id": loc, "min_stock_base": "800"}]}, headers=admin_h)
        assert r.status_code == 200, r.text
        inv = client.post(f"{P}/inventories", json={"location_id": loc}, headers=admin_h).json()
        r = client.put(f"{P}/inventories/{inv['id']}/lines/{meat}", json={"parts": [{"qty": "30", "qty_unit": "pack"}]}, headers=admin_h)
        assert r.status_code == 200, r.text
        assert client.post(f"{P}/inventories/{inv['id']}/complete", json={}, headers=admin_h).status_code == 200
        assert balance(db, meat, loc) == 6000
        assert upload(client, admin_h).status_code == 201
        command.downgrade(cfg, "0015")  # (0016 down leaves packs of 200 g alone: its guard wants 100 g)
        with engine.begin() as c:  # ... and every POS item on the kitchen
            c.execute(text("UPDATE pos_items SET station = 'kitchen'"))

        command.upgrade(cfg, "head")
        db.expire_all()
        with engine.connect() as c:
            assert c.scalar(text("SELECT unit_size FROM products WHERE id = :p"), {"p": meat}) == 100
            assert c.scalar(text("SELECT unit_size FROM products WHERE sku = 'KIT-PHILLY-MEAT'")) == 200  # Philly stays
            moves = c.execute(text("SELECT delta_base, balance_after FROM stock_movements WHERE product_id = :p ORDER BY id"), {"p": meat}).all()
            assert moves == [(Decimal(3200), Decimal(3200)), (Decimal(-200), Decimal(3000))]  # still 32 packs in, 30 counted
            line = c.execute(text("SELECT counted_base, expected_at_count_base FROM inventory_lines WHERE product_id = :p"), {"p": meat}).one()
            assert line == (Decimal(3000), Decimal(3200))
            assert c.scalar(text("SELECT min_stock_base FROM product_location_mins WHERE product_id = :p"), {"p": meat}) == 400
            stations = dict(c.execute(text("SELECT code, station::text FROM pos_items")).all())
        assert balance(db, meat, loc) == 3000 and balance(db, kitchen["KIT-FRIES"], loc) == 1000
        assert stations["001783"] == stations["001981"] == "kitchen"  # fries, Philly: kitchen norms
        assert sum(s == "bar" for s in stations.values()) == len(stations) - 6  # every item without a kitchen norm
        assert_journal_consistent(db)
    finally:
        command.upgrade(cfg, "head")
        engine.dispose()
