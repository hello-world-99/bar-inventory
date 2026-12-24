"""Made-up data for the screenshots of the Help page (owner, reply 532; reviewer, 533).

    HELP_PASSWORD=... python frontend/scripts/help/seed.py http://127.0.0.1:8091

Run against a fresh, empty install of its own (see README.md here), never against the bar's: it refuses when the
database has anyone but the first admin, or any document. Everything goes through the API, so the rules of the app
apply. Every name is invented or a cartoon's (owner, reply 549: SpongeBob, Patrick, Squidward, Mr. Krabs), "House vodka"... The kitchen products and POS
norms that migrations 0006 and 0011 put into every install are used as they are. Standard library only.
"""

import io
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
from xml.sax.saxutils import escape
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=9))  # Asia/Seoul has no DST; Windows Python ships no tz database


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/") + "/api/v1"
        self.token = ""

    def call(self, method: str, path: str, body=None, raw: bytes | None = None, ctype: str = "application/json"):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", ctype)
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req) as r:
                text = r.read().decode()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path}: {e.code} {e.read().decode()[:400]}")

    def login(self, username: str, password: str) -> "Api":
        a = Api(self.base[: -len("/api/v1")])
        a.token = a.call("POST", "/auth/login", {"username": username, "password": password})["access_token"]
        return a


def xlsx(rows: list[list]) -> bytes:
    """A POS "sales by item" report (the format app/services/pos_xlsx.py reads), as small as it gets."""
    def cell(ref, v):
        if isinstance(v, int | float):
            return f'<c r="{ref}" t="n"><v>{v}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'

    body = "".join(f'<row r="{r}">' + "".join(cell(f"{chr(65 + i)}{r}", v) for i, v in enumerate(row)) + "</row>" for r, row in enumerate(rows, 1))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet" r:id="rId1" sheetId="1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   f"<sheetData>{body}</sheetData></worksheet>")
    return buf.getvalue()


def main() -> None:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8091"
    pw = os.environ.get("HELP_PASSWORD") or sys.exit("Set HELP_PASSWORD: the first admin's password, also given to the made-up users")
    admin = Api(base).login("admin", pw)

    # --- only on an empty install
    users = admin.call("GET", "/users")
    docs = admin.call("GET", "/documents?limit=1")
    if len(users) != 1 or docs["total"]:
        sys.exit(f"Refused: this install already has data ({len(users)} users, {docs['total']} documents). Seed a fresh one only.")

    admin.call("PATCH", "/settings", {"timezone": "Asia/Seoul"})
    for username, name, role in [("spongebob", "SpongeBob SquarePants", "staff"), ("patrick", "Patrick Star", "staff"), ("squidward", "Squidward Tentacles", "manager")]:
        admin.call("POST", "/users", {"username": username, "full_name": name, "password": pw, "role": role})
    admin.call("PATCH", f"/users/{users[0]['id']}", {"full_name": "Mr. Krabs"})
    ids = {u["username"]: u["id"] for u in admin.call("GET", "/users")}
    spongebob, squidward = admin.login("spongebob", pw), admin.login("squidward", pw)

    sites = {s["name"]: s for s in admin.call("GET", "/sites")}
    place = {(s, p["kind"]): p["id"] for s, site in sites.items() for p in site["places"]}
    cats = {c["code"]: c["id"] for c in admin.call("GET", "/categories")}

    # --- bar products (made up), on top of the kitchen products every install has
    made = {}
    for sku, name, cat, unit, size, minimum in [
        ("DEMO-VODKA", "House vodka 0.7 L", "alcohol", "bottle", 700, 2100),
        ("DEMO-GIN", "House gin 0.7 L", "alcohol", "bottle", 700, 1400),
        ("DEMO-LAGER", "Lager 0.33 L", "alcohol", "pcs", 1, 24),
        ("DEMO-TONIC", "Tonic 0.2 L", "soft_drinks", "pcs", 1, 24),
        ("DEMO-COLA", "Cola 0.25 L", "soft_drinks", "pcs", 1, 24),
        ("DEMO-LIME", "Limes", "food_ingredients", "pcs", 1, 10),
        ("DEMO-NAPKINS", "Napkins (pack)", "supplies", "pcs", 1, 2),
    ]:
        made[sku] = admin.call("POST", "/products", {"name": name, "sku": sku, "category_id": cats[cat], "unit": unit, "unit_size": size,
                                                    "min_stock_base": minimum, "place_kind": "bar"})["id"]
    kitchen = {p["sku"]: p["id"] for p in admin.call("GET", "/products?limit=100")["items"] if p["sku"].startswith("KIT-")}

    now = datetime.now(TZ)
    # --- a delivery to HQ, entered by SpongeBob
    lines = [(made["DEMO-VODKA"], 6), (made["DEMO-GIN"], 4), (made["DEMO-LAGER"], 48), (made["DEMO-TONIC"], 48), (made["DEMO-COLA"], 12),
             (made["DEMO-LIME"], 30), (made["DEMO-NAPKINS"], 5)]
    spongebob.call("POST", "/receipts", {"id": str(uuid.uuid4()), "supplier": "Demo Supplier", "invoice_no": "INV-1001", "comment": "",
                                    "lines": [{"product_id": p, "qty": q, "location_id": place[("HQ", "bar")]} for p, q in lines]})
    k_lines = [("KIT-FRIES", 10), ("KIT-WINGS", 4), ("KIT-FISH", 12), ("KIT-PHILLY-MEAT", 20), ("KIT-BURGER-MEAT", 20), ("KIT-PHILLY-BUN", 12), ("KIT-BURGER-BUN", 20)]
    squidward.call("POST", "/receipts", {"id": str(uuid.uuid4()), "supplier": "Demo Foods", "invoice_no": "F-2207",
                                   "lines": [{"product_id": kitchen[s], "qty": q, "location_id": place[("HQ", "kitchen")]} for s, q in k_lines if s in kitchen]})
    # --- HQ -> C2: product by product into the place of its kind
    spongebob.call("POST", "/transfers", {"id": str(uuid.uuid4()), "from_site_id": sites["HQ"]["id"], "to_site_id": sites["C2"]["id"], "comment": "For the weekend",
                                     "lines": [{"product_id": made["DEMO-VODKA"], "qty": 2}, {"product_id": made["DEMO-TONIC"], "qty": 12}]})

    # --- yesterday's POS day at HQ, written off (codes of the POS norms every install has; made-up quantities)
    yesterday = ((now - timedelta(hours=6)).date() - timedelta(days=1))
    rows = [["상품별 매출현황"], ["No.", "상품코드", "상품명", "수량", "실매출"],
            [1, "001783", "Fries", 6, 0], [2, "001779", "Fish & Chips", 3, 0], [3, "001542", "Half Fries", 2, 0]]
    q = f"?id={uuid.uuid4()}&sales_date={yesterday}&site_id={sites['HQ']['id']}&file_name=pos-{yesterday}.xlsx&prepared_by=SpongeBob"
    imp = spongebob.call("POST", "/sales-imports" + q, raw=xlsx(rows), ctype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    spongebob.call("POST", f"/sales-imports/{imp['id']}/post", {"document_id": str(uuid.uuid4()), "acknowledge_unmapped": True, "allow_negative": True})

    # --- a completed count at C2 Bar, and one in progress at HQ Bar
    inv = spongebob.call("POST", "/inventories", {"location_id": place[("C2", "bar")], "comment": "Monthly count"})
    for line in inv["lines"]:  # in the base unit (ml, g, pcs); a little short where there is plenty
        expected = float(line["expected_at_start_base"] or 0)
        short = float(line["unit_size"]) / 2 if line["base_unit"] != "pcs" else 1
        spongebob.call("PUT", f"/inventories/{inv['id']}/lines/{line['product_id']}",
                  {"parts": [{"qty": max(expected - (short if expected > 4 * short else 0), 0), "qty_unit": line["base_unit"]}]})
    squidward.call("POST", f"/inventories/{inv['id']}/complete", {"zero_uncounted": True})
    inv = spongebob.call("POST", "/inventories", {"location_id": place[("HQ", "bar")], "comment": ""})
    for line in inv["lines"][:3]:
        spongebob.call("PUT", f"/inventories/{inv['id']}/lines/{line['product_id']}",
                  {"parts": [{"qty": float(line["expected_at_start_base"] or 0), "qty_unit": line["base_unit"]}]})

    # --- the shopping list of HQ, and today's marks
    items = {}
    for name, kind, variants in [("Lemons", "check", []), ("Paper towels", "check", []), ("Ice bags", "count", []), ("Soda/Tonic", "variant", ["S", "T"]),
                                 ("Dish soap", "check", []), ("Straws", "check", [])]:
        items[name] = admin.call("POST", "/shopping/items", {"site_id": sites["HQ"]["id"], "name": name, "mark_kind": kind, "variants": variants})["id"]
    today = spongebob.call("GET", f"/shopping/today?site_id={sites['HQ']['id']}")["today"]
    for name, body in [("Lemons", {"status": "buy"}), ("Paper towels", {"status": "skip"}), ("Ice bags", {"status": "buy", "left_qty": 2}),
                       ("Soda/Tonic", {"status": "buy", "variants": ["T"]}), ("Dish soap", {"status": "skip"})]:
        spongebob.call("PUT", f"/shopping/days/{today}/items/{items[name]}", body)

    # --- work hours: this week so far (the hours day runs from 12:00), entered by the manager, today's by SpongeBob
    hours_today = (now - timedelta(hours=12)).date()
    monday = hours_today - timedelta(days=hours_today.weekday())
    plan = {"spongebob": ("18:00", "02:00"), "patrick": ("17:00", "23:30"), "squidward": ("15:00", "23:00")}
    d = monday
    while d < hours_today:
        for who, (start, end) in plan.items():
            if (d.weekday() + len(who)) % 4 == 3:
                continue  # a day off now and then
            site = sites["C2" if who == "patrick" and d.weekday() % 2 else "HQ"]["id"]
            squidward.call("POST", "/hours/shifts", {"user_id": ids[who], "site_id": site, "business_date": str(d), "start": start, "end": end})
        d += timedelta(days=1)
    if now.hour >= 12:
        spongebob.call("POST", "/hours/shifts", {"site_id": sites["HQ"]["id"], "business_date": str(hours_today), "start": "12:00", "end": f"{min(now.hour, 23):02d}:00"})
    print("seeded:", base)


if __name__ == "__main__":
    main()
