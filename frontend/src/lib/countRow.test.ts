import { describe, expect, it } from "vitest";
import { rowParts } from "./countRow";

const empty = { full: "", open: "", value: "", unit: "kg" as const };

describe("rowParts", () => {
  it("sends nothing for an untouched or erased row", () => {
    expect(rowParts("kg", undefined, empty)).toBeNull();
    expect(rowParts("kg", undefined, { ...empty, value: "  " })).toBeNull();
    expect(rowParts("bottle", "ml", empty)).toBeNull();
  });
  it("sends an explicit zero", () => {
    expect(rowParts("kg", undefined, { ...empty, value: "0" })).toEqual([{ qty: "0", qty_unit: "kg" }]);
  });
  it("uses the chosen unit", () => {
    expect(rowParts("kg", undefined, { ...empty, value: "350", unit: "g" })).toEqual([{ qty: "350", qty_unit: "g" }]);
  });
  it("fills the other part of a bottle with zero", () => {
    expect(rowParts("bottle", "ml", { ...empty, full: "2" })).toEqual([{ qty: "2", qty_unit: "bottle" }, { qty: "0", qty_unit: "ml" }]);
    expect(rowParts("bottle", "ml", { ...empty, open: "350" })).toEqual([{ qty: "0", qty_unit: "bottle" }, { qty: "350", qty_unit: "ml" }]);
  });
  it("ignores what is not a number", () => {
    expect(rowParts("kg", undefined, { ...empty, value: "1,5x" })).toBeNull();
    expect(rowParts("bottle", "ml", { ...empty, full: "2", open: "abc" })).toBeNull();
  });
});
