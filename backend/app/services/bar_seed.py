"""Glasses, measures and the long tea mix seeded by migration 0011 (agent-room replies 123-125).

Plain SQL on a connection, so the migration does not depend on later ORM models; the tests re-run it after each
TRUNCATE. Idempotent: existing codes are left alone. Amounts are entered by the owner in the UI.
"""

from sqlalchemy import Connection, text

# code, name, kind, base unit, amount (None = the owner enters it)
MEASURES = [
    ("cinder_glass", "Cinder glass", "glass", "ml", 100),  # owner: about 100 ml poured (replies 270-273)
    ("copper_cup", "Copper cup", "glass", "ml", None),
    ("lowball", "Lowball", "glass", "ml", None),
    ("lowball_partial", "Lowball, partial fill", "glass", "ml", None),
    ("martini_glass", "Martini glass", "glass", "ml", None),
    ("bomb_glass", "Bomb glass", "glass", "ml", 150),  # owner: 150 ml (reply 280)
    ("bomb_glass_lower", "Bomb glass, to the lower line", "glass", "ml", 150),  # owner: 150 ml (reply 280)
    ("guinness_glass", "Small Guinness glass", "glass", "ml", 100),  # owner: about 100 ml poured (replies 272-273)
    ("oz", "oz", "measure", "ml", 30),  # owner: 1 oz = 30 ml
    ("dash", "dash", "measure", "ml", 1),  # owner: 1 dash = 1 ml (reply 245)
    ("tsp", "tsp", "measure", "g", 4),
    ("little", "little (Martini extra dry)", "measure", "ml", 10),  # owner: a third of an oz (reply 250)
    ("float", "float (red wine)", "measure", "ml", 15),  # owner: half an oz (reply 247)
    ("layer", "layer (grenadine)", "measure", "ml", 15),  # owner: half an oz (reply 247)
]


def seed(conn: Connection) -> None:
    for code, name, kind, base, amount in MEASURES:
        conn.execute(
            text("INSERT INTO measures (code, name, kind, base_unit, amount) "
                 "VALUES (:c, :n, CAST(:k AS measure_kind), CAST(:b AS base_unit), :a) ON CONFLICT (code) DO NOTHING"),
            {"c": code, "n": name, "k": kind, "b": base, "a": amount},
        )
    conn.execute(text("INSERT INTO premixes (code, name) VALUES ('longtea_mix', 'Long tea mix') ON CONFLICT (code) DO NOTHING"))
