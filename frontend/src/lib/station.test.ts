import { describe, expect, it } from "vitest";
import { stationByParts } from "./station";

describe("stationByParts", () => {
  it("follows the majority of known parts", () => {
    expect(stationByParts([{ categoryCode: "alcohol" }, { categoryCode: "soft_drinks" }])).toBe("bar");
    expect(stationByParts([{ categoryCode: "kitchen" }, { categoryCode: "kitchen" }, { categoryCode: "alcohol" }])).toBe("kitchen");
    expect(stationByParts([{ premix: true }])).toBe("bar");
    expect(stationByParts([{ categoryCode: "food_ingredients", measure: true }, { categoryCode: "alcohol" }])).toBe("bar");
  });
  it("says nothing when unsure", () => {
    expect(stationByParts([])).toBeNull();
    expect(stationByParts([{ categoryCode: "supplies" }, { categoryCode: null }])).toBeNull();
    expect(stationByParts([{ categoryCode: "alcohol" }, { categoryCode: "kitchen" }])).toBeNull();
  });
});
