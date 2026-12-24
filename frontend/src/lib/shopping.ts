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
