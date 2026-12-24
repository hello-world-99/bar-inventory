import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Pencil, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { useSites } from "@/components/pickers";
import { Alert, Badge, Button, Card, Input, PageHeader, cn } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useDateTime } from "@/lib/format";
import { hm, shiftMinutes, teamTotals, weekParam, type MyWeek, type Person, type Shift, type ShiftBody, type TeamWeek } from "@/lib/hours";
import { addDays, mondayOf } from "@/lib/shopping";
import { Segmented } from "../SitePage";

/**
 * Work hours (owner, agent-room replies 501, 507). "My hours": one's own shifts, start and end, a site each; staff
 * change only today's (the hours day runs from 12:00, so a night shift is today until noon: reply 511). "Team" (admin, manager): everyone but the admin, hours by
 * day and the week's total. No breaks, no money: hours only.
 */
type Tab = "mine" | "team";

export function HoursPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const own = can("hours_own");
  const team = can("hours_team");
  const tab: Tab = (params.get("tab") === "team" && team) || !own ? "team" : "mine";
  const week = weekParam(params.get("week"));
  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
  return (
    <>
      <PageHeader title={t("hours.title")} />
      {own && team && (
        <div className="mb-4">
          <Segmented
            label={t("hours.title")}
            value={tab}
            options={[
              { value: "mine", label: t("hours.mine") },
              { value: "team", label: t("hours.team") },
            ]}
            onChange={(v) => set("tab", v === "mine" ? null : v)}
          />
        </div>
      )}
      {tab === "mine" ? <MyHours week={week} onWeek={(w) => set("week", w)} /> : <TeamHours week={week} onWeek={(w) => set("week", w)} site={params.get("site")} onSite={(s) => set("site", s)} />}
    </>
  );
}

// ------------------------------------------------------------------ shared
function useShortDay() {
  const fmt = useDateTime();
  return (iso: string) => fmt(`${iso}T12:00:00Z`, { weekday: "short", day: "numeric", month: "short" });
}

function WeekNav({ week, today, onWeek, total }: { week: string; today: string; onWeek: (w: string | null) => void; total?: number }) {
  const { t } = useTranslation();
  const short = useShortDay();
  const thisWeek = mondayOf(today);
  const go = (w: string) => onWeek(w >= thisWeek ? null : w);
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <Button variant="secondary" aria-label={t("hours.earlier")} onClick={() => go(addDays(week, -7))}>
        <ChevronLeft size={16} />
      </Button>
      <span className="min-w-40 text-center text-sm font-medium">
        {short(week)} – {short(addDays(week, 6))}
      </span>
      <Button variant="secondary" aria-label={t("hours.later")} disabled={addDays(week, 7) > thisWeek} onClick={() => go(addDays(week, 7))}>
        <ChevronRight size={16} />
      </Button>
      {week !== thisWeek && (
        <Button variant="ghost" onClick={() => onWeek(null)}>
          {t("hours.thisWeek")}
        </Button>
      )}
      {total !== undefined && <span className="ml-auto text-sm font-semibold">{t("hours.weekTotal", { hours: hm(total) })}</span>}
    </div>
  );
}

function useSiteNames() {
  const sites = useSites().data ?? [];
  const names = new Map(sites.map((s) => [s.id, s.name]));
  return { sites, name: (id: number) => names.get(id) ?? `#${id}` };
}

function ShiftLine({ shift, onEdit }: { shift: Shift; onEdit?: () => void }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const { name } = useSiteNames();
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
      <span className="font-medium tabular-nums">
        {shift.start} – {shift.end}
      </span>
      <span className="text-zinc-500">{name(shift.site_id)}</span>
      <span className="font-semibold tabular-nums">{hm(shift.minutes)}</span>
      {shift.by_other && (
        <Badge tone="amber">
          {shift.updated_by
            ? t("hours.editedBy", { name: shift.updated_by, when: fmt(shift.updated_at!, { dateStyle: "short", timeStyle: "short" }) })
            : t("hours.addedBy", { name: shift.created_by })}
        </Badge>
      )}
      {onEdit && (
        <Button variant="ghost" className="ml-auto !px-2" aria-label={t("hours.edit")} onClick={onEdit}>
          <Pencil size={16} />
        </Button>
      )}
      {shift.note && <span className="w-full text-xs text-zinc-500">{shift.note}</span>}
    </div>
  );
}

// ------------------------------------------------------------------ the form
interface FormState {
  shift?: Shift; // editing this one
  day: string;
  userId?: number; // someone else's (Team)
  who?: string;
  start: string; // the default start: this person's latest shift
  siteId: number | null;
}

function ShiftForm({ form, dayStart, onClose }: { form: FormState; dayStart: string; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const short = useShortDay();
  const { sites, name } = useSiteNames();
  const s0 = form.shift;
  const [siteId, setSiteId] = useState<number | null>(s0?.site_id ?? form.siteId ?? sites[0]?.id ?? null);
  const [start, setStart] = useState(s0?.start ?? form.start);
  const [end, setEnd] = useState(s0?.end ?? "");
  const [note, setNote] = useState(s0?.note ?? "");
  const [sure, setSure] = useState(false);
  const minutes = shiftMinutes(start, end, dayStart);
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["hours"] });
    onClose();
  };
  const save = useMutation({
    mutationFn: (body: ShiftBody) =>
      s0 ? api<Shift>(`/hours/shifts/${s0.id}`, { method: "PUT", body }) : api<Shift>("/hours/shifts", { method: "POST", body }),
    onSuccess: done,
  });
  const remove = useMutation({ mutationFn: () => api<void>(`/hours/shifts/${s0!.id}`, { method: "DELETE" }), onSuccess: done });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (siteId === null || minutes === null) return;
    save.mutate({ ...(form.userId ? { user_id: form.userId } : {}), site_id: siteId, business_date: form.day, start, end, note });
  };
  // a site of the shift that is no longer active stays choosable for it
  const options = [...sites.map((s) => ({ value: String(s.id), label: s.name }))];
  if (s0 && !sites.some((s) => s.id === s0.site_id)) options.push({ value: String(s0.site_id), label: name(s0.site_id) });
  const error = save.error ?? remove.error;
  return (
    <Modal title={`${s0 ? t("hours.editShift") : t("hours.addShift")} · ${short(form.day)}${form.who ? ` · ${form.who}` : ""}`} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        {options.length > 1 && (
          <div className="space-y-1.5">
            <span className="block text-sm font-medium text-zinc-700">{t("hours.site")}</span>
            <Segmented label={t("hours.site")} value={String(siteId ?? "")} options={options} onChange={(v) => setSiteId(Number(v))} />
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <label className="block space-y-1.5">
            <span className="text-sm font-medium text-zinc-700">{t("hours.start")}</span>
            <Input type="time" step={300} required value={start} onChange={(e) => setStart(e.target.value)} className="min-h-12 w-full text-lg tabular-nums" />
          </label>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium text-zinc-700">{t("hours.end")}</span>
            <Input type="time" step={300} required autoFocus={!!start} value={end} onChange={(e) => setEnd(e.target.value)} className="min-h-12 w-full text-lg tabular-nums" />
          </label>
        </div>
        <p className={cn("text-sm", start && end && minutes === null ? "text-red-600" : "text-zinc-600")}>
          {minutes !== null ? t("hours.length", { hours: hm(minutes) }) : start && end ? t("hours.tooLong") : t("hours.nightHint", { start: dayStart })}
        </p>
        <label className="block space-y-1.5">
          <span className="text-sm font-medium text-zinc-700">{t("hours.note")}</span>
          <Input maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        {error && <Alert>{errorMessage(error, t)}</Alert>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" className="min-w-28" disabled={save.isPending || siteId === null || minutes === null}>
            {t("common.save")}
          </Button>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          {s0 && (
            <Button variant={sure ? "danger" : "ghost"} className="ml-auto" disabled={remove.isPending} onClick={() => (sure ? remove.mutate() : setSure(true))}>
              {sure ? t("hours.deleteSure") : t("hours.delete")}
            </Button>
          )}
        </div>
      </form>
    </Modal>
  );
}

// ------------------------------------------------------------------ My hours
function MyHours({ week, onWeek }: { week: string | null; onWeek: (w: string | null) => void }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const short = useShortDay();
  const anyDay = can("hours_team"); // a manager enters their own past days too; staff only today (owner, 507)
  const [form, setForm] = useState<FormState | null>(null);
  const q = useQuery({ queryKey: ["hours", "me", week ?? "this"], queryFn: () => api<MyWeek>(`/hours/me${week ? `?week=${week}` : ""}`) });
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const w = q.data;
  const total = w.shifts.reduce((n, s) => n + s.minutes, 0);
  const latest = w.shifts[w.shifts.length - 1];
  const days = w.days.filter((d) => d <= w.today).reverse(); // today first
  const open = (day: string, shift?: Shift) => setForm({ day, shift, start: latest?.start ?? "", siteId: w.last_site_id });
  return (
    <>
      <WeekNav week={w.week} today={w.today} onWeek={onWeek} total={total} />
      {!anyDay && <p className="mb-3 text-xs text-zinc-500">{t("hours.onlyToday")}</p>}
      <Card className="divide-y divide-zinc-100 !p-0">
        {days.length === 0 && <p className="p-4 text-sm text-zinc-500">{t("hours.notYet")}</p>}
        {days.map((d) => {
          const shifts = w.shifts.filter((s) => s.business_date === d);
          const sum = shifts.reduce((n, s) => n + s.minutes, 0);
          const canAdd = anyDay || d === w.today;
          return (
            <div key={d} className={cn("px-4 py-2 text-sm", d === w.today && "bg-amber-50/40")}>
              <div className="flex min-h-10 items-center gap-3">
                <span className="font-medium">
                  {short(d)}
                  {d === w.today && <span className="ml-2 text-xs font-normal text-amber-700">{t("hours.today")}</span>}
                </span>
                {sum > 0 && <span className="text-zinc-600 tabular-nums">{hm(sum)}</span>}
                {canAdd && (
                  <Button variant={d === w.today && shifts.length === 0 ? "primary" : "secondary"} className="ml-auto min-w-10 !px-3" aria-label={t("hours.addShift")} onClick={() => open(d)}>
                    <Plus size={16} />
                    {d === w.today && shifts.length === 0 && t("hours.addShift")}
                  </Button>
                )}
              </div>
              {shifts.map((s) => (
                <ShiftLine key={s.id} shift={s} onEdit={s.can_edit ? () => open(d, s) : undefined} />
              ))}
            </div>
          );
        })}
      </Card>
      {form && <ShiftForm form={form} dayStart={w.day_starts_at} onClose={() => setForm(null)} />}
    </>
  );
}

// ------------------------------------------------------------------ Team
function TeamHours({ week, onWeek, site, onSite }: { week: string | null; onWeek: (w: string | null) => void; site: string | null; onSite: (s: string | null) => void }) {
  const { t } = useTranslation();
  const fmt = useDateTime();
  const { sites } = useSiteNames();
  const siteId = sites.find((s) => String(s.id) === site)?.id ?? null;
  const [cell, setCell] = useState<{ person: Person; day: string } | null>(null);
  const q = useQuery({
    queryKey: ["hours", "team", week ?? "this", siteId ?? "all"],
    queryFn: () => api<TeamWeek>(`/hours/team?${new URLSearchParams({ ...(week ? { week } : {}), ...(siteId ? { site_id: String(siteId) } : {}) })}`),
  });
  const filter = sites.length > 1 && (
    <div className="mb-3">
      <Segmented
        label={t("hours.site")}
        value={siteId === null ? "all" : String(siteId)}
        options={[{ value: "all", label: t("hours.allSites") }, ...sites.map((s) => ({ value: String(s.id), label: s.name }))]}
        onChange={(v) => onSite(v === "all" ? null : v)}
      />
    </div>
  );
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!q.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const w = q.data;
  const sum = teamTotals(w.shifts);
  const head = (iso: string) => fmt(`${iso}T12:00:00Z`, { weekday: "short", day: "numeric" });
  return (
    <>
      {filter}
      <WeekNav week={w.week} today={w.today} onWeek={onWeek} />
      <Card className="overflow-x-auto !p-0">
        <table className="w-full border-collapse text-sm tabular-nums">
          <thead>
            <tr className="border-b border-zinc-200 text-xs text-zinc-500">
              <th className="sticky left-0 z-10 bg-white px-3 py-2 text-left">{t("hours.employee")}</th>
              <th className="bg-zinc-50 px-2 py-2 text-right">{t("hours.week")}</th>
              {w.days.map((d) => (
                <th key={d} className={cn("px-2 py-2 text-center whitespace-nowrap", d === w.today && "bg-amber-50")}>
                  {head(d)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {w.people.map((p) => (
              <tr key={p.id} className="border-b border-zinc-100">
                <th className="sticky left-0 z-10 max-w-32 truncate bg-white px-3 py-1 text-left font-medium" title={p.name}>
                  {p.name}
                  {!p.is_active && <span className="ml-1 text-xs font-normal text-zinc-400">{t("hours.inactive")}</span>}
                </th>
                <td className="bg-zinc-50 px-2 py-1 text-right font-semibold">{sum.person(p.id) ? hm(sum.person(p.id)) : "—"}</td>
                {w.days.map((d) => {
                  const n = sum.cell(p.id, d);
                  const marked = w.shifts.some((s) => s.user_id === p.id && s.business_date === d && s.by_other);
                  return (
                    <td key={d} className={cn("p-0 text-center", d === w.today && "bg-amber-50/50")}>
                      <button
                        type="button"
                        disabled={d > w.today && n === 0}
                        onClick={() => setCell({ person: p, day: d })}
                        className={cn("min-h-10 w-full min-w-14 px-2 hover:bg-zinc-100 disabled:hover:bg-transparent", n ? "text-zinc-900" : "text-zinc-300")}
                        aria-label={`${p.name} ${d}`}
                      >
                        {n ? hm(n) : "—"}
                        {marked && <span className="ml-0.5 text-amber-600" title={t("hours.correctedHint")}>*</span>}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-zinc-200 font-semibold">
              <th className="sticky left-0 z-10 bg-white px-3 py-2 text-left">{t("hours.total")}</th>
              <td className="bg-zinc-50 px-2 py-2 text-right">{hm(sum.all)}</td>
              {w.days.map((d) => (
                <td key={d} className={cn("px-2 py-2 text-center", d === w.today && "bg-amber-50")}>
                  {sum.day(d) ? hm(sum.day(d)) : ""}
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
        {w.people.length === 0 && <p className="p-4 text-sm text-zinc-500">{t("hours.nobody")}</p>}
      </Card>
      <p className="mt-2 text-xs text-zinc-500">{t("hours.correctedHint")}</p>
      {cell && <DayOfPerson week={w} person={cell.person} day={cell.day} onClose={() => setCell(null)} />}
    </>
  );
}

function DayOfPerson({ week, person, day, onClose }: { week: TeamWeek; person: Person; day: string; onClose: () => void }) {
  const { t } = useTranslation();
  const short = useShortDay();
  const [form, setForm] = useState<FormState | null>(null);
  const shifts = week.shifts.filter((s) => s.user_id === person.id && s.business_date === day);
  const theirs = week.shifts.filter((s) => s.user_id === person.id);
  const base = { day, userId: person.id, who: person.name, start: theirs[theirs.length - 1]?.start ?? "", siteId: theirs[theirs.length - 1]?.site_id ?? null };
  if (form) return <ShiftForm form={form} dayStart={week.day_starts_at} onClose={onClose} />;
  return (
    <Modal title={`${person.name} · ${short(day)}`} onClose={onClose}>
      <div className="divide-y divide-zinc-100 text-sm">
        {shifts.length === 0 && <p className="py-2 text-zinc-500">{t("hours.noShifts")}</p>}
        {shifts.map((s) => (
          <ShiftLine key={s.id} shift={s} onEdit={() => setForm({ ...base, shift: s })} />
        ))}
      </div>
      {day <= week.today && (
        <Button className="mt-4" onClick={() => setForm(base)}>
          <Plus size={16} />
          {t("hours.addShift")}
        </Button>
      )}
    </Modal>
  );
}
