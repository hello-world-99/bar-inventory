/**
 * Work hours (owner, agent-room replies 501, 507). The server decides; these helpers only show the length of a shift
 * before it is saved and add up the table, reading HH:MM exactly as the server does (app/services/hours.py, resolve).
 */
import { mondayOf, validDay } from "./shopping";

export interface Shift {
  id: number;
  user_id: number;
  site_id: number;
  business_date: string;
  start: string; // HH:MM
  end: string;
  started_at: string;
  ended_at: string;
  minutes: number;
  note: string;
  created_by: string;
  updated_by: string | null;
  updated_at: string | null;
  by_other: boolean; // added or last changed by someone else: shown (owner, 507)
  can_edit: boolean;
}

export interface MyWeek {
  week: string;
  day_starts_at: string;
  days: string[];
  today: string;
  last_site_id: number | null;
  shifts: Shift[];
}

export interface Person {
  id: number;
  name: string;
  role: "manager" | "staff";
  is_active: boolean;
}

export interface TeamWeek {
  week: string;
  day_starts_at: string;
  days: string[];
  today: string;
  people: Person[];
  shifts: Shift[];
}

export interface ShiftBody {
  user_id?: number;
  site_id: number;
  business_date: string;
  start: string;
  end: string;
  note: string;
}

const HHMM = /^([01]\d|2[0-3]):([0-5]\d)$/;

function toMin(hhmm: string): number | null {
  const m = HHMM.exec(hhmm);
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

/**
 * Minutes of a shift written as HH:MM in an hours day starting at `dayStart` (12:00, owner, reply 511; the server sends
 * it): a start before the day start is the
 * next calendar date, an end not after the start is the day after the start (reviewer, reply 505, correction 1).
 * null when a time is missing or the shift is longer than 16 hours.
 */
export function shiftMinutes(start: string, end: string, dayStart = "12:00"): number | null {
  const s0 = toMin(start);
  const e0 = toMin(end);
  const d = toMin(dayStart) ?? 720;
  if (s0 === null || e0 === null) return null;
  const s = s0 < d ? s0 + 1440 : s0;
  let e = (s0 < d ? 1440 : 0) + e0;
  if (e <= s) e += 1440;
  const n = e - s;
  return n > 16 * 60 ? null : n;
}

/** 510 -> "8:30"; hours with minutes, not decimals (plan 504). */
export function hm(minutes: number): string {
  const h = Math.floor(minutes / 60);
  return `${h}:${String(minutes % 60).padStart(2, "0")}`;
}

/** The Monday of ?week= when it is a real date, else null (this week): a spoiled link is not a crash (lesson of 485). */
export function weekParam(raw: string | null): string | null {
  const d = validDay(raw);
  return d ? mondayOf(d) : null;
}

/** Minutes by person and by day, and their totals, for the Team table. */
export function teamTotals(shifts: Shift[]) {
  const cell = new Map<string, number>();
  const person = new Map<number, number>();
  const day = new Map<string, number>();
  let all = 0;
  for (const s of shifts) {
    const k = `${s.user_id}|${s.business_date}`;
    cell.set(k, (cell.get(k) ?? 0) + s.minutes);
    person.set(s.user_id, (person.get(s.user_id) ?? 0) + s.minutes);
    day.set(s.business_date, (day.get(s.business_date) ?? 0) + s.minutes);
    all += s.minutes;
  }
  return { cell: (user: number, d: string) => cell.get(`${user}|${d}`) ?? 0, person: (u: number) => person.get(u) ?? 0, day: (d: string) => day.get(d) ?? 0, all };
}
