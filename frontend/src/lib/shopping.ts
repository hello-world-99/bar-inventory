/** Daily shopping checklist, one list of items per site without stores (owner, agent-room replies 355-358, 380): types and small pure helpers. */
import type { QueryClient, QueryKey } from "@tanstack/react-query";

export type ShopMarkKind = "check" | "variant" | "count";
export type ShopMarkStatus = "buy" | "skip";

export interface ShopItem {
  id: number;
  site_id: number;
  name: string;
  mark_kind: ShopMarkKind;
  variants: string[];
  is_active: boolean;
}

export interface ShopMark {
  business_date: string;
  status: ShopMarkStatus;
  variants: string[];
  left_qty: string | null;
  note: string;
  item_name: string;
  marked_by: string;
  marked_at: string;
  bought_by: string | null;
  bought_at: string | null;
}

export interface ShopRow {
  item: ShopItem;
  mark: ShopMark | null;
}

export interface ShopDay {
  site_id: number;
  business_date: string;
  today: string;
  rows: ShopRow[];
}

export interface ShopList {
  site_id: number;
  business_date: string;
  today: string;
  rows: ShopRow[];
  earlier: ShopRow[];
}

export interface ShopWeek {
  site_id: number;
  days: string[];
  today: string;
  rows: { item: ShopItem; marks: (ShopMark | null)[] }[];
}

export interface MarkBody {
  status: ShopMarkStatus;
  variants: string[];
  left_qty: string | null;
  note: string;
}

/** "2026-12-16" + n days (calendar arithmetic in UTC: no time zone can shift a plain date). */
export function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** The Monday of the week of `iso` (the paper's columns run M T W T F S S). */
export function mondayOf(iso: string): string {
  const wd = new Date(`${iso}T00:00:00Z`).getUTCDay(); // 0 = Sunday
  return addDays(iso, -((wd + 6) % 7));
}

/**
 * The day from the address (?day=) when it is a real date written as YYYY-MM-DD, else null (today). A spoiled link,
 * "2026-13-40" or "abc", used to reach the date arithmetic and bring History down (reviewer, reply 485; owner, 493).
 */
export function validDay(raw: string | null): string | null {
  if (!raw || !/^\d{4}-\d{2}-\d{2}$/.test(raw)) return null;
  const d = new Date(`${raw}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === raw ? raw : null;
}

/**
 * The Monday of the week History shows: of the chosen day, else of today; null while neither is known. Today comes
 * from a request of its own, and History opened before it came back (straight from To buy, All, or on another site)
 * took the Monday of "" and the page fell over with "Invalid time value" (owner, agent-room reply 481).
 */
export function weekStart(day: string | null, today: string | undefined): string | null {
  const base = day ?? today;
  return base ? mondayOf(base) : null;
}

/** The body that keeps a mark as it is except for `change`. */
export function markBody(mark: ShopMark | null, change: Partial<MarkBody>): MarkBody {
  return {
    status: mark?.status ?? "buy",
    variants: mark?.variants ?? [],
    left_qty: mark?.left_qty ?? null,
    note: mark?.note ?? "",
    ...change,
  };
}

/** Variant buttons: toggling one in or out of the chosen set, kept in the item's order. Empty = no V. */
export function toggleVariant(item: Pick<ShopItem, "variants">, chosen: string[], v: string): string[] {
  const set = new Set(chosen);
  if (set.has(v)) set.delete(v);
  else set.add(v);
  return item.variants.filter((x) => set.has(x));
}

/** The variants a mark has chosen: none unless it says "buy". */
export function chosenVariants(mark: ShopMark | null): string[] {
  return mark?.status === "buy" ? mark.variants : [];
}

/** The day's checklist with one item's mark replaced. */
export function withMark(day: ShopDay, itemId: number, mark: ShopMark | null): ShopDay {
  return { ...day, rows: day.rows.map((r) => (r.item.id === itemId ? { ...r, mark } : r)) };
}

/**
 * Saving one row of the checklist (V / X / a variant / left / note): PUT a mark, or DELETE it for null.
 * The server's answer goes into the day's cached checklist at once, before the refetch: the buttons come back
 * as soon as the request ends, and a tap made then must start from this answer. Starting from the checklist
 * loaded before it, a second variant tapped right after the first was sent alone and replaced the first
 * (owner, agent-room reply 462).
 */
export function saveMarkOptions(
  qc: QueryClient,
  dayKey: QueryKey,
  itemId: number,
  url: string,
  call: <T>(path: string, opts?: { method?: string; body?: unknown }) => Promise<T>,
) {
  return {
    mutationFn: async (body: MarkBody | null): Promise<ShopMark | null> => {
      if (body) return call<ShopMark>(url, { method: "PUT", body });
      await call<void>(url, { method: "DELETE" });
      return null;
    },
    onSuccess: (mark: ShopMark | null) => {
      qc.setQueryData<ShopDay>(dayKey, (day) => day && withMark(day, itemId, mark));
    },
    // not awaited, as before: the buttons do not wait for the checklist to come back
    onSettled: () => void qc.invalidateQueries({ queryKey: ["shopping"] }),
  };
}

// ------------------------------------------------- To buy for every site at once (owner, replies 463, 473)
/** One site's To buy as loaded, or why it did not load. */
export interface SiteList {
  site: { id: number; name: string };
  list: ShopList | null;
  error: unknown;
}

/** One mark of a merged row: its site, the site's own item and the mark with its own day. */
export interface SiteMark {
  site: { id: number; name: string };
  item: ShopItem;
  mark: ShopMark;
}

/** Items of several sites that are the same thing: matched on the current name (reviewer, reply 468). */
export interface MergedRow {
  key: string;
  name: string;
  marks: SiteMark[];
}

/** Case and spaces do not make another item: " Black  pepper " is "black pepper". */
export function nameKey(name: string): string {
  return name.trim().replace(/\s+/g, " ").toLowerCase();
}

/**
 * Rows of several sites merged by item name, in the order of the first site's list; an item the first site does not
 * have follows, in the order of its own site. Inactive sites are not passed in, so their marks are not shown here.
 */
export function mergeRows(parts: { site: { id: number; name: string }; rows: ShopRow[] }[]): MergedRow[] {
  const out: MergedRow[] = [];
  const byKey = new Map<string, MergedRow>();
  for (const { site, rows } of parts) {
    for (const r of rows) {
      if (!r.mark) continue;
      const key = nameKey(r.item.name);
      let row = byKey.get(key);
      if (!row) {
        row = { key, name: r.item.name, marks: [] };
        byKey.set(key, row);
        out.push(row);
      }
      row.marks.push({ site, item: r.item, mark: r.mark });
    }
  }
  return out;
}

/** The row's tick: none, some ("half") or all of its marks bought. */
export function boughtState(row: MergedRow): "none" | "some" | "all" {
  const n = row.marks.filter((m) => m.mark.bought_at !== null).length;
  return n === 0 ? "none" : n === row.marks.length ? "all" : "some";
}

/** Tapping the row's tick: "all" takes it off every mark; "none" or "some" buys the marks not bought yet (reply 468). */
export function rowTick(row: MergedRow): { bought: boolean; marks: SiteMark[] } {
  const all = boughtState(row) === "all";
  return { bought: !all, marks: row.marks.filter((m) => (m.mark.bought_at !== null) === all) };
}

/** The variants and the "left" of a merged row when every site has the same ones, else null (then each site shows its own). */
export function sameDetail(row: MergedRow): { variants: string[]; left: string | null } | null {
  const [first, ...rest] = row.marks;
  if (!first) return null;
  const same = rest.every((m) => m.mark.variants.join("/") === first.mark.variants.join("/") && m.mark.left_qty === first.mark.left_qty);
  return same ? { variants: first.mark.variants, left: first.mark.left_qty } : null;
}

/** A site's To buy with one mark replaced (the server's answer to a tick), on the day it belongs to. */
export function withListMark(list: ShopList, itemId: number, mark: ShopMark): ShopList {
  const swap = (rows: ShopRow[]) =>
    rows.map((r) => (r.item.id === itemId && r.mark?.business_date === mark.business_date ? { ...r, mark } : r));
  return { ...list, rows: swap(list.rows), earlier: swap(list.earlier) };
}

/** The query key of one site's To buy. */
export const listKey = (siteId: number, day: string | null) => ["shopping", siteId, "list", day ?? "today"];

/**
 * Ticks "bought" on or off for several marks, each on its own day and item (reviewer, reply 468). Every answer goes
 * into its site's cached list at once, as in reply 462, so a quick second tap starts from it. A failed one does not
 * stop the others: their errors come back, named by site. The lists are loaded again afterwards.
 */
export async function tickBought(
  qc: QueryClient,
  day: string | null,
  marks: SiteMark[],
  bought: boolean,
  call: <T>(path: string, opts?: { method?: string; body?: unknown }) => Promise<T>,
): Promise<{ site: string; error: unknown }[]> {
  const results = await Promise.allSettled(
    marks.map(async (m) => {
      const saved = await call<ShopMark>(`/shopping/days/${m.mark.business_date}/items/${m.item.id}/bought`, { method: "PUT", body: { bought } });
      qc.setQueryData<ShopList>(listKey(m.site.id, day), (list) => list && withListMark(list, m.item.id, saved));
    }),
  );
  void qc.invalidateQueries({ queryKey: ["shopping"] });
  return results.flatMap((r, i) => (r.status === "rejected" ? [{ site: marks[i].site.name, error: r.reason }] : []));
}

/** A name cut after each slash, where a narrow row may break it: "Coke/Sprite" -> ["Coke/", "Sprite"]. */
export function nameParts(name: string): string[] {
  return name.split(/(?<=\/)/);
}

/** "2.000" -> "2"; "2.500" -> "2.5". */
export function plainQty(q: string | null): string {
  if (q === null || q === "") return "";
  return q.includes(".") ? q.replace(/0+$/, "").replace(/\.$/, "") : q;
}

/** A cell of the history grid, as it would be written on the paper. */
export function cellText(mark: ShopMark | null): string {
  if (!mark) return "";
  const left = mark.left_qty !== null ? ` #${plainQty(mark.left_qty)}` : "";
  if (mark.status === "skip") return `X${left}`;
  return `${mark.variants.length ? mark.variants.join("/") : "V"}${left}`;
}
