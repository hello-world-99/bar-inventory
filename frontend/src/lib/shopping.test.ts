import { MutationObserver, QueryClient, QueryObserver } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import {
  addDays,
  cellText,
  chosenVariants,
  markBody,
  mondayOf,
  nameParts,
  plainQty,
  saveMarkOptions,
  toggleVariant,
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
});
