import { useQuery } from "@tanstack/react-query";
import Big from "big.js";
import { AlertTriangle, ArrowLeftRight, ChevronRight, ClipboardCheck, PackageMinus, PackagePlus, Receipt, Undo2, type LucideIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { Alert, Badge, cn } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useDateTime, useQty } from "@/lib/format";
import type { Dashboard, DocSummary, DocType, PlaceUsage } from "@/lib/types";
import { DocumentView } from "./documents/DocumentView";
import { statusTone } from "./inventory/InventoryListPage";

/** Short date and time for one-line rows: "Dec 3, 14:30"; a past year adds it: "Dec 28, 25, 14:30". */
const SHORT: Intl.DateTimeFormatOptions = { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" };

function useShortDate() {
  const dt = useDateTime();
  return (iso: string) => {
    const pastYear = dt(iso, { year: "numeric" }) !== dt(new Date().toISOString(), { year: "numeric" });
    return dt(iso, pastYear ? { ...SHORT, year: "2-digit" } : SHORT);
  };
}

/**
 * Requirements 2.1: positions, current stock by location, low stock, recent activity (every document type), counts.
 * Compact layout: one strip of tiles, then dense lists, one line per row; below them one block per site with a card
 * for its bar and its kitchen (owner, reply 148: each place separately, grouped by site). Two sites side by side
 * from 1536 px (narrower, four columns would leave no room for product names next to "1 btl + 350 ml / min 2 btl").
 */
export function DashboardPage() {
  const { t } = useTranslation();
  const qty = useQty();
  const dt = useDateTime();
  const short = useShortDate();
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api<Dashboard>("/dashboard"), refetchInterval: 60_000 });
  const d = q.data;

  return (
    <>
      <h1 className="mb-3 text-xl font-semibold tracking-tight">{t("dashboard.title")}</h1>
      {q.error && <Alert>{errorMessage(q.error, t)}</Alert>}
      {!d ? (
        !q.error && <p className="text-sm text-zinc-500">{t("common.loading")}</p>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <Tile
              label={t("dashboard.products")}
              value={String(d.product_count)}
              hint={t("dashboard.inStock", { count: d.in_stock_count })}
              to="/products"
            />
            <Tile
              label={t("dashboard.lowStock")}
              value={String(d.low_stock_count + d.low_at_location_count)}
              hint={
                d.low_at_location_count
                  ? t("dashboard.lowSplit", { total: d.low_stock_count, count: d.low_at_location_count })
                  : d.low_stock_count
                    ? t("dashboard.lowStockHint")
                    : t("dashboard.allAboveMin")
              }
              warn={d.low_stock_count + d.low_at_location_count > 0}
              to="/products"
            />
            <Tile
              label={t("dashboard.countsInProgress")}
              value={String(d.counts_in_progress)}
              hint={d.counts_in_progress ? t("dashboard.countsOpen") : t("dashboard.noneOpen")}
              to="/inventory"
            />
            {d.by_location.map((l) => (
              <Tile
                key={l.location_id}
                label={l.name}
                value={String(l.product_count)}
                hint={l.is_active ? t("dashboard.atLocation") : t("common.inactive")}
                title={t("dashboard.byLocation")}
                to="/stock"
                muted={!l.is_active}
              />
            ))}
          </div>

          <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-4">
            <Section title={t("dashboard.lowStock")} count={d.low_stock_count + d.low_at_location_count} link={{ to: "/products", label: t("dashboard.openProducts") }}>
              {d.low_stock.length === 0 && d.low_at_location.length === 0 ? (
                <Empty>{t("dashboard.allAboveMin")}</Empty>
              ) : (
                <Rows>
                  {d.low_at_location.length > 0 && d.low_stock.length > 0 && (
                    <li className="pt-1 text-[11px] font-medium uppercase tracking-wide text-zinc-400">{t("dashboard.lowTotal")}</li>
                  )}
                  {d.low_stock.map((p) => (
                    <li key={p.product_id} className="flex items-baseline justify-between gap-2 py-1.5">
                      <span className="min-w-0 truncate" title={`${p.name} · ${p.sku}`}>
                        {p.name} <span className="text-xs text-zinc-400">{p.sku}</span>
                      </span>
                      <span className="shrink-0 tabular-nums">
                        <span className="font-semibold text-red-700">{qty(p.total_qty_base, p).main}</span>
                        <span className="text-xs text-zinc-500"> / {t("dashboard.min", { qty: qty(p.min_stock_base, p).main })}</span>
                      </span>
                    </li>
                  ))}
                  {d.low_stock_count > d.low_stock.length && (
                    <li className="py-1.5 text-xs text-zinc-500">{t("dashboard.more", { count: d.low_stock_count - d.low_stock.length })}</li>
                  )}
                  {d.low_at_location.map((p) => (
                    <li key={`${p.location_id}-${p.product_id}`} className="flex items-baseline justify-between gap-2 py-1.5">
                      <span className="min-w-0 truncate" title={`${p.location_name} · ${p.name} · ${p.sku}`}>
                        <span className="text-xs text-zinc-500">{p.location_name} · </span>
                        {p.name}
                      </span>
                      <span className="shrink-0 tabular-nums">
                        <span className="font-semibold text-red-700">{qty(p.total_qty_base, p).main}</span>
                        <span className="text-xs text-zinc-500"> / {t("dashboard.min", { qty: qty(p.min_stock_base, p).main })}</span>
                      </span>
                    </li>
                  ))}
                  {d.low_at_location_count > d.low_at_location.length && (
                    <li className="py-1.5 text-xs text-zinc-500">{t("dashboard.more", { count: d.low_at_location_count - d.low_at_location.length })}</li>
                  )}
                </Rows>
              )}
            </Section>

            <Section title={t("dashboard.recentCounts")} link={{ to: "/inventory", label: t("dashboard.openAll") }}>
              {d.recent_inventories.length === 0 ? (
                <Empty>{t("inventory.empty")}</Empty>
              ) : (
                <Rows>
                  {d.recent_inventories.map((inv) => (
                    <li key={inv.id}>
                      <Link to={`/inventory/${inv.id}`} className="-mx-1.5 flex items-center justify-between gap-2 rounded-md px-1.5 py-1.5 hover:bg-zinc-50">
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate">{inv.location_name}</span>
                          <Badge tone={statusTone(inv.status)}>{t(`inventory.status.${inv.status}`)}</Badge>
                        </span>
                        <span
                          className="shrink-0 truncate text-xs text-zinc-500 tabular-nums"
                          title={inv.status === "in_progress" ? undefined : `${dt(inv.closed_at ?? inv.started_at)} · ${inv.closed_by_name ?? ""}`}
                        >
                          {inv.status === "in_progress"
                            ? t("inventory.progress", { counted: inv.counted_count, total: inv.line_count })
                            : [short(inv.closed_at ?? inv.started_at), inv.closed_by_name].filter(Boolean).join(" · ")}
                        </span>
                      </Link>
                    </li>
                  ))}
                </Rows>
              )}
            </Section>

            <Section title={t("dashboard.recentActivity")} link={{ to: "/journal", label: t("dashboard.openAll") }} className="md:col-span-2">
              <DocList docs={d.recent_activity} onOpen={setOpenDoc} />
            </Section>
          </div>

          {d.sites.length > 0 && (
            <div className="grid gap-3 2xl:grid-cols-2">
              {d.sites.map((site) => (
                <section key={site.site_id} aria-label={site.name}>
                  <h2 className="mb-1.5 text-sm font-semibold text-zinc-800">{site.name}</h2>
                  <div className="grid gap-3 md:grid-cols-2">
                    {site.places.map((place) => (
                      <PlaceCard key={place.location_id} data={place} usageDays={d.usage_days} forecastDays={d.forecast_days} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>
      )}
      {openDoc && <DocumentView id={openDoc} onClose={() => setOpenDoc(null)} />}
    </>
  );
}

/** The bar or the kitchen of a site: fact against ideal usage, then what runs out first there (items 6 and 7, replies 141-153). */
function PlaceCard({ data, usageDays, forecastDays }: { data: PlaceUsage; usageDays: number; forecastDays: number }) {
  const { t } = useTranslation();
  const qty = useQty();
  return (
    <Section title={t(`sites.kinds.${data.kind}`)} link={{ to: "/stock", label: t("dashboard.openStock") }}>
      <SubHead title={t("dashboard.usage", { days: usageDays })} right={t("dashboard.factIdeal")} hint={t("dashboard.factIdealHint")} />
      {data.top.length === 0 ? (
        <Empty>{t("dashboard.noUsage")}</Empty>
      ) : (
        <Rows>
          {data.top.map((p) => {
            const over = new Big(p.fact_base).minus(p.ideal_base);
            return (
              <li key={p.product_id} className="flex items-baseline justify-between gap-2 py-1.5">
                <span className="min-w-0 truncate" title={`${p.name} · ${p.sku}`}>
                  {p.name}
                </span>
                <span className="shrink-0 tabular-nums" title={over.gt(0) ? t("dashboard.loss", { qty: qty(over.toString(), p).main }) : undefined}>
                  <span className={cn("font-semibold", over.gt(0) && "text-amber-700")}>{qty(p.fact_base, p).main}</span>
                  <span className="text-xs text-zinc-500"> / {qty(p.ideal_base, p).main}</span>
                </span>
              </li>
            );
          })}
        </Rows>
      )}
      <SubHead title={t("dashboard.runningOut", { days: forecastDays })} hint={t("dashboard.runningOutHint", { days: usageDays })} />
      {data.running_out.length === 0 ? (
        <Empty>{t("dashboard.nothingRunsOut", { days: usageDays })}</Empty>
      ) : (
        <Rows>
          {data.running_out.map((p) => (
            <li key={p.product_id} className="flex items-baseline justify-between gap-2 py-1.5">
              <span className={cn("min-w-0 truncate", p.is_low && "text-red-700")} title={`${p.name} · ${p.sku}`}>
                {p.name}
              </span>
              <span className="shrink-0 tabular-nums">
                <span className="text-xs text-zinc-500">{qty(p.total_qty_base, p).main} · </span>
                <span className={cn("font-semibold", p.is_low && "text-red-700")}>{p.days_left === null ? "—" : t("dashboard.daysLeft", { days: p.days_left })}</span>
              </span>
            </li>
          ))}
        </Rows>
      )}
    </Section>
  );
}

function SubHead({ title, right, hint }: { title: string; right?: string; hint?: string }) {
  return (
    <div className="mt-1.5 flex items-baseline justify-between gap-2 text-[11px] font-medium uppercase tracking-wide text-zinc-400" title={hint}>
      <span className="truncate">{title}</span>
      {right && <span className="shrink-0 normal-case">{right}</span>}
    </div>
  );
}

function Tile({ label, value, hint, warn, muted, to, title }: { label: string; value: string; hint?: string; warn?: boolean; muted?: boolean; to: string; title?: string }) {
  return (
    <Link
      to={to}
      title={title}
      className={cn(
        "block min-w-0 rounded-lg border bg-white px-3 py-2 transition-colors",
        warn ? "border-red-200 bg-red-50/50 hover:border-red-400" : "border-zinc-200 hover:border-zinc-400",
        muted && "opacity-60",
      )}
    >
      <div className={cn("flex items-center gap-1 truncate text-xs font-medium", warn ? "text-red-700" : "text-zinc-500")}>
        {warn && <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden />}
        <span className="truncate">{label}</span>
      </div>
      <div className="flex items-baseline gap-1.5">
        <span className={cn("text-xl font-semibold tabular-nums tracking-tight", warn && "text-red-700")}>{value}</span>
        {hint && <span className={cn("truncate text-xs", warn ? "text-red-700" : "text-zinc-500")}>{hint}</span>}
      </div>
    </Link>
  );
}

function Section({ title, count, link, className, children }: { title: string; count?: number; link?: { to: string; label: string }; className?: string; children: ReactNode }) {
  return (
    <section className={cn("min-w-0 rounded-xl border border-zinc-200 bg-white px-3 py-2.5", className)}>
      <div className="mb-1 flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-1.5 text-sm font-semibold">
          {title}
          {count ? <Badge tone="red">{count}</Badge> : null}
        </h2>
        {link && (
          <Link to={link.to} className="inline-flex items-center text-xs text-zinc-600 hover:text-zinc-900">
            {link.label}
            <ChevronRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        )}
      </div>
      {children}
    </section>
  );
}

function Rows({ children }: { children: ReactNode }) {
  return <ul className="divide-y divide-zinc-100 text-sm">{children}</ul>;
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="py-1.5 text-sm text-zinc-500">{children}</p>;
}

const TYPE_ICON: Record<DocType, LucideIcon> = {
  receipt: PackagePlus,
  write_off: PackageMinus,
  transfer: ArrowLeftRight,
  inventory_adjustment: ClipboardCheck,
  reversal: Undo2,
};

/** One line per document of any type: icon, short date, what it was, who; lines count on the right. */
function DocList({ docs, onOpen }: { docs: DocSummary[]; onOpen: (id: string) => void }) {
  const { t } = useTranslation();
  const dt = useDateTime();
  const short = useShortDate();
  if (docs.length === 0) return <Empty>{t("dashboard.nothingYet")}</Empty>;
  return (
    <Rows>
      {docs.map((x) => {
        const pos = x.type === "write_off" && x.reason === "sales";
        const Icon = pos ? Receipt : TYPE_ICON[x.type];
        const what = x.type === "write_off" && x.reason ? t(`reasons.${x.reason}`) : t(`docTypes.${x.type}`);
        const info = [what, x.supplier || x.invoice_no || x.comment, x.created_by_name].filter(Boolean).join(" · ");
        return (
          <li key={x.id}>
            <button
              type="button"
              onClick={() => onOpen(x.id)}
              title={`${dt(x.doc_date)} · ${info}`}
              className="-mx-1.5 flex w-[calc(100%+0.75rem)] items-center gap-2 rounded-md px-1.5 py-1.5 text-left hover:bg-zinc-50"
            >
              <Icon className="h-4 w-4 shrink-0 text-zinc-400" aria-label={t(`docTypes.${x.type}`)} />
              <span className={cn("shrink-0 tabular-nums", x.reversed_by && "text-zinc-400 line-through")}>{short(x.doc_date)}</span>
              <span className="min-w-0 flex-1 truncate text-xs text-zinc-500">{info}</span>
              {x.reversed_by && <Badge>{t("dashboard.reversed")}</Badge>}
              <span className="shrink-0 text-xs text-zinc-500 tabular-nums">{t("dashboard.lines", { count: x.line_count })}</span>
            </button>
          </li>
        );
      })}
    </Rows>
  );
}
