import { MutationObserver, QueryClient, QueryObserver } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import {
  addDays,
  boughtState,
  listKey,
  mergeRows,
  nameKey,
  rowTick,
  sameDetail,
  tickBought,
  withListMark,
  type ShopList,
  cellText,
  chosenVariants,
  markBody,
  mondayOf,
  nameParts,
  plainQty,
  saveMarkOptions,
  toggleVariant,
  validDay,
  weekStart,
  withMark,
  type MarkBody,
  type ShopDay,
  type ShopItem,
  type ShopMark,
} from "./shopping";

const mark = (m: Partial<ShopMark>): ShopMark => ({
  business_date: "2026-12-16",
  status: "buy",
  variants: [],
  left_qty: null,
  note: "",
  item_name: "x",
  marked_by: "staff",
  marked_at: "2026-12-16T10:00:00Z",
  bought_by: null,
  bought_at: null,
  ...m,
});

describe("shopping helpers", () => {
  it("dates: days and the Monday of a week", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(mondayOf("2026-12-16")).toBe("2026-12-14"); // Wednesday
    expect(mondayOf("2026-12-14")).toBe("2026-12-14"); // Monday
    expect(mondayOf("2026-12-20")).toBe("2026-12-14"); // Sunday belongs to the week before it
  });

  // Owner, agent-room reply 481: History opened before today had loaded fell over ("Invalid time value").
  it("history week: no Monday until a day is known, instead of the Monday of nothing", () => {
    expect(() => mondayOf("")).toThrow(); // what History used to ask for
    expect(weekStart(null, undefined)).toBeNull();
    expect(weekStart(null, "2026-12-24")).toBe("2026-12-21");
    expect(weekStart("2026-12-16", "2026-12-24")).toBe("2026-12-14");
  });

  // Reviewer, reply 485; owner, reply 493: a spoiled ?day= brought History down.
  it("a day from the address: only a real YYYY-MM-DD date, anything else is today (null)", () => {
    expect(() => weekStart("abc", "2026-12-24")).toThrow(); // what a spoiled ?day= used to reach
    expect(validDay("2026-12-24")).toBe("2026-12-24");
    expect(validDay("2028-02-29")).toBe("2028-02-29");
    for (const bad of [null, "", "abc", "2026-13-01", "2026-02-30", "2026-12-24x", "24-12-2026", "2026-1-5"]) expect(validDay(bad)).toBeNull();
    expect(weekStart(validDay("abc"), "2026-12-24")).toBe("2026-12-21");
  });

  it("variants: toggled in the item's order", () => {
    const item = { variants: ["C", "S", "GA", "T"] };
    expect(toggleVariant(item, [], "T")).toEqual(["T"]);
    expect(toggleVariant(item, ["T"], "C")).toEqual(["C", "T"]);
    expect(toggleVariant(item, ["C", "T"], "C")).toEqual(["T"]);
  });

  it("a change keeps the rest of the mark", () => {
    const m = mark({ status: "skip", left_qty: "12.000", note: "n" });
    expect(markBody(m, { status: "buy" })).toEqual({ status: "buy", variants: [], left_qty: "12.000", note: "n" });
    expect(markBody(null, { note: "x" })).toEqual({ status: "buy", variants: [], left_qty: null, note: "x" });
  });

  it("cells read like the paper", () => {
    expect(cellText(null)).toBe("");
    expect(cellText(mark({}))).toBe("V");
    expect(cellText(mark({ status: "skip" }))).toBe("X");
    expect(cellText(mark({ variants: ["T", "CZ"] }))).toBe("T/CZ");
    expect(cellText(mark({ left_qty: "2.000" }))).toBe("V #2");
    expect(cellText(mark({ status: "skip", left_qty: "12.500" }))).toBe("X #12.5");
    expect(plainQty("10")).toBe("10");
  });

  it("chosen variants: only a buy mark has them", () => {
    expect(chosenVariants(null)).toEqual([]);
    expect(chosenVariants(mark({ variants: ["T"] }))).toEqual(["T"]);
    expect(chosenVariants(mark({ status: "skip", variants: [] }))).toEqual([]);
  });

  // Owner, agent-room reply 462: on an item with variants, tapping the second one right after the first
  // took the first one off. The buttons came back when the first PUT ended, while the day's checklist was
  // still the one loaded before it, so the second tap started from no variants and sent the second alone.
  it("a variant tapped right after another, before the day is loaded again, keeps both", async () => {
    const item: ShopItem = { id: 7, site_id: 1, name: "Coke/Sprite", mark_kind: "variant", variants: ["C", "S", "GA"], is_active: true };
    const other: ShopItem = { ...item, id: 8, name: "Water", mark_kind: "check", variants: [] };
    const dayKey = ["shopping", 1, "day", "today"];
    const day: ShopDay = { site_id: 1, business_date: "2026-12-24", today: "2026-12-24", rows: [{ item, mark: null }, { item: other, mark: null }] };
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(dayKey, day);
    // The day on screen: loading it again never ends here, like a refetch still on its way.
    let refetches = 0;
    const screen = new QueryObserver(qc, {
      queryKey: dayKey,
      staleTime: Infinity,
      queryFn: () => {
        refetches++;
        return new Promise<ShopDay>(() => {});
      },
    });
    const off = screen.subscribe(() => {});

    const sent: MarkBody[] = [];
    let n = 0;
    const call = async <T,>(_path: string, opts?: { method?: string; body?: unknown }): Promise<T> => {
      const body = opts?.body as MarkBody;
      sent.push(body);
      return mark({ ...body, marked_at: `2026-12-24T10:00:0${n++}Z` }) as T;
    };
    const rowMark = () => qc.getQueryData<ShopDay>(dayKey)!.rows[0].mark;
    const tap = (v: string) => {
      const m = rowMark();
      const body = markBody(m, { status: "buy", variants: toggleVariant(item, chosenVariants(m), v) });
      return new MutationObserver(qc, saveMarkOptions(qc, dayKey, item.id, "/shopping/days/2026-12-24/items/7", call)).mutate(body);
    };

    await tap("C");
    expect(refetches).toBe(1); // the day is being loaded again, and has not come back
    await tap("S");
    expect(sent.map((b) => b.variants)).toEqual([["C"], ["C", "S"]]);
    expect(rowMark()?.variants).toEqual(["C", "S"]);
    expect(qc.getQueryData<ShopDay>(dayKey)!.rows[1].mark).toBeNull(); // the other row is untouched

    // taking the last variant off deletes the mark, and the row shows none at once
    const del = new MutationObserver(qc, saveMarkOptions(qc, dayKey, item.id, "/x", async <T,>() => undefined as T));
    await del.mutate(null);
    expect(rowMark()).toBeNull();
    off();
  });

  it("a long name breaks after its slashes only", () => {
    expect(nameParts("Coke/Sprite/Ginger Ale/Tonic Water")).toEqual(["Coke/", "Sprite/", "Ginger Ale/", "Tonic Water"]);
    expect(nameParts("Water")).toEqual(["Water"]);
    expect(nameParts("T/O Sauce Containers").join("")).toBe("T/O Sauce Containers");
  });

  it("withMark replaces one row only", () => {
    const a: ShopItem = { id: 1, site_id: 1, name: "a", mark_kind: "check", variants: [], is_active: true };
    const b: ShopItem = { ...a, id: 2, name: "b" };
    const day: ShopDay = { site_id: 1, business_date: "d", today: "d", rows: [{ item: a, mark: null }, { item: b, mark: null }] };
    const next = withMark(day, 2, mark({}));
    expect(next.rows[0]).toBe(day.rows[0]);
    expect(next.rows[1].mark?.status).toBe("buy");
    expect(day.rows[1].mark).toBeNull();
  });

  describe("To buy for every site at once (owner, replies 463, 473; reviewer, reply 468)", () => {
    const HQ = { id: 1, name: "HQ" };
    const C2 = { id: 2, name: "C2" };
    let nextId = 100;
    const it_ = (site: number, name: string, extra: Partial<ShopItem> = {}): ShopItem => ({
      id: nextId++, site_id: site, name, mark_kind: "check", variants: [], is_active: true, ...extra,
    });
    const row = (item: ShopItem, m: Partial<ShopMark> = {}) => ({ item, mark: mark({ business_date: "2026-12-24", item_name: item.name, ...m }) });

    it("names match without case and extra spaces; the current name, not the one at marking", () => {
      expect(nameKey("  Black   pepper ")).toBe(nameKey("Black Pepper"));
      const hq = it_(1, "Black Pepper");
      const c2 = it_(2, "black  pepper");
      const rows = mergeRows([
        { site: HQ, rows: [row(hq, { item_name: "Pepper (old name)" })] },
        { site: C2, rows: [row(c2)] },
      ]);
      expect(rows).toHaveLength(1);
      expect(rows[0].name).toBe("Black Pepper");
      expect(rows[0].marks.map((m) => [m.site.name, m.item.id])).toEqual([["HQ", hq.id], ["C2", c2.id]]);
    });

    it("order: the first site's list, then what only another site has, in its own order", () => {
      const rows = mergeRows([
        { site: HQ, rows: [row(it_(1, "Onions")), row(it_(1, "Water"))] },
        { site: C2, rows: [row(it_(2, "Lemon Juice")), row(it_(2, "Water")), row(it_(2, "Dish Soap")), { item: it_(2, "Not marked"), mark: null }] },
      ]);
      expect(rows.map((r) => [r.name, r.marks.map((m) => m.site.name).join("+")])).toEqual([
        ["Onions", "HQ"],
        ["Water", "HQ+C2"],
        ["Lemon Juice", "C2"],
        ["Dish Soap", "C2"],
      ]);
    });

    it("variants and left: once when the same everywhere, else per site; other kinds under one name do not break it", () => {
      const same = mergeRows([
        { site: HQ, rows: [row(it_(1, "Mustard", { mark_kind: "variant", variants: ["Y", "WG"] }), { variants: ["Y", "WG"] })] },
        { site: C2, rows: [row(it_(2, "Mustard", { mark_kind: "variant", variants: ["Y", "WG"] }), { variants: ["Y", "WG"] })] },
      ])[0];
      expect(sameDetail(same)).toEqual({ variants: ["Y", "WG"], left: null });
      const differ = mergeRows([
        { site: HQ, rows: [row(it_(1, "Pepper", { mark_kind: "variant", variants: ["GP", "PP"] }), { variants: ["GP", "PP"] })] },
        { site: C2, rows: [row(it_(2, "Pepper", { mark_kind: "count" }), { left_qty: "2.000" })] },
      ])[0];
      expect(differ.marks).toHaveLength(2);
      expect(sameDetail(differ)).toBeNull();
    });

    it("the row's tick: none -> buy all; half -> buy the rest; all -> take all off", () => {
      const a = it_(1, "Water");
      const b = it_(2, "Water");
      const none = mergeRows([{ site: HQ, rows: [row(a)] }, { site: C2, rows: [row(b)] }])[0];
      expect(boughtState(none)).toBe("none");
      expect(rowTick(none)).toMatchObject({ bought: true });
      expect(rowTick(none).marks).toHaveLength(2);
      const half = mergeRows([{ site: HQ, rows: [row(a, { bought_at: "2026-12-24T11:00:00Z", bought_by: "x" })] }, { site: C2, rows: [row(b)] }])[0];
      expect(boughtState(half)).toBe("some");
      expect(rowTick(half).bought).toBe(true);
      expect(rowTick(half).marks.map((m) => m.site.name)).toEqual(["C2"]);
      const all = mergeRows([
        { site: HQ, rows: [row(a, { bought_at: "2026-12-24T11:00:00Z", bought_by: "x" })] },
        { site: C2, rows: [row(b, { bought_at: "2026-12-24T11:05:00Z", bought_by: "y" })] },
      ])[0];
      expect(boughtState(all)).toBe("all");
      expect(rowTick(all).bought).toBe(false);
      expect(rowTick(all).marks).toHaveLength(2);
    });

    const setup = (lists: Record<number, ShopList>) => {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      for (const [site, list] of Object.entries(lists)) qc.setQueryData(listKey(Number(site), null), list);
      return qc;
    };
    const list = (site: number, rows: ReturnType<typeof row>[], earlier: ReturnType<typeof row>[] = []): ShopList => ({
      site_id: site, business_date: "2026-12-24", today: "2026-12-24", rows, earlier,
    });

    it("earlier days: each site's mark is ticked on its own day and item, and the answer lands in its own list", async () => {
      const a = it_(1, "Lemons");
      const b = it_(2, "Lemons");
      const lists = { 1: list(1, [], [row(a, { business_date: "2026-12-22" })]), 2: list(2, [], [row(b, { business_date: "2026-12-23" })]) };
      const qc = setup(lists);
      const merged = mergeRows([{ site: HQ, rows: lists[1].earlier }, { site: C2, rows: lists[2].earlier }])[0];
      const sent: string[] = [];
      const call = async <T,>(path: string, opts?: { method?: string; body?: unknown }): Promise<T> => {
        sent.push(`${opts?.method} ${path} ${JSON.stringify(opts?.body)}`);
        const d = path.split("/")[3];
        return mark({ business_date: d, bought_at: "2026-12-24T12:00:00Z", bought_by: "me" }) as T;
      };
      const errors = await tickBought(qc, null, rowTick(merged).marks, true, call);
      expect(errors).toEqual([]);
      expect(sent).toEqual([
        `PUT /shopping/days/2026-12-22/items/${a.id}/bought {"bought":true}`,
        `PUT /shopping/days/2026-12-23/items/${b.id}/bought {"bought":true}`,
      ]);
      expect(qc.getQueryData<ShopList>(listKey(1, null))!.earlier[0].mark!.bought_at).not.toBeNull();
      expect(qc.getQueryData<ShopList>(listKey(2, null))!.earlier[0].mark!.bought_at).not.toBeNull();
    });

    it("one site's own tick sends only its mark; a failed one is named by site and does not stop the others", async () => {
      const a = it_(1, "Water");
      const b = it_(2, "Water");
      const lists = { 1: list(1, [row(a)]), 2: list(2, [row(b)]) };
      const qc = setup(lists);
      const merged = mergeRows([{ site: HQ, rows: lists[1].rows }, { site: C2, rows: lists[2].rows }])[0];
      const sent: string[] = [];
      const call = async <T,>(path: string): Promise<T> => {
        sent.push(path);
        if (path.includes(`/items/${b.id}/`)) throw new Error("offline");
        return mark({ business_date: "2026-12-24", bought_at: "2026-12-24T12:00:00Z", bought_by: "me" }) as T;
      };
      expect(await tickBought(qc, null, [merged.marks[0]], true, call)).toEqual([]);
      expect(sent).toEqual([`/shopping/days/2026-12-24/items/${a.id}/bought`]);
      const errors = await tickBought(qc, null, merged.marks, true, call);
      expect(errors.map((e) => e.site)).toEqual(["C2"]);
      expect(qc.getQueryData<ShopList>(listKey(1, null))!.rows[0].mark!.bought_at).not.toBeNull();
      expect(qc.getQueryData<ShopList>(listKey(2, null))!.rows[0].mark!.bought_at).toBeNull();
    });

    it("withListMark touches only the mark of that item on that day", () => {
      const a = it_(1, "Water");
      const l = list(1, [row(a)], [row(a, { business_date: "2026-12-20" })]);
      const next = withListMark(l, a.id, mark({ business_date: "2026-12-20", bought_at: "x", bought_by: "y" }));
      expect(next.rows[0]).toBe(l.rows[0]);
      expect(next.earlier[0].mark!.bought_at).toBe("x");
    });
  });
});
