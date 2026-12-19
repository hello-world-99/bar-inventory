import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "@/auth/AuthContext";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Alert, Badge, Button, Card, cn } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useDateTime, useQty } from "@/lib/format";
import type { DailyDay, DailyItem, DailyReport, Inventory } from "@/lib/types";

/**
 * The evening count of a site's kitchen and its comparison with the POS file (owner, replies 184-188: variant "v + comparison").
 * Counting itself is the usual count screen; this tab starts tonight's count and shows fact against the file, per day.
 */
export function DailyCountTab({ kitchenId, day, onDay }: { kitchenId: number; day: string | null; onDay: (d: string | null) => void }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  const fmtDate = useDateTime();
  const report = useQuery({
    queryKey: ["daily", kitchenId, day ?? "today"],
    queryFn: () => api<DailyReport>(`/daily-counts/report?location_id=${kitchenId}${day ? `&day=${day}` : ""}`),
  });
  const week = useQuery({
    queryKey: ["daily-week", kitchenId],
    queryFn: () => api<DailyDay[]>(`/daily-counts/week?location_id=${kitchenId}`),
  });
  const start = useMutation({
    mutationFn: () => api<Inventory>("/daily-counts", { method: "POST", body: { location_id: kitchenId } }),
    onSuccess: (inv) => {
      void qc.invalidateQueries({ queryKey: ["daily"] });
      void qc.invalidateQueries({ queryKey: ["daily-week"] });
      nav(`/inventory/${inv.id}`);
    },
  });
  // a count started by a stray tap stays "In progress" and gets in the way of the real one (task 401): asked first
  const [asking, setAsking] = useState(false);
  const date = (iso: string) => fmtDate(`${iso}T12:00:00Z`, { weekday: "short", day: "numeric", month: "short" });

  if (report.error) return <Alert>{errorMessage(report.error, t)}</Alert>;
  const r = report.data;
  if (!r) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const isToday = r.business_date === r.today;

  return (
    <div className="grid gap-3 lg:grid-cols-[1fr_16rem]">
      <div className="min-w-0 space-y-3">
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-xs font-medium text-zinc-500">{r.location_name}</p>
              <p className="text-2xl font-semibold tracking-tight">{date(r.business_date)}</p>
              <p className="text-xs text-zinc-500">{isToday ? t("daily.todayHint") : t("daily.pastDay")}</p>
            </div>
            <div className="flex items-center gap-2">
              {r.count_status === "completed" && <Badge tone="green">{t("daily.done")}</Badge>}
              {r.count_status === "in_progress" && (
                <Link to={`/inventory/${r.count_id}`}>
                  <Button>{t("daily.continue")}</Button>
                </Link>
              )}
              {r.count_status === null && isToday && can("inventory_count") && (
                <Button disabled={start.isPending} onClick={() => setAsking(true)}>
                  {t("daily.start")}
                </Button>
              )}
              {r.count_status === null && !isToday && <Badge tone="amber">{t("daily.notCounted")}</Badge>}
            </div>
          </div>
          {start.error && !asking && (
            <div className="mt-3">
              <Alert>{errorMessage(start.error, t)}</Alert>
            </div>
          )}
        </Card>
        {asking && (
          <ConfirmDialog
            title={t("daily.startTitle", { place: r.location_name })}
            confirm={t("daily.start")}
            pending={start.isPending}
            error={start.error}
            onConfirm={() => start.mutate()}
            onClose={() => {
              start.reset();
              setAsking(false);
            }}
          >
            {t("daily.startText")}
          </ConfirmDialog>
        )}

        {r.pos_status === "none" && <p className="text-sm text-amber-700">{t("daily.waitingFile")}</p>}
        {r.pos_status === "draft" && <p className="text-sm text-zinc-500">{t("daily.draftFile")}</p>}
        {!r.previous_count_id && r.count_status && <p className="text-xs text-zinc-500">{t("daily.noYesterday")}</p>}
        {r.yesterday_pos_missing && <p className="text-sm text-amber-700">{t("daily.yesterdayPosMissing")}</p>}

        <DailyTable r={r} />
      </div>

      <Card className="h-fit p-0">
        <h2 className="flex items-center justify-between border-b border-zinc-100 px-3 py-2 text-sm font-semibold">
          {t("daily.week")}
          <Link to={`/inventory?location=${kitchenId}`} className="text-xs font-normal text-zinc-500 hover:underline">
            {t("daily.allCounts")}
          </Link>
        </h2>
        <ul className="divide-y divide-zinc-100">
          {(week.data ?? []).map((d) => (
            <li key={d.business_date}>
              <button
                type="button"
                onClick={() => onDay(d.business_date === r.today ? null : d.business_date)}
                className={cn("flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm hover:bg-zinc-50", d.business_date === r.business_date && "bg-zinc-100")}
              >
                <span>{date(d.business_date)}</span>
                <span className="flex gap-1">
                  {d.count_status === "completed" ? <Badge tone="green">✓</Badge> : d.count_status === "in_progress" ? <Badge tone="amber">…</Badge> : <Badge>—</Badge>}
                  {d.red_count > 0 && <Badge tone="red">{d.red_count}</Badge>}
                  {d.pos_status === "none" && <span className="text-xs text-zinc-400">{t("daily.noFileShort")}</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

function DailyTable({ r }: { r: DailyReport }) {
  const { t } = useTranslation();
  const qty = useQty();
  const q = (v: string | null, i: DailyItem) => (v === null ? "—" : qty(v, i).main);
  const rows = [...r.items].sort((a, b) => Number(b.red) - Number(a.red));
  if (rows.length === 0) return <p className="text-sm text-zinc-500">{t("daily.empty")}</p>;
  return (
    <Card className="overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-zinc-500">
          <tr className="border-b border-zinc-100">
            <th className="px-3 py-2 font-medium">{t("daily.product")}</th>
            <th className="px-3 py-2 text-right font-medium">{t("daily.start_")}</th>
            <th className="px-3 py-2 text-right font-medium">{t("daily.in")}</th>
            <th className="px-3 py-2 text-right font-medium">{t("daily.left")}</th>
            <th className="px-3 py-2 text-right font-medium">{t("daily.fact")}</th>
            <th className="px-3 py-2 text-right font-medium">{t("daily.file")}</th>
            <th className="px-3 py-2 text-right font-medium" title={t("daily.diffHint", { pct: r.diff_pct })}>
              {t("daily.diff")}
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100 tabular-nums">
          {rows.map((i) => (
            <tr key={i.product_id} className={cn(i.red && "bg-red-50 text-red-800")}>
              <td className="px-3 py-1.5">
                <span className="font-medium">{i.name}</span>
              </td>
              <td className="px-3 py-1.5 text-right" title={i.start_base !== null && !i.start_counted ? t("daily.bookStart") : undefined}>
                {q(i.start_base, i)}
                {i.start_base !== null && !i.start_counted && "*"}
              </td>
              <td className="px-3 py-1.5 text-right">{i.in_base !== null && Number(i.in_base) !== 0 ? q(i.in_base, i) : "—"}</td>
              <td className="px-3 py-1.5 text-right">{q(i.end_base, i)}</td>
              <td className="px-3 py-1.5 text-right font-medium">{q(i.fact_base, i)}</td>
              <td className="px-3 py-1.5 text-right">{q(i.ideal_base, i)}</td>
              <td className="px-3 py-1.5 text-right font-medium">
                {i.diff_base === null ? "—" : `${Number(i.diff_base) > 0 ? "+" : ""}${qty(i.diff_base, i).main}`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="border-t border-zinc-100 px-3 py-2 text-xs text-zinc-500">{t("daily.legend", { pct: r.diff_pct })}</p>
    </Card>
  );
}
