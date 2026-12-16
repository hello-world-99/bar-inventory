import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, StickyNote } from "lucide-react";
import { useState, type ButtonHTMLAttributes, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { useSites } from "@/components/pickers";
import { Alert, Badge, Button, Card, Input, PageHeader, Select, cn } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useDateTime } from "@/lib/format";
import {
  addDays,
  cellText,
  markBody,
  mondayOf,
  plainQty,
  toggleVariant,
  type MarkBody,
  type ShopBlock,
  type ShopDay,
  type ShopItem,
  type ShopList,
  type ShopMark,
  type ShopMarkKind,
  type ShopStore,
  type ShopWeek,
} from "@/lib/shopping";
import { Segmented } from "../SitePage";

/**
 * Daily shopping checklist after the paper "Daily Shopping List - Songdo" (owner, agent-room replies 355-358), one per site.
 * Everyone fills in today's checklist (V / X, a variant, how many are left); the marks to buy make the shopping list,
 * where each is ticked "bought"; the history shows a week like the paper; admin and manager edit stores and items.
 */
type Tab = "check" | "list" | "week" | "catalog";

export function ShoppingPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const editor = can("manage_shopping");
  const raw = params.get("tab");
  const tab: Tab = raw === "list" || raw === "week" || (raw === "catalog" && editor) ? raw : "check";
  const day = params.get("day");
  const sites = useSites().data; // active sites only (GET /sites): the default is the first active one (reply 360, M3)
  const siteId = sites?.find((x) => String(x.id) === params.get("site"))?.id ?? sites?.[0]?.id ?? null;
  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };

  return (
    <>
      <PageHeader title={t("shopping.title")} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        {sites && sites.length > 1 && siteId !== null && (
          <Segmented
            label={t("shopping.site")}
            value={String(siteId)}
            options={sites.map((x) => ({ value: String(x.id), label: x.name }))}
            onChange={(v) => set("site", v)}
          />
        )}
        <Segmented
          label={t("shopping.view")}
          value={tab}
          options={[
            { value: "check", label: t("shopping.tabs.check") },
            { value: "list", label: t("shopping.tabs.list") },
            { value: "week", label: t("shopping.tabs.week") },
            ...(editor ? [{ value: "catalog" as Tab, label: t("shopping.tabs.catalog") }] : []),
          ]}
          onChange={(v) => set("tab", v === "check" ? null : v)}
        />
      </div>
      {siteId === null ? (
        <p className="text-sm text-zinc-500">{sites ? t("shopping.noSite") : t("common.loading")}</p>
      ) : (
        <>
          {tab === "check" && <Checklist key={siteId} site={siteId} day={day} onDay={(d) => set("day", d)} onCatalog={editor ? () => set("tab", "catalog") : null} />}
          {tab === "list" && <ShoppingList key={siteId} site={siteId} day={day} onDay={(d) => set("day", d)} />}
          {tab === "week" && <WeekGrid key={siteId} site={siteId} day={day} onDay={(d) => set("day", d)} />}
          {tab === "catalog" && <Catalog key={siteId} site={siteId} />}
        </>
      )}
    </>
  );
}

function useRefresh() {
  const qc = useQueryClient();
  return () => void qc.invalidateQueries({ queryKey: ["shopping"] });
}

function DayNav({ day, today, onDay, step = 1, label }: { day: string; today: string; onDay: (d: string | null) => void; step?: number; label: string }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const go = (d: string) => onDay(d >= today ? null : d);
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <Button variant="secondary" aria-label={t("shopping.earlier")} onClick={() => go(addDays(day, -step))}>
        <ChevronLeft size={16} />
      </Button>
      <span className="min-w-40 text-center text-sm font-medium">{label || fmt(`${day}T12:00:00Z`, { dateStyle: "full" })}</span>
      <Button variant="secondary" aria-label={t("shopping.later")} disabled={addDays(day, step) > today} onClick={() => go(addDays(day, step))}>
        <ChevronRight size={16} />
      </Button>
      {day !== today && (
        <Button variant="ghost" onClick={() => onDay(null)}>
          {t("shopping.today")}
        </Button>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ checklist
function Checklist({ site, day, onDay, onCatalog }: { site: number; day: string | null; onDay: (d: string | null) => void; onCatalog: (() => void) | null }) {
  const { t } = useTranslation();
  const q = useQuery({
    queryKey: ["shopping", site, "day", day ?? "today"],
    queryFn: () => api<ShopDay>(day ? `/shopping/days/${day}?site_id=${site}` : `/shopping/today?site_id=${site}`),
  });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const d = q.data;
  const done = d.stores.reduce((n, b) => n + b.rows.filter((r) => r.mark).length, 0);
  const total = d.stores.reduce((n, b) => n + b.rows.length, 0);
  return (
    <>
      <DayNav day={d.business_date} today={d.today} onDay={onDay} label="" />
      {total === 0 ? (
        <p className="mb-3 text-sm text-zinc-600">
          {t("shopping.emptySite")}{" "}
          {onCatalog && (
            <Button variant="secondary" onClick={onCatalog}>
              {t("shopping.tabs.catalog")}
            </Button>
          )}
        </p>
      ) : (
        <p className="mb-3 text-sm text-zinc-600">{t("shopping.progress", { done, total })}</p>
      )}
      <div className="space-y-4">
        {d.stores.map((b) => (
          <Card key={b.store.id} className="p-3">
            <h2 className="font-semibold">{b.store.name}</h2>
            {b.store.note && <p className="text-sm text-zinc-600">{b.store.note}</p>}
            <ul className="mt-2 divide-y divide-zinc-100">
              {b.rows.map((r) => (
                <CheckRow key={`${r.item.id}:${r.mark?.marked_at ?? ""}`} day={d.business_date} item={r.item} mark={r.mark} />
              ))}
            </ul>
          </Card>
        ))}
      </div>
    </>
  );
}

function Mark({ on, tone, children, ...props }: { on: boolean; tone: "green" | "zinc"; children: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      aria-pressed={on}
      className={cn(
        "min-h-10 min-w-10 rounded-md border px-2 text-sm font-semibold",
        on ? (tone === "green" ? "border-green-700 bg-green-600 text-white" : "border-zinc-700 bg-zinc-700 text-white") : "border-zinc-300 bg-white text-zinc-700 hover:bg-zinc-100",
      )}
      {...props}
    >
      {children}
    </button>
  );
}

function CheckRow({ day, item, mark }: { day: string; item: ShopItem; mark: ShopMark | null }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const refresh = useRefresh();
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState(mark?.note ?? "");
  const [left, setLeft] = useState(plainQty(mark?.left_qty ?? null));
  const url = `/shopping/days/${day}/items/${item.id}`;
  const save = useMutation({
    mutationFn: async (body: MarkBody | null) => {
      if (body) await api<ShopMark>(url, { method: "PUT", body });
      else await api<void>(url, { method: "DELETE" });
    },
    onSettled: refresh,
  });
  const put = (change: Partial<MarkBody>) => save.mutate(markBody(mark, change));
  const status = mark?.status ?? null;
  const badLeft = left.trim() !== "" && !/^\d+(\.\d{1,3})?$/.test(left.trim());

  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className={cn("min-w-0 flex-1", !item.is_active && "text-zinc-400 line-through")}>
          <div className="font-medium">{item.name}</div>
          {mark && (
            <div className="text-xs text-zinc-500">
              {t("shopping.markedBy", { who: mark.marked_by, when: fmt(mark.marked_at, { timeStyle: "short" }) })}
              {mark.bought_at && <> · <Badge tone="green">{t("shopping.boughtBy", { who: mark.bought_by })}</Badge></>}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {item.mark_kind === "variant" ? (
            item.variants.map((v) => {
              const chosen = status === "buy" ? mark!.variants : [];
              return (
                <Mark
                  key={v}
                  on={chosen.includes(v)}
                  tone="green"
                  disabled={save.isPending}
                  onClick={() => {
                    const next = toggleVariant(item, chosen, v);
                    if (next.length) put({ status: "buy", variants: next });
                    else save.mutate(null);
                  }}
                >
                  {v}
                </Mark>
              );
            })
          ) : (
            <Mark on={status === "buy"} tone="green" disabled={save.isPending} onClick={() => (status === "buy" ? save.mutate(null) : put({ status: "buy" }))}>
              V
            </Mark>
          )}
          <Mark on={status === "skip"} tone="zinc" disabled={save.isPending} onClick={() => (status === "skip" ? save.mutate(null) : put({ status: "skip", variants: [] }))}>
            X
          </Mark>
          {item.mark_kind === "count" && (
            <Input
              className={cn("w-20", badLeft && "border-red-500")}
              inputMode="decimal"
              placeholder={t("shopping.left")}
              aria-label={t("shopping.left")}
              value={left}
              disabled={!mark}
              title={mark ? undefined : t("shopping.markFirst")}
              onChange={(e) => setLeft(e.target.value.replace(",", "."))}
              onBlur={() => {
                const v = left.trim() || null;
                if (mark && !badLeft && plainQty(mark.left_qty) !== (v ?? "")) put({ left_qty: v });
              }}
            />
          )}
          <Button variant="ghost" aria-label={t("shopping.note")} disabled={!mark} title={mark ? t("shopping.note") : t("shopping.markFirst")} onClick={() => setNoteOpen((o) => !o)}>
            <StickyNote size={16} className={mark?.note ? "text-amber-600" : undefined} />
          </Button>
        </div>
      </div>
      {mark?.note && !noteOpen && <div className="mt-1 text-sm text-amber-800">{mark.note}</div>}
      {noteOpen && mark && (
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            put({ note });
            setNoteOpen(false);
          }}
        >
          <Input className="flex-1" value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} placeholder={t("shopping.notePlaceholder")} autoFocus />
          <Button type="submit" variant="secondary">
            {t("common.save")}
          </Button>
        </form>
      )}
      {save.error && <div className="mt-1 text-sm text-red-700">{errorMessage(save.error, t)}</div>}
    </li>
  );
}

// --------------------------------------------------------------- shopping list
function ShoppingList({ site, day, onDay }: { site: number; day: string | null; onDay: (d: string | null) => void }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const q = useQuery({
    queryKey: ["shopping", site, "list", day ?? "today"],
    queryFn: () => api<ShopList>(`/shopping/list?site_id=${site}${day ? `&day=${day}` : ""}`),
  });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const d = q.data;
  return (
    <>
      <DayNav day={d.business_date} today={d.today} onDay={onDay} label="" />
      {d.stores.length === 0 && <p className="mb-4 text-sm text-zinc-600">{t("shopping.nothingToBuy")}</p>}
      <ListBlocks blocks={d.stores} />
      {d.earlier.length > 0 && (
        <>
          <h2 className="mb-1 mt-6 font-semibold">{t("shopping.earlierTitle")}</h2>
          <p className="mb-2 text-sm text-zinc-600">{t("shopping.earlierHint")}</p>
          <ListBlocks blocks={d.earlier} dated={(iso) => fmt(`${iso}T12:00:00Z`, { weekday: "short", month: "short", day: "numeric" })} />
        </>
      )}
    </>
  );
}

function ListBlocks({ blocks, dated }: { blocks: ShopBlock[]; dated?: (iso: string) => string }) {
  return (
    <div className="space-y-3">
      {blocks.map((b) => (
        <Card key={b.store.id} className="p-3">
          <h3 className="font-semibold">{b.store.name}</h3>
          {b.store.note && <p className="text-sm text-zinc-600">{b.store.note}</p>}
          <ul className="mt-1">
            {b.rows.map((r) => (
              <BoughtRow key={`${r.item.id}:${r.mark!.business_date}`} item={r.item} mark={r.mark!} dated={dated} />
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}

function BoughtRow({ item, mark, dated }: { item: ShopItem; mark: ShopMark; dated?: (iso: string) => string }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const toggle = useMutation({
    mutationFn: (bought: boolean) => api<ShopMark>(`/shopping/days/${mark.business_date}/items/${item.id}/bought`, { method: "PUT", body: { bought } }),
    onSettled: refresh,
  });
  const done = mark.bought_at !== null;
  return (
    <li className="py-1.5">
      <label className="flex cursor-pointer items-start gap-3">
        <input type="checkbox" className="mt-1 h-5 w-5" checked={done} disabled={toggle.isPending} onChange={(e) => toggle.mutate(e.target.checked)} />
        <span className={cn("flex-1", done && "text-zinc-400 line-through")}>
          <span className="font-medium">{item.name}</span>
          {mark.variants.length > 0 && <span> — {mark.variants.join(", ")}</span>}
          {mark.left_qty !== null && <span className="text-zinc-600"> ({t("shopping.leftN", { n: plainQty(mark.left_qty) })})</span>}
          {dated && <span className="text-zinc-500"> · {dated(mark.business_date)}</span>}
          {mark.note && <span className="block text-sm text-amber-800">{mark.note}</span>}
          {done && <span className="block text-xs text-zinc-500">{t("shopping.boughtBy", { who: mark.bought_by })}</span>}
        </span>
      </label>
      {toggle.error && <div className="text-sm text-red-700">{errorMessage(toggle.error, t)}</div>}
    </li>
  );
}

// -------------------------------------------------------------------- history
function WeekGrid({ site, day, onDay }: { site: number; day: string | null; onDay: (d: string | null) => void }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const today = useQuery({ queryKey: ["shopping", site, "day", "today"], queryFn: () => api<ShopDay>(`/shopping/today?site_id=${site}`) }).data?.today;
  const start = mondayOf(day ?? today ?? "");
  const q = useQuery({
    queryKey: ["shopping", site, "week", start],
    queryFn: () => api<ShopWeek>(`/shopping/week?site_id=${site}&start=${start}`),
    enabled: !!(day ?? today),
  });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const w = q.data;
  const short = (iso: string) => fmt(`${iso}T12:00:00Z`, { weekday: "short", day: "numeric" });
  return (
    <>
      <DayNav day={w.days[0]} today={mondayOf(w.today)} onDay={(d) => onDay(d)} step={7} label={`${short(w.days[0])} – ${short(w.days[6])}`} />
      <Card className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="text-xs text-zinc-500">
              <th className="sticky left-0 z-10 bg-white px-2 py-2 text-left">{t("shopping.item")}</th>
              {w.days.map((d) => (
                <th key={d} className={cn("px-2 py-2 text-center", d === w.today && "bg-amber-50")}>
                  {short(d)}
                </th>
              ))}
            </tr>
          </thead>
          {w.stores.map((b) => (
            <tbody key={b.store.id}>
              <tr className="bg-zinc-100">
                <td colSpan={8} className="sticky left-0 px-2 py-1 font-semibold">
                  {b.store.name}
                </td>
              </tr>
              {b.rows.map((r) => (
                <tr key={r.item.id} className="border-t border-zinc-100">
                  <td className="sticky left-0 z-10 max-w-44 truncate bg-white px-2 py-1" title={r.item.name}>
                    {r.item.name}
                  </td>
                  {r.marks.map((m, i) => (
                    <td
                      key={w.days[i]}
                      className={cn(
                        "whitespace-nowrap px-2 py-1 text-center",
                        m?.status === "buy" && (m.bought_at ? "bg-green-100 text-green-900" : "font-semibold text-green-800"),
                        m?.status === "skip" && "text-zinc-400",
                      )}
                      title={
                        m
                          ? [
                              m.item_name !== r.item.name ? m.item_name : "",
                              t("shopping.markedBy", { who: m.marked_by, when: fmt(m.marked_at) }),
                              m.bought_at ? t("shopping.boughtBy", { who: m.bought_by }) : "",
                              m.note,
                            ]
                              .filter(Boolean)
                              .join("\n")
                          : undefined
                      }
                    >
                      {cellText(m)}
                      {m?.note ? "*" : ""}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </Card>
      <p className="mt-2 text-xs text-zinc-500">{t("shopping.legend")}</p>
    </>
  );
}

// -------------------------------------------------------------------- catalog
function Catalog({ site }: { site: number }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["shopping", site, "catalog"], queryFn: () => api<ShopStore[]>(`/shopping/catalog?site_id=${site}`) });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  return (
    <div className="space-y-4">
      <p className="text-sm text-zinc-600">{t("shopping.catalogHint")}</p>
      {q.data.map((s) => (
        <StoreCard key={s.id} store={s} stores={q.data} />
      ))}
      <NewStore site={site} />
    </div>
  );
}

function MoveButtons({ url }: { url: string }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const move = useMutation({ mutationFn: (direction: "up" | "down") => api<void>(url, { method: "POST", body: { direction } }), onSettled: refresh });
  return (
    <>
      <Button variant="ghost" aria-label={t("shopping.up")} disabled={move.isPending} onClick={() => move.mutate("up")}>
        <ArrowUp size={14} />
      </Button>
      <Button variant="ghost" aria-label={t("shopping.down")} disabled={move.isPending} onClick={() => move.mutate("down")}>
        <ArrowDown size={14} />
      </Button>
    </>
  );
}

function StoreCard({ store, stores }: { store: ShopStore; stores: ShopStore[] }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const [name, setName] = useState(store.name);
  const [note, setNote] = useState(store.note);
  const save = useMutation({
    mutationFn: (body: Partial<Pick<ShopStore, "name" | "note" | "is_active">>) => api<ShopStore>(`/shopping/stores/${store.id}`, { method: "PATCH", body }),
    onSettled: refresh,
  });
  const changed = name.trim() !== store.name || note.trim() !== store.note;
  return (
    <Card className={cn("p-3", !store.is_active && "opacity-60")}>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ name, note });
        }}
      >
        <Input className="w-44 font-semibold" value={name} maxLength={64} required onChange={(e) => setName(e.target.value)} aria-label={t("shopping.storeName")} />
        <Input className="min-w-48 flex-1" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder={t("shopping.storeNote")} aria-label={t("shopping.storeNote")} />
        {changed && (
          <Button type="submit" variant="secondary" disabled={save.isPending}>
            {t("common.save")}
          </Button>
        )}
        <MoveButtons url={`/shopping/stores/${store.id}/move`} />
        <Button variant="ghost" onClick={() => save.mutate({ is_active: !store.is_active })}>
          {store.is_active ? t("shopping.hide") : t("shopping.show")}
        </Button>
        {!store.is_active && <Badge>{t("common.inactive")}</Badge>}
      </form>
      {save.error && <div className="mt-1 text-sm text-red-700">{errorMessage(save.error, t)}</div>}
      <ul className="mt-2 divide-y divide-zinc-100">
        {store.items.map((it) => (
          <ItemRow key={`${it.id}:${it.name}:${it.mark_kind}:${it.variants.join(",")}:${it.store_id}`} item={it} stores={stores} />
        ))}
      </ul>
      <NewItem storeId={store.id} />
    </Card>
  );
}

const parseVariants = (s: string) =>
  s
    .split(/[,/]/)
    .map((v) => v.trim())
    .filter(Boolean);

function KindSelect({ value, onChange }: { value: ShopMarkKind; onChange: (k: ShopMarkKind) => void }) {
  const { t } = useTranslation();
  return (
    <Select className="w-36" value={value} onChange={(e) => onChange(e.target.value as ShopMarkKind)} aria-label={t("shopping.kind")}>
      <option value="check">{t("shopping.kinds.check")}</option>
      <option value="variant">{t("shopping.kinds.variant")}</option>
      <option value="count">{t("shopping.kinds.count")}</option>
    </Select>
  );
}

function ItemRow({ item, stores }: { item: ShopItem; stores: ShopStore[] }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const [name, setName] = useState(item.name);
  const [kind, setKind] = useState<ShopMarkKind>(item.mark_kind);
  const [variants, setVariants] = useState(item.variants.join("/"));
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<ShopItem>(`/shopping/items/${item.id}`, { method: "PATCH", body }),
    onSettled: refresh,
  });
  const changed = name.trim() !== item.name || kind !== item.mark_kind || (kind === "variant" && parseVariants(variants).join("/") !== item.variants.join("/"));
  return (
    <li className={cn("py-2", !item.is_active && "opacity-60")}>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ name, mark_kind: kind, ...(kind === "variant" ? { variants: parseVariants(variants) } : {}) });
        }}
      >
        <Input className="min-w-40 flex-1" value={name} maxLength={100} required onChange={(e) => setName(e.target.value)} aria-label={t("shopping.item")} />
        <KindSelect value={kind} onChange={setKind} />
        {kind === "variant" && (
          <Input className="w-32" value={variants} onChange={(e) => setVariants(e.target.value)} placeholder="T/CZ" aria-label={t("shopping.variants")} />
        )}
        {changed && (
          <Button type="submit" variant="secondary" disabled={save.isPending}>
            {t("common.save")}
          </Button>
        )}
        <MoveButtons url={`/shopping/items/${item.id}/move`} />
        <Select className="w-36" value={item.store_id} onChange={(e) => save.mutate({ store_id: Number(e.target.value) })} aria-label={t("shopping.moveTo")}>
          {stores.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
        <Button variant="ghost" onClick={() => save.mutate({ is_active: !item.is_active })}>
          {item.is_active ? t("shopping.hide") : t("shopping.show")}
        </Button>
      </form>
      {save.error && <div className="mt-1 text-sm text-red-700">{errorMessage(save.error, t)}</div>}
    </li>
  );
}

function NewItem({ storeId }: { storeId: number }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ShopMarkKind>("check");
  const [variants, setVariants] = useState("");
  const add = useMutation({
    mutationFn: () => api<ShopItem>("/shopping/items", { method: "POST", body: { store_id: storeId, name, mark_kind: kind, variants: kind === "variant" ? parseVariants(variants) : [] } }),
    onSuccess: () => {
      setName("");
      setVariants("");
      setKind("check");
    },
    onSettled: refresh,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };
  return (
    <form onSubmit={submit} className="mt-2 flex flex-wrap items-center gap-2 border-t border-zinc-100 pt-2">
      <Input className="min-w-40 flex-1" value={name} maxLength={100} required onChange={(e) => setName(e.target.value)} placeholder={t("shopping.newItem")} />
      <KindSelect value={kind} onChange={setKind} />
      {kind === "variant" && <Input className="w-32" value={variants} onChange={(e) => setVariants(e.target.value)} placeholder="T/CZ" aria-label={t("shopping.variants")} required />}
      <Button type="submit" variant="secondary" disabled={add.isPending}>
        {t("common.create")}
      </Button>
      {add.error && <div className="w-full text-sm text-red-700">{errorMessage(add.error, t)}</div>}
    </form>
  );
}

function NewStore({ site }: { site: number }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const add = useMutation({
    mutationFn: () => api<ShopStore>("/shopping/stores", { method: "POST", body: { site_id: site, name, note } }),
    onSuccess: () => {
      setName("");
      setNote("");
    },
    onSettled: refresh,
  });
  return (
    <Card className="p-3">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <Input className="w-44" value={name} maxLength={64} required onChange={(e) => setName(e.target.value)} placeholder={t("shopping.newStore")} />
        <Input className="min-w-48 flex-1" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder={t("shopping.storeNote")} />
        <Button type="submit" disabled={add.isPending}>
          {t("common.create")}
        </Button>
      </form>
      {add.error && <div className="mt-1 text-sm text-red-700">{errorMessage(add.error, t)}</div>}
    </Card>
  );
}
