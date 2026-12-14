"""Bar recipes by drink name, offered as POS norms (agent-room replies 122-125)."""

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


def pos_item(db, code, name, station="kitchen") -> int:
    i = db.scalar(text("INSERT INTO pos_items (code, name, station) VALUES (:c, :n, :k) RETURNING id"), {"c": code, "n": name, "k": station})
    db.commit()
    return i


def seeded(db):
    recipes.seed_products(db, recipes.load())
    db.commit()


def as_lines(offer):
    """The body the norm dialog sends when "Use the recipe" is clicked."""
    def unit(x):
        return None if x["measure_id"] else ("ml" if x["premix_id"] else "wedge" if x["unit"] == "wedge" else x["base_unit"])
    return {"station": "bar", "lines": [{"product_id": x["product_id"], "premix_id": x["premix_id"], "qty": x["amount"],
                                             "measure_id": x["measure_id"], "qty_unit": unit(x)} for x in offer["lines"]]}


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
        ({**base, "drinks": [{"name": "X", "parts": [["vodka", "1 Cup!"]]}]}, "bad measure code"),
        ({**base, "drinks": [{"name": "X", "parts": [["vodka", "-1 oz"]]}]}, "positive"),
        ({**base, "drinks": base["drinks"] + [{"name": "screwdriver", "parts": [["vodka", "1 oz"]]}]}, "two recipes"),
        ({**base, "ingredients": {"x": {"base_unit": "cl"}}}, "base_unit"),
    ]:
        with pytest.raises(recipes.RecipeError, match=msg):
            recipes.parse_library(broken)


@pytest.mark.parametrize("name", ["recipes.example.json", "recipes.local.json"])
def test_shipped_recipe_files_are_valid(name, db):
    path = DATA / name
    if not path.exists():
        pytest.skip(f"{name} is not on this computer (kept out of git)")
    lib = recipes.parse_library(json.loads(path.read_text(encoding="utf-8")))
    assert lib.drinks
    cat = recipes.Catalog(db, lib)
    for d in lib.drinks:  # every measure and premix the file names exists (migration 0011)
        _, _, missing = recipes.resolve(db, lib, d, cat)
        assert not [m for m in missing if "does not exist" in m], (d.name, missing)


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
    seeded(db)
    assert db.scalar(select(Product).where(Product.sku == "BAR-LIME")).unit.value == "wedge"
    mule = pos_item(db, "002001", "Vodka Mule (glass)", station="skip")  # marked "no norm" before the recipes came
    pos_item(db, "002002", "Screwdriver")  # the lowball has no amount yet: not offered
    pos_item(db, "002003", "Jagerbomb")  # no recipe
    normed = pos_item(db, "002004", "vodka mule")  # already has a norm: not offered
    db.execute(text("INSERT INTO pos_item_components (pos_item_id, product_id, qty_base) "
                    "SELECT :i, id, 50 FROM products WHERE sku = 'BAR-VODKA'"), {"i": normed})
    db.commit()

    offers = client.get(f"{P}/pos-items/recipes", headers=staff_h)  # every role sees the offer, managers apply it
    assert offers.status_code == 200, offers.text
    [offer] = offers.json()
    assert (offer["pos_item_id"], offer["recipe"]) == (mule, "Vodka Mule")
    got = {c["product_sku"]: Decimal(c["qty_base"]) for c in offer["components"]}
    assert got == {"BAR-VODKA": Decimal(45), "BAR-GINGER-BEER": Decimal(120), "BAR-LIME": Decimal(1)}
    assert [(x["name"], Decimal(x["amount"]), x["measure_name"]) for x in offer["lines"]] == [
        ("Vodka", Decimal("1.5"), "oz"), ("Ginger beer", Decimal(120), None), ("Lime", Decimal(1), None)]

    r = client.put(f"{P}/pos-items/{mule}", json=as_lines(offer), headers=admin_h)
    assert r.status_code == 200, r.text
    assert r.json()["station"] == "bar"
    stored = db.scalars(select(PosItemComponent.qty_base).where(PosItemComponent.pos_item_id == mule)).all()
    assert sorted(stored) == [Decimal(1), Decimal(45), Decimal(120)]
    assert client.get(f"{P}/pos-items/recipes", headers=staff_h).json() == []  # has a norm now


def test_glasses_and_premixes_complete_a_recipe(client, db, admin_h, recipes_file):
    seeded(db)
    m = {x["code"]: x["id"] for x in client.get(f"{P}/measures", headers=admin_h).json()}
    mix = next(x["id"] for x in client.get(f"{P}/premixes", headers=admin_h).json() if x["code"] == "longtea_mix")
    pos_item(db, "002002", "Screwdriver")
    pos_item(db, "002005", "House Highball")
    assert client.get(f"{P}/pos-items/recipes", headers=admin_h).json() == []
    client.patch(f"{P}/measures/{m['lowball']}", json={"amount": "150"}, headers=admin_h)
    assert [o["recipe"] for o in client.get(f"{P}/pos-items/recipes", headers=admin_h).json()] == ["Screwdriver"]  # the premix is empty
    vodka = db.scalar(select(Product.id).where(Product.sku == "BAR-VODKA"))
    oj = db.scalar(select(Product.id).where(Product.sku == "BAR-ORANGE-JUICE"))
    client.put(f"{P}/premixes/{mix}", json={"parts": [{"product_id": vodka, "weight": "1"}, {"product_id": oj, "weight": "1"}]}, headers=admin_h)
    offers = {o["recipe"]: o for o in client.get(f"{P}/pos-items/recipes", headers=admin_h).json()}
    hb = {c["product_sku"]: Decimal(c["qty_base"]) for c in offers["House Highball"]["components"]}
    assert hb == {"BAR-VODKA": 30, "BAR-ORANGE-JUICE": 30, "BAR-GINGER-BEER": 150}  # 2 oz of a 1:1 mix + a lowball
    r = client.put(f"{P}/pos-items/{offers['House Highball']['pos_item_id']}", json=as_lines(offers["House Highball"]), headers=admin_h)
    assert r.status_code == 200, r.text
    assert [(x["name"], x["measure_name"]) for x in r.json()["lines"]] == [("Long tea mix", "oz"), ("Ginger beer", "Lowball")]


def test_a_recipe_needs_matching_units(client, db, admin_h, recipes_file):
    seeded(db)
    db.execute(text("UPDATE products SET base_unit = 'g', unit = 'kg', unit_size = 1000 WHERE sku = 'BAR-GINGER-BEER'"))  # kept in grams by hand
    db.commit()
    pos_item(db, "002001", "Vodka Mule")
    lib = recipes.load()
    _, _, missing = recipes.resolve(db, lib, lib.match("vodka mule"))
    assert missing == ["Ginger beer: 'ml' but the product is counted in kg"]
    assert client.get(f"{P}/pos-items/recipes", headers=admin_h).json() == []


def test_no_recipes_file_means_no_offers_and_a_broken_one_is_reported(client, db, admin_h, tmp_path, monkeypatch):
    monkeypatch.setenv("RECIPES_FILE", str(tmp_path / "missing.json"))
    pos_item(db, "002001", "Vodka Mule")
    assert client.get(f"{P}/pos-items/recipes", headers=admin_h).json() == []
    bad = tmp_path / "bad.json"
    bad.write_text('{"drinks": [{"name": "X"}]}', encoding="utf-8")
    monkeypatch.setenv("RECIPES_FILE", str(bad))
    r = client.get(f"{P}/pos-items/recipes", headers=admin_h)
    assert r.status_code == 500 and r.json()["detail"]["code"] == "recipes_invalid"


def test_the_owner_recipes_match_the_cocktails_already_sold():
    """The live POS names (reply 122) find their recipe in the owner's file."""
    path = DATA / "recipes.local.json"
    if not path.exists():
        pytest.skip("recipes.local.json is not on this computer (kept out of git)")
    lib = recipes.parse_library(json.loads(path.read_text(encoding="utf-8")))
    sold = ["AMF", "Cinderella", "Long Island Iced Tea", "Malibu Bay Breeze", "Moscow Mule", "Old Fashioned", "Sex on the Beach",
            "Whiskey Sour", "Lemon Drop", "Vegas Bomb", "Iron Mike", "Car Bomb", "Werther’s Original",
            # spirits, wine, Jagerbomb and juices (replies 299-305)
            "Jagerbomb", "Basil Hayden’s", "House Pick Gin Double", "Titos Double", "Chilean Sauvignon Blanc (Glass)",
            "Cranberry Juice", "Orange Juice"]
    assert {n: bool(lib.match(n)) for n in sold} == dict.fromkeys(sold, True)
    assert lib.match("Legend Guinness") is None  # the owner: leave it out (reply 290)


def test_offers_never_write(client, db, admin_h, recipes_file):
    """Listing offers never writes: an offer is applied only by saving the norm."""
    seeded(db)
    mule = pos_item(db, "002001", "Vodka Mule", station="skip")
    client.get(f"{P}/pos-items/recipes", headers=admin_h)
    db.expire_all()
    item = db.get(PosItem, mule)
    assert item.station == "skip" and item.components == [] and item.lines == []


def test_apply_sets_complete_recipes_on_items_without_a_norm(db, recipes_file):
    """`recipes apply` (reply 266): the bar is set up from the library in one go, as "Use recipe" would."""
    seeded(db)
    assert db.scalar(select(Product).where(Product.sku == "BAR-LIME")).place_kind.value == "bar"  # a food ingredient, kept at the bar
    mule = pos_item(db, "002001", "Vodka Mule")  # kitchen by mistake: the recipe puts it on the bar
    pos_item(db, "002002", "Screwdriver")  # the lowball has no amount: waits
    pos_item(db, "002003", "Jagerbomb")  # no recipe: not listed
    normed = pos_item(db, "002004", "vodka mule (old)")
    db.execute(text("INSERT INTO pos_item_components (pos_item_id, product_id, qty_base) "
                    "SELECT :i, id, 50 FROM products WHERE sku = 'BAR-VODKA'"), {"i": normed})
    db.commit()
    done, waiting = recipes.apply_norms(db, recipes.load())
    db.commit()
    assert done == ["Vodka Mule (002001) = Vodka Mule"]
    assert len(waiting) == 1 and waiting[0].startswith("Screwdriver (002002): ") and "amount not entered" in waiting[0]
    item = db.get(PosItem, mule)
    db.refresh(item)
    assert item.station.value == "bar" and sorted(c.qty_base for c in item.components) == [Decimal(1), Decimal(45), Decimal(120)]
    assert recipes.apply_norms(db, recipes.load())[0] == []  # a norm is never overwritten
