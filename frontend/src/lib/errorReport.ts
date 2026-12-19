/**
 * Errors of the page go to the backend log (agent-room replies 385-386): `docker compose logs backend | grep client_error`.
 *
 * K2: only the path (no query, no hash), the bundle name and the error; the server takes the user from the token.
 * K3: a failed report is dropped silently, and the same error is sent at most once a minute from this tab.
 */
import { getAccessToken } from "./api";

export type ErrorKind = "render" | "error" | "rejection";

const ONCE_PER_MS = 60_000;
const lastSent = new Map<string, number>();

function describe(err: unknown): { message: string; stack: string } {
  if (err instanceof Error) return { message: `${err.name}: ${err.message}`, stack: err.stack ?? "" };
  try {
    return { message: typeof err === "string" ? err : JSON.stringify(err) ?? String(err), stack: "" };
  } catch {
    return { message: String(err), stack: "" };
  }
}

/** The bundle the page runs, e.g. "index-B75qbaFG.js": which deploy the error belongs to. */
function build(): string {
  const src = document.querySelector<HTMLScriptElement>('script[src*="/assets/index-"]')?.getAttribute("src") ?? "";
  return src.split("/").pop() ?? "";
}

/** Whether to send now; remembers the send (K3). Exported for the tests. */
export function shouldSend(key: string, now: number): boolean {
  const last = lastSent.get(key);
  if (last !== undefined && now - last < ONCE_PER_MS) return false;
  if (lastSent.size > 100) lastSent.clear();
  lastSent.set(key, now);
  return true;
}

export function reportError(kind: ErrorKind, err: unknown, componentStack = ""): void {
  try {
    const { message, stack } = describe(err);
    if (!shouldSend(`${kind}|${message}`, Date.now())) return;
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const token = getAccessToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const body = JSON.stringify({
      kind,
      message: message.slice(0, 1000),
      stack: stack.slice(0, 4000),
      component_stack: componentStack.slice(0, 2000),
      path: window.location.pathname,
      build: build(),
    });
    void fetch("/api/v1/client-errors", { method: "POST", headers, body, keepalive: true, credentials: "omit" }).catch(
      () => {},
    );
  } catch {
    // never let the report itself break the page
  }
}

let installed = false;

export function installErrorReporting(): void {
  if (installed) return;
  installed = true;
  window.addEventListener("error", (e) => reportError("error", e.error ?? e.message));
  window.addEventListener("unhandledrejection", (e) => reportError("rejection", e.reason));
}
