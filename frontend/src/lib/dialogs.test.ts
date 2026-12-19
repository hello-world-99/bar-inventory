import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openDialog, openDialogs } from "./dialogs";

const body = { style: { overflow: "" } };
let keydown: ((e: { key: string }) => void) | null = null;
vi.stubGlobal("document", { body });
vi.stubGlobal("window", { addEventListener: (_: string, fn: (e: { key: string }) => void) => (keydown = fn) });

const closers: (() => void)[] = [];
const open = (onClose: () => void = () => {}, lockScroll = true) => {
  const c = openDialog(() => onClose, { lockScroll });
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

  it("a calendar in a form takes Escape first and leaves scrolling to the form (task 401)", () => {
    const formClose = vi.fn();
    const calClose = vi.fn();
    const form = open(formClose);
    const cal = open(calClose, false);
    keydown!({ key: "Escape" });
    expect(calClose).toHaveBeenCalledOnce();
    expect(formClose).not.toHaveBeenCalled();
    cal();
    expect(body.style.overflow).toBe("hidden"); // the form is still open
    form();
    expect(body.style.overflow).toBe("");
    const alone = open(() => {}, false); // a calendar on a page: scrolling untouched
    expect(body.style.overflow).toBe("");
    alone();
  });
});
