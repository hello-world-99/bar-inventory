"""Bar recipes by drink name, offered as POS norms (agent-room reply 122)."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.models import PosItem, PosItemComponent, Product
from app.services import recipes

P = "/api/v1"
DATA = Path(recipes.__file__).resolve().parent.parent / "data"


@pytest.fixture
def recipes_file(tmp_path, monkeypatch):
    path = tmp_path / "recipes.json"
    path.write_text((DATA / "recipes.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("RECIPES_FILE", str(path))
    return path


def pos_item(db, code, name, not_kitchen=False) -> int:
    i = db.scalar(text("INSERT INTO pos_items (code, name, not_kitchen) VALUES (:c, :n, :k) RETURNING id"), {"c": code, "n": name, "k": not_kitchen})
    db.commit()
    return i


def test_names_match_despite_case_quotes_and_ampersands():
    n = recipes.normalize
    assert n("Werther’s Original") == n("Werthers original") == "werthers original"
    assert n("Dark&Stormy") == n("dark and  stormy") == n("Dark & Stormy")
    assert n("Jane's Addiction") == n("Jane’s addiction")
    assert n("Long Island Iced Tea") != n("Long island ice tea")  # different words: that is what aliases are for


def test_the_library_rejects_broken_data():
    base = json.loads((DATA / "recipes.example.json").read_text(encoding="utf-8"))
    recipes.parse_library(base)  # the example itself is valid
    for broken, msg in [
        ({**base, "drinks": [{"name": "X", "parts": [["gin", "1 oz"]]}]}, "unknown ingredient"),
        ({**base, "drinks": [{"name": "X", "parts": [["vodka", "1 cup"]]}]}, "unknown measure"),
        ({**base, "drinks": [{"name": "X", "parts": [["vodka", "-1 oz"]]}]}, "positive"),
        ({**base, "drinks": base["drinks"] + [{"name": "screwdriver", "parts": [["vodka", "1 oz"]]}]}, "two recipes"),
        ({**base, "measures": {"oz": ["cl", 3]}}, "measure oz"),
    ]:
        with pytest.raises(recipes.RecipeError, match=msg):
            recipes.parse_library(broken)


@pytest.mark.parametrize("name", ["recipes.example.json", "recipes.local.json"])
def test_shipped_recipe_files_are_valid(name):
    path = DATA / name
    if not path.exists():
        pytest.skip(f"{name} is not on this computer (kept out of git)")
    lib = recipes.parse_library(json.loads(path.read_text(encoding="utf-8")))
    assert lib.drinks


def test_seed_creates_only_complete_products_once(db, recipes_file):
    data = json.loads(recipes_file.read_text(encoding="utf-8"))
    data["ingredients"]["vodka"]["size"] = None  # size unknown: skipped
    data["ingredients"]["lime"]["sku"] = None  # which product unknown: skipped
    recipes_file.write_text(json.dumps(data), encoding="utf-8")
    lib = recipes.load()
    created, skipped = recipes.seed_products(db, lib)
    db.commit()
    assert sorted(created) == ["Ginger beer (BAR-GINGER-BEER)", "Orange juice (BAR-ORANGE-JUICE)"]
    assert sorted(skipped) == ["Lime: which product?", "Vodka: size unknown"]
    oj = db.scalar(select(Product).where(Product.sku == "BAR-ORANGE-JUICE"))
    assert (oj.unit.value, oj.base_unit.value, oj.unit_size) == ("l", "ml", Decimal(1000))
    assert recipes.seed_products(db, lib)[0] == []  # idempotent


def test_a_complete_recipe_is_offered_by_name_and_saved_as_the_norm(client, db, admin_h, staff_h, recipes_file):
    recipes.seed_products(db, recipes.load())
    db.commit()
    mule = pos_item(db, "002001", "Vodka Mule (glass)", not_kitchen=True)  # marked "no norm" before the recipes came
    pos_item(db, "002002", "Screwdriver")  # FILL amount unknown: not offered
    pos_item(db, "002003", "Jagerbomb")  # no recipe
    normed = pos_item(db, "002004", "vodka mule")  # already has a norm: not offered
    db.execute(text("INSERT INTO pos_item_components (pos_item_id, product_id, qty_base) "
                    "SELECT :i, id, 50 FROM products WHERE sku = 'BAR-VODKA'"), {"i": normed})
    db.commit()

    offers = client.get(f"{P}/pos-items/recipes", headers=staff_h)  # every role sees the offer, managers apply it
    assert offers.status_code == 200, offers.text
    [offer] = offers.json()
    assert (offer["pos_item_id"], offer["recipe"]) == (mule, "Vodka Mule")
    got = {c["product_sku"]: (Decimal(c["qty_base"]), c["base_unit"]) for c in offer["components"]}
    assert got == {"BAR-VODKA": (Decimal(45), "ml"), "BAR-GINGER-BEER": (Decimal(120), "ml"), "BAR-LIME": (Decimal("0.125"), "pcs")}

    body = {"not_kitchen": False, "components": [{"product_id": c["product_id"], "qty": c["qty_base"], "qty_unit": c["base_unit"]}
                                                 for c in offer["components"]]}
    r = client.put(f"{P}/pos-items/{mule}", json=body, headers=admin_h)
    assert r.status_code == 200, r.text
    assert r.json()["not_kitchen"] is False
    stored = db.scalars(select(PosItemComponent.qty_base).where(PosItemComponent.pos_item_id == mule)).all()
    assert sorted(stored) == [Decimal("0.125"), Decimal(45), Decimal(120)]
    assert client.get(f"{P}/pos-items/recipes", headers=staff_h).json() == []  # has a norm now


def test_a_recipe_needs_matching_units_and_every_amount(client, db, admin_h, recipes_file):
    recipes.seed_products(db, recipes.load())
    db.execute(text("UPDATE products SET base_unit = 'g', unit = 'kg', unit_size = 1000 WHERE sku = 'BAR-GINGER-BEER'"))  # kept in grams by hand
    db.commit()
    pos_item(db, "002001", "Vodka Mule")
    lib = recipes.load()
    _, missing = recipes.resolve(db, lib, lib.match("vodka mule"))
    assert missing == ["Ginger beer: ml is in ml, the product in g"]
    assert client.get(f"{P}/pos-items/recipes", headers=admin_h).json() == []


def test_no_recipes_file_means_no_offers_and_a_broken_one_is_reported(client, db, admin_h, tmp_path, monkeypatch):
    monkeypatch.setenv("RECIPES_FILE", str(tmp_path / "missing.json"))
    pos_item(db, "002001", "Vodka Mule")
    assert client.get(f"{P}/pos-items/recipes", headers=admin_h).json() == []
    bad = tmp_path / "bad.json"
    bad.write_text('{"drinks": [{"name": "X"}]}', encoding="utf-8")
    monkeypatch.setenv("RECIPES_FILE", str(bad))
    r = client.get(f"{P}/pos-items/recipes", headers=admin_h)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "recipes_invalid"


def test_the_owner_recipes_match_the_cocktails_already_sold():
    """The live POS names (reply 122) find their recipe in the owner's file."""
    path = DATA / "recipes.local.json"
    if not path.exists():
        pytest.skip("recipes.local.json is not on this computer (kept out of git)")
    lib = recipes.parse_library(json.loads(path.read_text(encoding="utf-8")))
    sold = ["AMF", "Cinderella", "Long Island Iced Tea", "Malibu Bay Breeze", "Moscow Mule", "Old Fashioned", "Sex on the Beach",
            "Whiskey Sour", "Lemon Drop", "Vegas Bomb", "Iron Mike", "Car Bomb", "Werther’s Original"]
    assert {n: bool(lib.match(n)) for n in sold} == dict.fromkeys(sold, True)
    assert lib.match("Jagerbomb") is None  # no recipe from the owner


def test_pos_item_table_unchanged_by_offers(client, db, admin_h, recipes_file):
    """Listing offers never writes: an offer is applied only by saving the norm."""
    recipes.seed_products(db, recipes.load())
    db.commit()
    mule = pos_item(db, "002001", "Vodka Mule", not_kitchen=True)
    client.get(f"{P}/pos-items/recipes", headers=admin_h)
    db.expire_all()
    item = db.get(PosItem, mule)
    assert item.not_kitchen is True and item.components == []
