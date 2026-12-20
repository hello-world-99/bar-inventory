import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import type { AppSettings, BackupStatus } from "@/lib/types";
import { useDateTime } from "@/lib/format";
import { TimeInput } from "@/components/DateInputs";
import { isTime } from "@/lib/dateInput";

const TIMEZONES: string[] =
  typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : ["UTC", "Asia/Seoul", "Europe/Moscow"];

export function SettingsPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings"], queryFn: () => api<AppSettings>("/settings") });
  const [d, setD] = useState<AppSettings | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (q.data) {
      setD({ ...q.data, business_day_starts_at: q.data.business_day_starts_at.slice(0, 5) });
    }
  }, [q.data]);

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<AppSettings>("/settings", { method: "PATCH", body }),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      void qc.invalidateQueries();
      setSaved(true);
    },
  });

  if (!d || !q.data) return <PageHeader title={t("settings.title")} />;

  function submit(e: FormEvent) {
    e.preventDefault();
    setSaved(false);
    if (!d || !isTime(d.business_day_starts_at)) return; // the field is outlined red
    const body: Record<string, unknown> = {
      timezone: d.timezone, business_day_starts_at: d.business_day_starts_at, blind_count: d.blind_count,
      usage_diff_pct: d.usage_diff_pct,
    };
    // currency and exchange rate are hidden for now (owner, reply 69); the API still has them
    save.mutate(body);
  }

  const tzs = TIMEZONES.includes(d.timezone) ? TIMEZONES : [d.timezone, ...TIMEZONES];

  return (
    <>
      <PageHeader title={t("settings.title")} />
      <Card className="max-w-2xl">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          {save.error && (
            <div className="sm:col-span-2">
              <Alert>{errorMessage(save.error, t)}</Alert>
            </div>
          )}
          {saved && (
            <div className="sm:col-span-2">
              <Alert tone="green">{t("common.saved")}</Alert>
            </div>
          )}
          <Field label={t("settings.timezone")}>
            <Select value={d.timezone} onChange={(e) => setD({ ...d, timezone: e.target.value })}>
              {tzs.map((z) => (
                <option key={z} value={z}>
                  {z}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("settings.businessDayStart")} hint={t("settings.businessDayHint")}>
            <TimeInput value={d.business_day_starts_at} onChange={(v) => setD({ ...d, business_day_starts_at: v })} required />
          </Field>
          <Field label={t("settings.usageDiffPct")} hint={t("settings.usageDiffPctHint")}>
            <Input
              type="number"
              min={1}
              max={100}
              required
              value={d.usage_diff_pct}
              onChange={(e) => setD({ ...d, usage_diff_pct: Number(e.target.value) })}
            />
          </Field>
          <label className="flex items-start gap-3 sm:col-span-2">
            <input type="checkbox" className="mt-1 h-4 w-4" checked={d.blind_count} onChange={(e) => setD({ ...d, blind_count: e.target.checked })} />
            <span>
              <span className="block text-sm font-medium text-zinc-700">{t("settings.blindCount")}</span>
              <span className="block text-xs text-zinc-500">{t("settings.blindCountHint")}</span>
            </span>
          </label>
          <div className="sm:col-span-2">
            <Button type="submit" disabled={save.isPending}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      </Card>
      <BackupsCard />
    </>
  );
}

/** GB as Cloudflare counts them (10^9 bytes). */
const gb = (b: number) => `${(b / 1e9).toFixed(2)} GB`;
const iso = (epoch: number) => new Date(epoch * 1000).toISOString();

/** Settings → Backups (owner, reply 436): dumps fresh, the R2 copy working, the bucket size against its cap. */
function BackupsCard() {
  const { t } = useTranslation();
  const dt = useDateTime();
  const q = useQuery({
    queryKey: ["backup-status"],
    queryFn: () => api<BackupStatus>("/settings/backup-status"),
    refetchInterval: 5 * 60_000,
  });
  const s = q.data;
  if (q.isError && !s) {
    // not silently gone: the admin must tell "no block" from "broken" (reviewer, reply 440)
    return (
      <Card className="mt-6 max-w-2xl">
        <h2 className="mb-3 text-base font-semibold">{t("settings.backups.title")}</h2>
        <Alert>{errorMessage(q.error, t)}</Alert>
      </Card>
    );
  }
  if (!s) return null;
  const r2 = s.r2;
  const counted = r2 && r2.used_bytes !== null && r2.cap_bytes !== null && r2.warn_bytes !== null;
  const pct = counted ? Math.min(100, (r2.used_bytes! / r2.cap_bytes!) * 100) : 0;
  const overWarn = counted && r2.used_bytes! > r2.warn_bytes!;
  return (
    <Card className="mt-6 max-w-2xl">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h2 className="text-base font-semibold">{t("settings.backups.title")}</h2>
        {s.available && !s.stale && (
          <Badge tone={s.healthy ? "green" : "red"}>{s.healthy ? t("settings.backups.ok") : t("settings.backups.problem")}</Badge>
        )}
      </div>
      {!s.available ? (
        <Alert>{t("settings.backups.unavailable")}</Alert>
      ) : (
        <div className="grid gap-3 text-sm">
          {s.stale && <Alert>{t("settings.backups.stale", { time: dt(iso(s.checked_at!)) })}</Alert>}
          {!s.healthy && s.problem && (
            <pre className="whitespace-pre-wrap break-words rounded-lg border border-red-200 bg-red-50 px-3 py-2 font-sans text-red-800">
              {s.problem}
            </pre>
          )}
          <div className="text-xs text-zinc-500">{t("settings.backups.checked", { time: dt(iso(s.checked_at!)) })}</div>
          <div>
            <div className="font-medium text-zinc-700">{t("settings.backups.r2")}</div>
            {!s.r2_configured ? (
              <div className="text-zinc-500">{t("settings.backups.r2Off")}</div>
            ) : !counted ? (
              <div className="text-zinc-500">{t("settings.backups.r2NotCounted")}</div>
            ) : (
              <div className="mt-1 grid gap-1">
                <div className={overWarn ? "text-red-700" : undefined}>
                  {t("settings.backups.used", { used: gb(r2.used_bytes!), cap: gb(r2.cap_bytes!), warn: gb(r2.warn_bytes!) })}
                </div>
                <div className="h-2 overflow-hidden rounded bg-zinc-100" aria-hidden>
                  <div className={overWarn ? "h-full bg-red-500" : "h-full bg-emerald-500"} style={{ width: `${pct}%` }} />
                </div>
                {r2.forecast_bytes !== null && (
                  <div className={r2.forecast_bytes > r2.cap_bytes! ? "text-red-700" : "text-zinc-600"}>
                    {t("settings.backups.forecast", { forecast: gb(r2.forecast_bytes) })}
                  </div>
                )}
                {r2.counted_at !== null && (
                  <div className="text-xs text-zinc-500">{t("settings.backups.counted", { time: dt(iso(r2.counted_at)) })}</div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
