import { describe, expect, it } from "vitest";
import { fullWidth } from "./index";

describe("fullWidth (task 401: the unit select squeezed the quantity to ~20 px)", () => {
  it("full width by default", () => {
    expect(fullWidth()).toBe("w-full");
    expect(fullWidth("min-w-0 flex-1")).toBe("w-full");
    expect(fullWidth("sm:w-40")).toBe("w-full"); // a width from sm up: full width below it
    expect(fullWidth("max-w-xs")).toBe("w-full");
  });
  it("a width of the caller's own wins", () => {
    expect(fullWidth("w-24 shrink-0")).toBe("");
    expect(fullWidth("shrink-0 w-24")).toBe("");
  });
});
