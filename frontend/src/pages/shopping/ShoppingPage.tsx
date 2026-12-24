import { useMutation, useQueries, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, StickyNote } from "lucide-react";
import { Fragment, useEffect, useRef, useState, type ButtonHTMLAttributes, type CSSProperties, type FormEvent, type InputHTMLAttributes, type ReactNode } from "react";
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
  boughtState,
  cellText,
  chosenVariants,
  listKey,
  markBody,
  mergeRows,
  mondayOf,
  nameParts,
  plainQty,
  rowTick,
  sameDetail,
  saveMarkOptions,
  tickBought,
  toggleVariant,
  validDay,
  weekStart,
  type MarkBody,
  type MergedRow,
  type SiteList,
  type SiteMark,
  type ShopDay,
  type ShopItem,
  type ShopList,
  type ShopMark,
  type ShopMarkKind,
  type ShopRow,
  type ShopWeek,
} from "@/lib/shopping";
import { Segmented } from "../SitePage";

/**
 * Daily shopping checklist after the paper "Daily Shopping List - Songdo" (owner, agent-room replies 355-358), one per site.
 * Everyone fills in today's checklist (V / X, a variant, how many are left); the marks to buy make the shopping list,
 * where each is ticked "bought"; the history shows a week like the paper; admin and manager edit the items.
 * One list per site, no stores (owner, reply 380).
 */
type Tab = "check" | "list" | "week" | "catalog";

export function ShoppingPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const editor = can("manage_shopping");
  const raw = params.get("tab");
  const tab: Tab = raw === "list" || raw === "week" || (raw === "catalog" && editor) ? raw : "check";
  const day = validDay(params.get("day")); // a spoiled ?day= is today, not a crash (reply 493)
  const sites = useSites().data; // active sites only (GET /sites): the default is the first active one (reply 360, M3)
  const siteId = sites?.find((x) => String(x.id) === params.get("site"))?.id ?? sites?.[0]?.id ?? null;
  // To buy opens on every site at once, "All"; one site is a choice of its own, kept apart from the other tabs' (owner, reply 473)
  const buyAt = sites?.find((x) => String(x.id) === params.get("buy"))?.id ?? null;
  const allSites = tab === "list" && buyAt === null && !!sites && sites.length > 1;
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
        {sites && sites.length > 1 && tab === "list" && (
          <Segmented
            label={t("shopping.site")}
            value={buyAt === null ? "all" : String(buyAt)}
            options={[{ value: "all", label: t("shopping.allSites") }, ...sites.map((x) => ({ value: String(x.id), label: x.name }))]}
            onChange={(v) => set("buy", v === "all" ? null : v)}
          />
        )}
        {sites && sites.length > 1 && siteId !== null && tab !== "list" && (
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
          {tab === "list" &&
            (allSites ? (
              <AllSitesList sites={sites!} day={day} onDay={(d) => set("day", d)} />
            ) : (
              <ShoppingList key={buyAt ?? siteId} site={buyAt ?? siteId} day={day} onDay={(d) => set("day", d)} />
            ))}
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

function DayNav({ day, today, onDay, step = 1, label, extra }: { day: string; today: string; onDay: (d: string | null) => void; step?: number; label: string; extra?: ReactNode }) {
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
      {extra}
    </div>
  );
}

// ------------------------------------------------------------------ checklist
function Checklist({ site, day, onDay, onCatalog }: { site: number; day: string | null; onDay: (d: string | null) => void; onCatalog: (() => void) | null }) {
  const { t } = useTranslation();
  const dayKey = ["shopping", site, "day", day ?? "today"];
  const q = useQuery({
    queryKey: dayKey,
    queryFn: () => api<ShopDay>(day ? `/shopping/days/${day}?site_id=${site}` : `/shopping/today?site_id=${site}`),
  });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const d = q.data;
  const done = d.rows.filter((r) => r.mark).length;
  const total = d.rows.length;
  return (
    <>
      <DayNav
        day={d.business_date}
        today={d.today}
        onDay={onDay}
        label=""
        extra={total > 0 && <span className="text-sm text-zinc-600">{t("shopping.progress", { done, total })}</span>}
      />
      {total === 0 && (
        <p className="mb-3 text-sm text-zinc-600">
          {t("shopping.emptySite")}{" "}
          {onCatalog && (
            <Button variant="secondary" onClick={onCatalog}>
              {t("shopping.tabs.catalog")}
            </Button>
          )}
        </p>
      )}
      {total > 0 && (
        <Card className="p-3">
          {/* Compact (owner, replies 461, 465): on a PC two columns, the first half of the list down the first one.
              A grid, so a row with its note open never splits between the columns (reviewer, reply 466). */}
          <ul
            className="grid lg:grid-flow-col lg:grid-cols-2 lg:gap-x-10 lg:[grid-template-rows:repeat(var(--rows),auto)]"
            style={{ "--rows": Math.ceil(total / 2) } as CSSProperties}
          >
            {d.rows.map((r, i) => (
              <CheckRow
                key={`${r.item.id}:${r.mark?.marked_at ?? ""}`}
                // a line between rows, none above the first row of each column
                className={cn(i > 0 && "border-t border-zinc-100", i === Math.ceil(total / 2) && "lg:border-t-0")}
                dayKey={dayKey}
                day={d.business_date}
                item={r.item}
                mark={r.mark}
              />
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

function Mark({ on, tone, children, ...props }: { on: boolean; tone: "green" | "zinc"; children: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      aria-pressed={on}
      className={cn(
        "min-h-10 min-w-10 rounded-md border px-2 text-sm font-semibold lg:min-h-8 lg:min-w-9", // 40 px for a finger, 32 px on a PC (reply 465)
        on ? (tone === "green" ? "border-green-700 bg-green-600 text-white" : "border-zinc-700 bg-zinc-700 text-white") : "border-zinc-300 bg-white text-zinc-700 hover:bg-zinc-100",
      )}
      {...props}
    >
      {children}
    </button>
  );
}

function CheckRow({ className, dayKey, day, item, mark }: { className?: string; dayKey: QueryKey; day: string; item: ShopItem; mark: ShopMark | null }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const qc = useQueryClient();
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState(mark?.note ?? "");
  const [left, setLeft] = useState(plainQty(mark?.left_qty ?? null));
  const url = `/shopping/days/${day}/items/${item.id}`;
  const save = useMutation(saveMarkOptions(qc, dayKey, item.id, url, api));
  const put = (change: Partial<MarkBody>) => save.mutate(markBody(mark, change));
  const status = mark?.status ?? null;
  const badLeft = left.trim() !== "" && !/^\d+(\.\d{1,3})?$/.test(left.trim());
  const markedBy = mark ? t("shopping.markedBy", { who: mark.marked_by, when: fmt(mark.marked_at, { timeStyle: "short" }) }) : "";

  return (
    <li className={cn("py-0.5", className)}>
      <div className="flex flex-wrap items-center gap-2">
        {/* who and when: under the name on a phone, where a tooltip cannot be read (reviewer, reply 466); beside it on a PC */}
        {/* at least 7rem for the name: when the buttons do not fit beside it, they go under it instead of squeezing it */}
        <div className={cn("min-w-28 flex-1 lg:flex lg:items-baseline lg:gap-1.5", !item.is_active && "text-zinc-400 line-through")}>
          {/* a long name breaks after its slashes and never runs under the buttons (reply 461) */}
          <div className="font-medium leading-tight [overflow-wrap:anywhere] lg:flex-initial">
            {nameParts(item.name).map((part, i) => (
              <Fragment key={i}>
                {i > 0 && <wbr />}
                {part}
              </Fragment>
            ))}
          </div>
          {mark && (
            <div className="text-xs text-zinc-500 lg:min-w-0 lg:flex-1 lg:truncate" title={markedBy}>
              {markedBy}
              {mark.bought_at && <> · <Badge tone="green">{t("shopping.boughtBy", { who: mark.bought_by })}</Badge></>}
            </div>
          )}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-1">
          {item.mark_kind === "variant" ? (
            item.variants.map((v) => {
              const chosen = chosenVariants(mark);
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
              className={cn("w-20 lg:min-h-8", badLeft && "border-red-500")}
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
          <Button variant="ghost" className="!px-2 lg:min-h-8" aria-label={t("shopping.note")} disabled={!mark} title={mark ? t("shopping.note") : t("shopping.markFirst")} onClick={() => setNoteOpen((o) => !o)}>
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
    queryKey: listKey(site, day),
    queryFn: () => api<ShopList>(`/shopping/list?site_id=${site}${day ? `&day=${day}` : ""}`),
  });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const d = q.data;
  return (
    <>
      <DayNav day={d.business_date} today={d.today} onDay={onDay} label="" />
      {d.rows.length === 0 ? <p className="mb-4 text-sm text-zinc-600">{t("shopping.nothingToBuy")}</p> : <ListRows rows={d.rows} />}
      {d.earlier.length > 0 && (
        <>
          <h2 className="mb-1 mt-6 font-semibold">{t("shopping.earlierTitle")}</h2>
          <p className="mb-2 text-sm text-zinc-600">{t("shopping.earlierHint")}</p>
          <ListRows rows={d.earlier} dated={(iso) => fmt(`${iso}T12:00:00Z`, { weekday: "short", month: "short", day: "numeric" })} />
        </>
      )}
    </>
  );
}

function ListRows({ rows, dated }: { rows: ShopRow[]; dated?: (iso: string) => string }) {
  return (
    <Card className="p-3">
      <ul>
        {rows.map((r) => (
          <BoughtRow key={`${r.item.id}:${r.mark!.business_date}`} item={r.item} mark={r.mark!} dated={dated} />
        ))}
      </ul>
    </Card>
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

// ------------------------------------------------- To buy for every site at once
/**
 * Every active site's To buy in one list (owner, replies 463, 473; reviewer, reply 468): the same item of several
 * sites is one row, with a label per site that ordered it. The row's tick buys it everywhere (a half tick buys the
 * rest); each label has its own tick for that site only. A site whose list did not load is said so above the list.
 */
function AllSitesList({ sites, day, onDay }: { sites: { id: number; name: string }[]; day: string | null; onDay: (d: string | null) => void }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const qs = useQueries({
    queries: sites.map((s) => ({
      queryKey: listKey(s.id, day),
      queryFn: () => api<ShopList>(`/shopping/list?site_id=${s.id}${day ? `&day=${day}` : ""}`),
    })),
  });
  const parts: SiteList[] = sites.map((s, i) => ({ site: { id: s.id, name: s.name }, list: qs[i].data ?? null, error: qs[i].error }));
  const loaded = parts.filter((p) => p.list);
  const failed = parts.filter((p) => p.error && !p.list);
  if (!loaded.length) return failed.length ? <Alert>{failed.map((p) => `${p.site.name}: ${errorMessage(p.error, t)}`).join(" · ")}</Alert> : <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const first = loaded[0].list!;
  const now = mergeRows(loaded.map((p) => ({ site: p.site, rows: p.list!.rows })));
  const earlier = mergeRows(loaded.map((p) => ({ site: p.site, rows: p.list!.earlier })));
  const counts = loaded.map((p) => `${p.site.name} ${p.list!.rows.length}`).join(" · ");
  return (
    <>
      <DayNav
        day={first.business_date}
        today={first.today}
        onDay={onDay}
        label=""
        extra={<span className="text-sm text-zinc-600">{t("shopping.allCount", { sites: counts, n: now.length })}</span>}
      />
      {/* a site that did not load is never shown as nothing to buy (reviewer, reply 468) */}
      {failed.length > 0 && (
        <div className="mb-3">
          <Alert>{failed.map((p) => t("shopping.siteFailed", { site: p.site.name, error: errorMessage(p.error, t) })).join(" · ")}</Alert>
        </div>
      )}
      {now.length === 0 ? <p className="mb-4 text-sm text-zinc-600">{t("shopping.nothingToBuy")}</p> : <MergedRows rows={now} day={day} />}
      {earlier.length > 0 && (
        <>
          <h2 className="mb-1 mt-6 font-semibold">{t("shopping.earlierTitle")}</h2>
          <p className="mb-2 text-sm text-zinc-600">{t("shopping.earlierHint")}</p>
          <MergedRows rows={earlier} day={day} dated={(iso) => fmt(`${iso}T12:00:00Z`, { weekday: "short", day: "numeric" })} />
        </>
      )}
    </>
  );
}

function MergedRows({ rows, day, dated }: { rows: MergedRow[]; day: string | null; dated?: (iso: string) => string }) {
  return (
    <Card className="p-3">
      <ul>
        {rows.map((r) => (
          <MergedLine key={r.key} row={r} day={day} dated={dated} />
        ))}
      </ul>
    </Card>
  );
}

/** A tick that can show "half": some of the row's sites bought, the others not. */
function Tick({ state, ...props }: { state: "none" | "some" | "all" } & InputHTMLAttributes<HTMLInputElement>) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = state === "some";
  }, [state]);
  return <input ref={ref} type="checkbox" checked={state === "all"} {...props} />;
}

function MergedLine({ row, day, dated }: { row: MergedRow; day: string | null; dated?: (iso: string) => string }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<{ site: string; error: unknown }[]>([]);
  const state = boughtState(row);
  const same = sameDetail(row);
  const tick = async (marks: SiteMark[], bought: boolean) => {
    setBusy(true);
    setErrors(await tickBought(qc, day, marks, bought, api));
    setBusy(false);
  };
  const detail = (variants: string[], left: string | null) =>
    [variants.join(", "), left !== null ? t("shopping.leftN", { n: plainQty(left) }) : ""].filter(Boolean).join(" · ");
  return (
    <li className="py-0.5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {/* the tick and the name are one label, 40 px high: a finger hits the row, not a 20 px box (reviewer, reply 475) */}
        <label className={cn("inline-flex min-h-10 cursor-pointer items-center gap-3", state === "all" && "text-zinc-400 line-through")}>
          <Tick
            state={state}
            className="h-5 w-5 shrink-0"
            disabled={busy}
            onChange={() => {
              const next = rowTick(row);
              void tick(next.marks, next.bought);
            }}
          />
          <span>
            <span className="font-medium">{row.name}</span>
            {same && detail(same.variants, same.left) && <span> — {detail(same.variants, same.left)}</span>}
          </span>
        </label>
        {/* the sites that ordered it, each with its own tick (owner, reply 473) */}
        {row.marks.map((m) => {
          const done = m.mark.bought_at !== null;
          const own = same ? "" : detail(m.mark.variants, m.mark.left_qty);
          return (
            <label
              key={`${m.site.id}:${m.item.id}:${m.mark.business_date}`}
              className={cn(
                "inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-full border px-2.5 text-xs lg:min-h-7 lg:px-2", // the whole label is the tap target: 32 px on a phone
                done ? "border-green-200 bg-green-50 text-green-800 line-through" : "border-zinc-300 bg-zinc-50 text-zinc-700",
              )}
            >
              <input
                type="checkbox"
                className="h-3.5 w-3.5"
                checked={done}
                disabled={busy}
                aria-label={`${row.name} — ${m.site.name}`}
                onChange={(e) => void tick([m], e.target.checked)}
              />
              {m.site.name}
              {own && `: ${own}`}
              {dated && ` · ${dated(m.mark.business_date)}`}
            </label>
          );
        })}
      </div>
      <div className="pl-8">
        {row.marks
          .filter((m) => m.mark.note)
          .map((m) => (
            <span key={`n${m.site.id}:${m.item.id}`} className="block text-sm text-amber-800">
              {m.site.name}: {m.mark.note}
            </span>
          ))}
        {/* who bought it, as text: a tooltip cannot be opened with a finger (reviewer, reply 475) */}
        {row.marks
          .filter((m) => m.mark.bought_at !== null)
          .map((m) => (
            <span key={`b${m.site.id}:${m.item.id}`} className="block text-xs text-zinc-500">
              {m.site.name}: {t("shopping.boughtBy", { who: m.mark.bought_by })}
            </span>
          ))}
      </div>
      {errors.map((e) => (
        <div key={e.site} className="text-sm text-red-700">
          {e.site}: {errorMessage(e.error, t)}
        </div>
      ))}
    </li>
  );
}

// -------------------------------------------------------------------- history
function WeekGrid({ site, day, onDay }: { site: number; day: string | null; onDay: (d: string | null) => void }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const today = useQuery({ queryKey: ["shopping", site, "day", "today"], queryFn: () => api<ShopDay>(`/shopping/today?site_id=${site}`) }).data?.today;
  const start = weekStart(day, today);
  const q = useQuery({
    queryKey: ["shopping", site, "week", start],
    queryFn: () => api<ShopWeek>(`/shopping/week?site_id=${site}&start=${start}`),
    enabled: start !== null,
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
          <tbody>
              {w.rows.map((r) => (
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
        </table>
      </Card>
      <p className="mt-2 text-xs text-zinc-500">{t("shopping.legend")}</p>
    </>
  );
}

// -------------------------------------------------------------------- catalog
function Catalog({ site }: { site: number }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["shopping", site, "catalog"], queryFn: () => api<ShopItem[]>(`/shopping/catalog?site_id=${site}`) });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  return (
    <div className="space-y-4">
      <p className="text-sm text-zinc-600">{t("shopping.catalogHint")}</p>
      <Card className="p-3">
        <ul className="divide-y divide-zinc-100">
          {q.data.map((it) => (
            <ItemRow key={`${it.id}:${it.name}:${it.mark_kind}:${it.variants.join(",")}`} item={it} />
          ))}
        </ul>
        <NewItem site={site} />
      </Card>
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

function ItemRow({ item }: { item: ShopItem }) {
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
        <Button variant="ghost" onClick={() => save.mutate({ is_active: !item.is_active })}>
          {item.is_active ? t("shopping.hide") : t("shopping.show")}
        </Button>
      </form>
      {save.error && <div className="mt-1 text-sm text-red-700">{errorMessage(save.error, t)}</div>}
    </li>
  );
}

function NewItem({ site }: { site: number }) {
  const { t } = useTranslation();
  const refresh = useRefresh();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ShopMarkKind>("check");
  const [variants, setVariants] = useState("");
  const add = useMutation({
    mutationFn: () => api<ShopItem>("/shopping/items", { method: "POST", body: { site_id: site, name, mark_kind: kind, variants: kind === "variant" ? parseVariants(variants) : [] } }),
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
