import { afterEach, describe, expect, it, vi } from "vitest";
import { REQUEST_TIMEOUT_MS, TimeoutError, api, setAccessToken, setSessionExpiredHandler } from "./api";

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

describe("a token that expired while the network is down (reply 399, N1)", () => {
  const stub = (refresh: () => Promise<Response>) =>
    vi.stubGlobal("fetch", (url: string) => (url.endsWith("/auth/refresh") ? refresh() : Promise.resolve(new Response("{}", { status: 401 }))));

  it("the refresh does not get through: the session stays, the request says why", async () => {
    const expired = vi.fn();
    setSessionExpiredHandler(expired);
    setAccessToken("old");
    stub(() => Promise.reject(new TypeError("Failed to fetch")));
    await expect(api("/dashboard")).rejects.toBeInstanceOf(TypeError);
    expect(expired).not.toHaveBeenCalled();
    stub(() => Promise.resolve(new Response("", { status: 502 }))); // the backend restarting
    await expect(api("/dashboard")).rejects.toBeInstanceOf(TypeError);
    expect(expired).not.toHaveBeenCalled();
  });

  it("the server refuses the refresh: signed out", async () => {
    const expired = vi.fn();
    setSessionExpiredHandler(expired);
    stub(() => Promise.resolve(new Response("{}", { status: 401 })));
    await expect(api("/dashboard")).rejects.toMatchObject({ status: 401 });
    expect(expired).toHaveBeenCalledOnce();
  });
});
