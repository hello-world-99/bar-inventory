import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openDialog, openDialogs } from "./dialogs";

const body = { style: { overflow: "" } };
let keydown: ((e: { key: string }) => void) | null = null;
vi.stubGlobal("document", { body });
vi.stubGlobal("window", { addEventListener: (_: string, fn: (e: { key: string }) => void) => (keydown = fn) });

const closers: (() => void)[] = [];
const open = (onClose: () => void = () => {}) => {
  const c = openDialog(() => onClose);
  closers.push(c);
  return c;
};

beforeEach(() => {
  body.style.overflow = "";
});
afterEach(() => {
  closers.splice(0).forEach((c) => c());
});

describe("dialogs (replies 396-397)", () => {
  it("nested, the outer closed first: scrolling comes back", () => {
    const outer = open();
    const inner = open();
    expect(body.style.overflow).toBe("hidden");
    outer();
    expect(body.style.overflow).toBe("hidden");
    inner();
    expect(body.style.overflow).toBe("");
  });

  it("the inner closed first, and a second close does no harm", () => {
    const outer = open();
    const inner = open();
    inner();
    outer();
    outer();
    expect(body.style.overflow).toBe("");
    expect(openDialogs()).toBe(0);
  });

  it("Escape closes only the top dialog", () => {
    const outerClose = vi.fn();
    const innerClose = vi.fn();
    const outer = open(outerClose);
    const inner = open(innerClose);
    keydown!({ key: "Escape" });
    expect(innerClose).toHaveBeenCalledOnce();
    expect(outerClose).not.toHaveBeenCalled();
    inner(); // the inner one unmounts
    expect(body.style.overflow).toBe("hidden");
    keydown!({ key: "Escape" });
    expect(outerClose).toHaveBeenCalledOnce();
    outer();
    expect(body.style.overflow).toBe("");
  });
});
