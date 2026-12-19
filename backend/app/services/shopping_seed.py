"""Items of the paper "Daily Shopping List - Songdo" (owner, agent-room replies 355-358), for one site.

One list per site, without stores (owner, reply 380): the paper's items in its order, the stores one after another.
Not run by any migration: the tests' realistic list, and the source the production lists were filled from (reply
363). Plain SQL on a connection. Idempotent: an item that exists in that site (same name, case ignored) is left alone.
"""

from sqlalchemy import Connection, text

# name, variant codes; "#" = a count of what is left
ITEMS: list[tuple[str, tuple[str, ...] | str]] = [
    # Costco
    ("White Cheese", ()), ("Ginger Beer", ()), ("Onions", ()), ("Water", ()), ("Ketchup", ()), ("Tabasco", ()),
    ("Mustard", ("Y", "WG")), ("Lemons", ()), ("Oranges", ()), ("Butter", ()), ("Black Pepper", ("GP", "PP")),
    ("Lemon Juice", ()), ("Dish Soap", ()), ("Roll Bags", ()), ("Plastic customer gloves", ()),
    ("Rubber cooking gloves", ()), ("Fish", ()), ("Red plastic cups", ()),
    # Internet
    ("Orange Juice", ()), ("Trevi/Coke Zero", ("T", "CZ")), ("Heineken 0%", ()), ("Frank's Red Hot", ()),
    ("Cranberry Juice", ()), ("Pineapple Juice", ()), ("Malt Vinegar", ()), ("Red Bull", ()), ("Frozen Limes", ()),
    ("Straws", ()), ("Cayenne Pepper", ()), ("Cocktail Napkins", ()), ("Table Spray", ()), ("Hand Soap", ()),
    ("Take-away bags", ()), ("Takeout Boxes", ()), ("Brown Plate Paper", ()),
    # Homeplus
    ("Crushed Garlic", ()), ("Olives", ()), ("Sugar/Salt", ("Su", "Sa")), ("Baking Powder", ()),
    ("Flour/Corn Starch", ("F", "C")), ("Toilet paper", ()), ("Mop Heads", ()),
    # Cheong-Poong
    ("Jalapenos", ()), ("Mushrooms", ()), ("Grenadine Syrup", ()), ("Mayonnaise", ()), ("Tartar sauce", ()),
    ("Chicken snacks", "#"), ("Garlic Powder", ()), ("Sour Mix Powder", ()), ("Red Cherries", ()),
    ("Table Tissues", ()), ("Wet Tissues", ()), ("Wings/Fries", ("W", "F")),
    # Daiso
    ("Toothpicks", ()), ("Cleaners", ("F", "AP")), ("Dish Sponge", ()), ("Steel Wool", ()),
    ("Rubber dish gloves", ()), ("Rags", ()), ("T/O Sauce Containers", ()), ("Kitchen Towels", ()),
    # Other (the last four written by hand at the bottom of the paper)
    ("Frier Oil", ()), ("Coke/Sprite/Ginger Ale/Tonic Water", ("C", "S", "GA", "T")),
    ("Meat for Philly Cheesesteak", ()), ("Bread for Philly (two days)", ()), ("Tomato", ()), ("Lettuce", ()),
    ("Pickle", ()), ("Buns", ()),
]


def seed(conn: Connection, site_id: int) -> None:
    start = conn.scalar(text("SELECT coalesce(max(sort_order), 0) FROM shop_items WHERE site_id = :s"), {"s": site_id})
    for order, (name, variants) in enumerate(ITEMS, start + 1):
        kind = "count" if variants == "#" else "variant" if variants else "check"
        conn.execute(
            text("INSERT INTO shop_items (site_id, name, mark_kind, variants, sort_order) "
                 "SELECT :s, CAST(:n AS text), CAST(:k AS shop_mark_kind), CAST(:v AS varchar[]), :o "
                 "WHERE NOT EXISTS (SELECT 1 FROM shop_items WHERE site_id = :s AND lower(name) = lower(CAST(:n AS text)))"),
            {"s": site_id, "n": name, "k": kind, "v": list(variants) if kind == "variant" else [], "o": order},
        )
