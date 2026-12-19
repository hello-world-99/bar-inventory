import { afterEach, describe, expect, it, vi } from "vitest";
import { REQUEST_TIMEOUT_MS, TimeoutError, api } from "./api";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("api() timeout (reply 396)", () => {
  it("gives up a request with no answer, so its buttons come back", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))),
    );
    const call = api("/shopping/today?site_id=1");
    const seen = expect(call).rejects.toBeInstanceOf(TimeoutError);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS + 1);
    await seen;
  });

  it("an answer in time is not affected", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ ok: 1 }), { status: 200 }));
    await expect(api("/x")).resolves.toEqual({ ok: 1 });
    expect(vi.getTimerCount()).toBe(0); // the timer is cleared
  });
});
