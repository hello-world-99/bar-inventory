import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Big from "big.js";
import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { useActiveLocations } from "@/components/pickers";
import { Alert, Badge, Card, cn, Input, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useAppSettings, useDateTime, useQty } from "@/lib/format";
import type { CountReport, Inventory, InventoryLine } from "@/lib/types";
import { DocumentsPage } from "../documents/DocumentsPage";
import { Segmented } from "../SitePage";

/**
 * "Write-offs" became "Count reports" (owner, replies 221/231; reviewer, 222): completed counts with expected,
 * counted, the difference and a reason per line. The write-offs themselves are the second tab, nothing is lost.
 */
export function CountReportsPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  // reports for everyone, the write-offs tab stays admin + manager (owner, reply 234)
  const writeOffs = can("manual_write_off");
  const tab = writeOffs && params.get("tab") === "write-offs" ? "write-offs" : "reports";
  if (!writeOffs) return <ReportList />;
  return (
    <>
      <div className="mb-4">
        <Segmented
          label={t("nav.writeOffs")}
          value={tab}
          options={[
            { value: "reports", label: t("reports.tab") },
            { value: "write-offs", label: t("reports.writeOffsTab") },
          ]}
          onChange={(v) => setParams(v === "reports" ? {} : { tab: v }, { replace: true })}
        />
      </div>
      {tab === "reports" ? <ReportList /> : <DocumentsPage key="write_off" type="write_off" />}
    </>
  );
}

function ReportList() {
  const { t } = useTranslation();
  const nav = useNavigate();
  const dt = useDateTime();
  const locations = useActiveLocations().data ?? [];
  const [loc, setLoc] = useState("");
  const q = useQuery({
    queryKey: ["count-reports", loc],
    queryFn: () => api<CountReport[]>(`/inventories/reports?limit=50${loc ? `&location_id=${loc}` : ""}`),
  });
  return (
    <>
      <PageHeader title={t("reports.title")} />
      <p className="-mt-2 mb-3 text-sm text-zinc-500">{t("reports.explain")}</p>
      {q.error && <Alert>{errorMessage(q.error, t)}</Alert>}
      <div className="mb-3 max-w-xs">
        <Select value={loc} onChange={(e) => setLoc(e.target.value)} aria-label={t("docs.location")}>
          <option value="">{t("inventory.allPlaces")}</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </Select>
      </div>
      {q.data?.length === 0 && (
        <Card>
          <p className="text-sm text-zinc-500">{t("reports.empty")}</p>
        </Card>
      )}
      {!!q.data?.length && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-zinc-500">
              <tr className="border-b border-zinc-100">
                <th className="px-3 py-2 font-medium">{t("inventory.colDate")}</th>
                <th className="px-3 py-2 font-medium">{t("docs.location")}</th>
                <th className="px-3 py-2 font-medium">{t("reports.differences")}</th>
                <th className="px-3 py-2 font-medium">{t("reports.withoutReason")}</th>
                <th className="hidden px-3 py-2 font-medium md:table-cell">{t("inventory.colClosed")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {q.data.map((r) => (
                <tr key={r.id} className="cursor-pointer hover:bg-zinc-50" onClick={() => nav(`/write-offs/${r.id}`)}>
                  <td className="whitespace-nowrap px-3 py-2">
                    <Link to={`/write-offs/${r.id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                      {r.business_date ?? dt(r.started_at, { dateStyle: "medium" })}
                    </Link>
                    <span className="ml-1 text-xs text-zinc-400">#{r.id}</span>
                  </td>
                  <td className="px-3 py-2">{r.location_name}</td>
                  <td className="px-3 py-2">
                    {r.pos_status === "none" ? (
                      <span className="text-xs text-amber-700">{t("inventory.noReportShort")}</span>
                    ) : r.diff_count === 0 ? (
                      <Badge tone="green">{t("reports.noDiff")}</Badge>
                    ) : (
                      <span className="flex flex-wrap gap-1">
                        <Badge>{t("reports.diffCount", { count: r.diff_count })}</Badge>
                        {r.red_count > 0 && <Badge tone="red">{t("reports.redCount", { count: r.red_count })}</Badge>}
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2">{r.missing_reason > 0 ? <Badge tone="amber">{r.missing_reason}</Badge> : <span className="text-zinc-400">—</span>}</td>
                  <td className="hidden px-3 py-2 text-xs text-zinc-500 md:table-cell">
                    {r.closed_at ? t("inventory.closedBy.completed", { when: dt(r.closed_at), who: r.closed_by_name }) : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}

type Shown = InventoryLine & { exp: string | null; diff: string | null };

/** Expected and difference as the count screen shows them: a kitchen by the POS file (none without it), else the
 * value the count was set against. */
function shownLines(inv: Inventory): Shown[] {
  return inv.lines.map((l) => {
    const exp = inv.pos_status ? (l.expected_pos_base ?? null) : l.expected_base;
    const diff = l.counted_base !== null && exp !== null ? new Big(l.counted_base).minus(exp).toString() : null;
    return { ...l, exp, diff };
  });
}

export function CountReportPage() {
  const { id } = useParams();
  const { t } = useTranslation();
  const dt = useDateTime();
  const qty = useQty();
  const pct = useAppSettings().data?.usage_diff_pct ?? 10;
  const [filter, setFilter] = useState<"diff" | "missing" | "all">("diff");
  const q = useQuery({ queryKey: ["inventory", Number(id)], queryFn: () => api<Inventory>(`/inventories/${id}`) });
  const inv = q.data;
  if (!inv) return <PageHeader title={q.error ? errorMessage(q.error, t) : t("common.loading")} />;
  const all = shownLines(inv).sort((a, b) => a.category_name.localeCompare(b.category_name) || a.product_name.localeCompare(b.product_name));
  const differs = (l: Shown) => l.diff !== null && !new Big(l.diff).eq(0);
  const lines = all.filter((l) => (filter === "all" ? true : filter === "diff" ? differs(l) : differs(l) && !l.diff_reason));
  const red = (l: Shown) => {
    if (!differs(l)) return false;
    const d = new Big(l.diff!).abs();
    const e = l.exp !== null && new Big(l.exp).gt(0) ? new Big(l.exp) : new Big(0);
    return d.gte(l.unit_size) && d.times(100).gt(e.times(pct));
  };
  const sign = (s: string) => (new Big(s).gt(0) ? "+" : "");

  return (
    <>
      <Link to="/write-offs" className="mb-3 inline-flex items-center gap-1 text-sm text-zinc-600 hover:text-zinc-900">
        <ArrowLeft className="h-4 w-4" /> {t("reports.title")}
      </Link>
      <PageHeader title={`${inv.location_name} · ${inv.business_date ?? dt(inv.started_at, { dateStyle: "medium" })}`} />
      <p className="-mt-2 mb-3 text-sm text-zinc-500">
        #{inv.id} · {inv.closed_at ? t("inventory.closedBy.completed", { when: dt(inv.closed_at), who: inv.closed_by_name }) : t(`inventory.status.${inv.status}`)}
        {" · "}
        <Link to={`/inventory/${inv.id}`} className="underline">
          {t("reports.openCount")}
        </Link>
      </p>
      {inv.pos_status && (
        <p className={cn("mb-3 text-sm", inv.pos_status === "none" ? "font-medium text-amber-700" : "text-zinc-500")}>
          {t(inv.pos_status === "none" ? "inventory.expectedNoPos" : "inventory.expectedByPos", { day: inv.pos_day })}
        </p>
      )}
      {inv.status !== "completed" && <Alert>{t("reports.notCompleted")}</Alert>}
      <div className="mb-3 max-w-xs">
        <Select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)} aria-label={t("reports.show")}>
          <option value="diff">{t("reports.filter.diff")}</option>
          <option value="missing">{t("reports.filter.missing")}</option>
          <option value="all">{t("reports.filter.all")}</option>
        </Select>
      </div>
      <Card className="overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-zinc-500">
            <tr className="border-b border-zinc-100">
              <th className="px-3 py-2 font-medium">{t("daily.product")}</th>
              <th className="px-3 py-2 text-right font-medium">{t("inventory.expected")}</th>
              <th className="px-3 py-2 text-right font-medium">{t("inventory.counted")}</th>
              <th className="px-3 py-2 text-right font-medium">{t("reports.diff")}</th>
              <th className="min-w-[16rem] px-3 py-2 font-medium">{t("reports.reason")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {lines.map((l) => (
              <tr key={l.product_id} className={cn(red(l) && "bg-red-50/50")}>
                <td className="px-3 py-2">
                  <div className="font-medium">{l.product_name}</div>
                  <div className="text-xs text-zinc-500">{l.category_name}</div>
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-zinc-600">
                  {l.exp !== null ? qty(l.exp, l).main : inv.pos_status === "none" ? <span className="text-xs text-amber-700">{t("inventory.noReportShort")}</span> : "—"}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{l.counted_base !== null ? qty(l.counted_base, l).main : "—"}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                  {l.diff !== null && !new Big(l.diff).eq(0) ? (
                    <span className={cn("font-medium", red(l) ? "text-red-700" : new Big(l.diff).lt(0) ? "text-red-600" : "text-emerald-700")}>
                      {sign(l.diff)}
                      {qty(l.diff, l).main}
                      {l.exp !== null && new Big(l.exp).gt(0) && (
                        <span className="ml-1 text-xs text-zinc-500">({sign(l.diff)}{new Big(l.diff).div(l.exp).times(100).round(0).toString()}%)</span>
                      )}
                    </span>
                  ) : l.diff !== null ? (
                    <span className="text-zinc-400">0</span>
                  ) : (
                    ""
                  )}
                </td>
                <td className="px-3 py-2">{inv.status === "completed" && (differs(l) || l.diff_reason) ? <ReasonCell inv={inv} line={l} /> : null}</td>
              </tr>
            ))}
            {lines.length === 0 && (
              <tr>
                <td colSpan={5} className="py-8 text-center text-sm text-zinc-500">
                  {filter === "all" ? t("common.noResults") : t("reports.nothingToExplain")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </Card>
    </>
  );
}

const QUICK = ["spoilage", "breakage", "staff", "spill", "countError"] as const;

/** Free text with quick picks; saved on Enter or leaving the field. Explains only: the stock never changes. */
function ReasonCell({ inv, line }: { inv: Inventory; line: Shown }) {
  const { t } = useTranslation();
  const dt = useDateTime();
  const qc = useQueryClient();
  const [text, setText] = useState(line.diff_reason ?? "");
  const save = useMutation({
    mutationFn: (reason: string) =>
      api<InventoryLine>(`/inventories/${inv.id}/lines/${line.product_id}/reason`, { method: "PUT", body: { reason, version: line.version } }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["inventory", inv.id] });
      void qc.invalidateQueries({ queryKey: ["count-reports"] });
    },
  });
  const commit = (v: string) => {
    if (v.trim() !== (line.diff_reason ?? "")) save.mutate(v.trim());
  };
  return (
    <div className="space-y-1">
      <Input
        value={text}
        maxLength={500}
        placeholder={t("reports.reasonPlaceholder")}
        aria-label={t("reports.reason")}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => commit(text)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit(text);
          }
        }}
      />
      {!text && (
        <div className="flex flex-wrap gap-1">
          {QUICK.map((k) => (
            <button
              key={k}
              type="button"
              className="rounded-full border border-zinc-200 px-2 py-0.5 text-xs text-zinc-600 hover:bg-zinc-100"
              onClick={() => {
                const v = t(`reports.quick.${k}`);
                setText(v);
                commit(v);
              }}
            >
              {t(`reports.quick.${k}`)}
            </button>
          ))}
        </div>
      )}
      {save.error && <p className="text-xs text-red-600">{errorMessage(save.error, t)}</p>}
      {line.diff_reason && line.diff_reason_at && (
        <p className="text-xs text-zinc-400">{t("reports.reasonBy", { who: line.diff_reason_by_name, when: dt(line.diff_reason_at) })}</p>
      )}
    </div>
  );
}
