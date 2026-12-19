import { describe, expect, it } from "vitest";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { shouldSend } from "./errorReport";

describe("error reports (reply 386, K3)", () => {
  it("sends the same error at most once a minute", () => {
    expect(shouldSend("render|TypeError: x", 1_000)).toBe(true);
    expect(shouldSend("render|TypeError: x", 30_000)).toBe(false);
    expect(shouldSend("render|TypeError: y", 30_000)).toBe(true);
    expect(shouldSend("render|TypeError: x", 61_001)).toBe(true);
  });
});

describe("ErrorBoundary", () => {
  it("catches an error and is cleared by a new page or by Try again", () => {
    const err = new Error("boom");
    expect(ErrorBoundary.getDerivedStateFromError(err)).toEqual({ error: err });
    // the same page: the error stays
    expect(ErrorBoundary.getDerivedStateFromProps({ children: null, resetKey: "/a" }, { error: err, key: "/a" })).toBeNull();
    // another page: cleared
    expect(ErrorBoundary.getDerivedStateFromProps({ children: null, resetKey: "/b" }, { error: err, key: "/a" })).toEqual({
      error: null,
      key: "/b",
    });
    // "Try again" clears it
    const b = new ErrorBoundary({ children: null });
    let next: unknown;
    b.setState = ((s: unknown) => {
      next = s;
    }) as typeof b.setState;
    b.reset();
    expect(next).toEqual({ error: null });
  });
});
