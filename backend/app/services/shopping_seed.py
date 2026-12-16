"""Stores and items of the paper "Daily Shopping List - Songdo" (owner, agent-room replies 355-358), for one site.

Not run by migration 0026: each site has its own list and the owner said "do not fill" (reply 358). It is the
paper's list ready for when the owner names its site, and the tests' realistic list. Plain SQL on a connection.
Idempotent: a store or item that exists in that site (same name, case ignored) is left alone.
"""

from sqlalchemy import Connection, text

DRIVE = "Sam/Cole has to drive there, so be considerate."

# store, note, items: (name, variant codes; "#" = a count of what is left)
STORES: list[tuple[str, str, list[tuple[str, tuple[str, ...] | str]]]] = [
    ("Costco", DRIVE, [
        ("White Cheese", ()), ("Ginger Beer", ()), ("Onions", ()), ("Water", ()), ("Ketchup", ()), ("Tabasco", ()),
        ("Mustard", ("Y", "WG")), ("Lemons", ()), ("Oranges", ()), ("Butter", ()), ("Black Pepper", ("GP", "PP")),
        ("Lemon Juice", ()), ("Dish Soap", ()), ("Roll Bags", ()), ("Plastic customer gloves", ()),
        ("Rubber cooking gloves", ()), ("Fish", ()), ("Red plastic cups", ()),
    ]),
    ("Internet", "Order in advance: these take a few days to arrive.", [
        ("Orange Juice", ()), ("Trevi/Coke Zero", ("T", "CZ")), ("Heineken 0%", ()), ("Frank's Red Hot", ()),
        ("Cranberry Juice", ()), ("Pineapple Juice", ()), ("Malt Vinegar", ()), ("Red Bull", ()), ("Frozen Limes", ()),
        ("Straws", ()), ("Cayenne Pepper", ()), ("Cocktail Napkins", ()), ("Table Spray", ()), ("Hand Soap", ()),
        ("Take-away bags", ()), ("Takeout Boxes", ()), ("Brown Plate Paper", ()),
    ]),
    ("Homeplus", DRIVE, [
        ("Crushed Garlic", ()), ("Olives", ()), ("Sugar/Salt", ("Su", "Sa")), ("Baking Powder", ()),
        ("Flour/Corn Starch", ("F", "C")), ("Toilet paper", ()), ("Mop Heads", ()),
    ]),
    ("Cheong-Poong", "No Sunday. Orders over 50,000 won.", [
        ("Jalapenos", ()), ("Mushrooms", ()), ("Grenadine Syrup", ()), ("Mayonnaise", ()), ("Tartar sauce", ()),
        ("Chicken snacks", "#"), ("Garlic Powder", ()), ("Sour Mix Powder", ()), ("Red Cherries", ()),
        ("Table Tissues", ()), ("Wet Tissues", ()), ("Wings/Fries", ("W", "F")),
    ]),
    ("Daiso", "", [
        ("Toothpicks", ()), ("Cleaners", ("F", "AP")), ("Dish Sponge", ()), ("Steel Wool", ()),
        ("Rubber dish gloves", ()), ("Rags", ()), ("T/O Sauce Containers", ()), ("Kitchen Towels", ()),
    ]),
    ("Other", "", [
        ("Frier Oil", ()), ("Coke/Sprite/Ginger Ale/Tonic Water", ("C", "S", "GA", "T")),
        ("Meat for Philly Cheesesteak", ()), ("Bread for Philly (two days)", ()),
        # written by hand at the bottom of the paper
        ("Tomato", ()), ("Lettuce", ()), ("Pickle", ()), ("Buns", ()),
    ]),
]


def seed(conn: Connection, site_id: int) -> None:
    for s_order, (store, note, items) in enumerate(STORES, 1):
        conn.execute(
            text("INSERT INTO shop_stores (site_id, name, note, sort_order) SELECT :site, CAST(:n AS text), CAST(:note AS text), :o "
                 "WHERE NOT EXISTS (SELECT 1 FROM shop_stores WHERE site_id = :site AND lower(name) = lower(CAST(:n AS text)))"),
            {"site": site_id, "n": store, "note": note, "o": s_order},
        )
        store_id = conn.scalar(text("SELECT id FROM shop_stores WHERE site_id = :site AND lower(name) = lower(CAST(:n AS text))"),
                               {"site": site_id, "n": store})
        for i_order, (name, variants) in enumerate(items, 1):
            kind = "count" if variants == "#" else "variant" if variants else "check"
            conn.execute(
                text("INSERT INTO shop_items (store_id, name, mark_kind, variants, sort_order) "
                     "SELECT :s, CAST(:n AS text), CAST(:k AS shop_mark_kind), CAST(:v AS varchar[]), :o "
                     "WHERE NOT EXISTS (SELECT 1 FROM shop_items WHERE store_id = :s AND lower(name) = lower(CAST(:n AS text)))"),
                {"s": store_id, "n": name, "k": kind, "v": list(variants) if kind == "variant" else [], "o": i_order},
            )
