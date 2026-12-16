import { describe, expect, it } from "vitest";
import { addDays, cellText, markBody, mondayOf, plainQty, toggleVariant, type ShopMark } from "./shopping";

const mark = (m: Partial<ShopMark>): ShopMark => ({
  business_date: "2026-12-16",
  status: "buy",
  variants: [],
  left_qty: null,
  note: "",
  item_name: "x",
  store_name: "s",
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
});
