export interface ErrorDetail {
  code?: string;
  message?: string;
  can_override?: boolean;
  items?: { product_id: number; location_id: number; available: string; requested: string }[];
  [k: string]: unknown;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public body?: unknown,
  ) {
    super(message);
  }

  /** Structured `detail` of business-rule errors (e.g. {code: "insufficient_stock", can_override: true}). */
  get detail(): ErrorDetail | undefined {
    const d = (this.body as { detail?: unknown } | undefined)?.detail;
    return d && typeof d === "object" && !Array.isArray(d) ? (d as ErrorDetail) : undefined;
  }
}

export const REQUEST_TIMEOUT_MS = 30_000;

/** No answer within REQUEST_TIMEOUT_MS. Not an ApiError: queries retry it, the count queue keeps its entries. */
export class TimeoutError extends Error {
  constructor() {
    super("No answer from the server");
    this.name = "TimeoutError";
  }
}

let accessToken: string | null = null;
let onSessionExpired: () => void = () => {};

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function setSessionExpiredHandler(fn: () => void) {
  onSessionExpired = fn;
}

function detailMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object" && "message" in d && typeof (d as { message: unknown }).message === "string") {
      return (d as { message: string }).message;
    }
    if (Array.isArray(d) && d.length && typeof d[0]?.msg === "string") {
      return d.map((e: { msg: string; loc?: unknown[] }) => `${(e.loc ?? []).slice(1).join(".")}: ${e.msg}`).join("; ");
    }
  }
  return fallback;
}

/** "expired": the server refused the refresh cookie (the session is over); "unreachable": no answer (network or
 * timeout) - the session may well be fine, so the user is not signed out for it (reviewer, reply 399 N1). */
export type RefreshResult = "ok" | "expired" | "unreachable" | "timeout";

let refreshing: Promise<RefreshResult> | null = null;

/** Exchange the httpOnly refresh cookie for a new access token. Concurrent callers share one request. */
export function refreshToken(): Promise<RefreshResult> {
  if (refreshing) return refreshing;
  // the same time limit as api(): a refresh with no answer would hold every request waiting for it (reply 397, Z2)
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  refreshing = fetch("/api/v1/auth/refresh", { method: "POST", credentials: "same-origin", signal: controller.signal })
    .then(async (r): Promise<RefreshResult> => {
      if (!r.ok) return r.status === 401 || r.status === 403 ? "expired" : "unreachable"; // 502 while restarting: not over
      setAccessToken((await r.json()).access_token);
      return "ok";
    })
    .catch((): RefreshResult => (controller.signal.aborted ? "timeout" : "unreachable"))
    .finally(() => {
      clearTimeout(timer);
      refreshing = null;
    });
  return refreshing;
}

/** At start-up: whether a session could be restored. */
export async function refreshSession(): Promise<boolean> {
  return (await refreshToken()) === "ok";
}

export interface RequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
  /** internal: do not attempt token refresh on 401 */
  noRetry?: boolean;
}

export async function api<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { body, noRetry, headers, ...rest } = opts;
  const h = new Headers(headers);
  // A Blob (e.g. an uploaded .xlsx) is sent as is; the caller sets its Content-Type. Anything else is JSON.
  const raw = body instanceof Blob;
  if (body !== undefined && !raw) h.set("Content-Type", "application/json");
  if (accessToken) h.set("Authorization", `Bearer ${accessToken}`);

  // A request that gets no answer (the phone lost its connection without noticing) is given up after
  // REQUEST_TIMEOUT_MS, so the buttons it disabled come back (agent-room, reply 396). Not for an uploaded file.
  const controller = new AbortController();
  const timer = raw || rest.signal ? undefined : setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let res: Response;
  let text: string;
  try {
    res = await fetch(`/api/v1${path}`, {
      signal: controller.signal,
      ...rest,
      headers: h,
      credentials: "same-origin",
      body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
    });
    text = res.status === 204 ? "" : await res.text();
  } catch (err) {
    if (controller.signal.aborted) throw new TimeoutError();
    throw err;
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 401 && !noRetry && !path.startsWith("/auth/login")) {
    const r = await refreshToken();
    if (r === "ok") return api<T>(path, { ...opts, noRetry: true });
    if (r === "timeout") throw new TimeoutError(); // the session stays: "no answer", and queries retry (reply 399 N1)
    if (r === "unreachable") throw new TypeError("Failed to fetch"); // shown as a network error, session kept
    setAccessToken(null);
    onSessionExpired();
  }
  if (res.status === 204) return undefined as T;

  let data: unknown;
  let parsed = true;
  try {
    data = text ? JSON.parse(text) : undefined;
  } catch {
    // e.g. nginx HTML error page while the backend restarts
    data = undefined;
    parsed = false;
  }
  if (!res.ok) throw new ApiError(res.status, detailMessage(data, res.statusText || `HTTP ${res.status}`), data);
  if (!parsed) throw new ApiError(res.status, "Unexpected response from server");
  return data as T;
}
