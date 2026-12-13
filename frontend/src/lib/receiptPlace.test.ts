import { describe, expect, it } from "vitest";
import { receiptPlace } from "./receiptPlace";

const HQ = { bar: 2, kitchen: 1 };

describe("receiptPlace", () => {
  it("goes where the product is in stock at this site", () => {
    expect(receiptPlace("alcohol", HQ, [{ location_id: 1, qty_base: "5" }, { location_id: 2, qty_base: "0" }])).toBe(1);
    expect(receiptPlace(null, HQ, [{ location_id: 4, qty_base: "5" }, { location_id: 2, qty_base: "3" }])).toBe(2); // C2 ignored
  });
  it("then by category", () => {
    expect(receiptPlace("alcohol", HQ, [])).toBe(2);
    expect(receiptPlace("food_ingredients", HQ, [])).toBe(1);
    expect(receiptPlace("kitchen", HQ, [{ location_id: 1, qty_base: "1" }, { location_id: 2, qty_base: "1" }])).toBe(1);
  });
  it("then the one place it was ever kept in, else unknown", () => {
    expect(receiptPlace("supplies", HQ, [{ location_id: 2, qty_base: "0" }])).toBe(2);
    expect(receiptPlace("supplies", HQ, [])).toBeNull();
    expect(receiptPlace("other", HQ, [{ location_id: 1, qty_base: "0" }, { location_id: 2, qty_base: "0" }])).toBeNull();
  });
  it("a site with one place has no choice", () => {
    expect(receiptPlace("alcohol", { bar: null, kitchen: 1 }, [])).toBe(1);
  });
});
