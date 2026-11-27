/**
 * Typed dates and times for our own English inputs (owner, reply 118). Native date inputs follow the browser's
 * language (Russian on the owner's PC), so the app parses text itself. Values keep the native contract:
 * date "YYYY-MM-DD", time "HH:mm", date-time "YYYY-MM-DDTHH:mm" (wall clock in the installation's time zone).
 * Fixed-width strings: comparing them as strings compares the moments.
 */

const pad = (n: number) => String(n).padStart(2, "0");

function validYmd(y: number, m: number, d: number): boolean {
  if (y < 1900 || y > 2999 || m < 1 || m > 12 || d < 1) return false;
  return d <= new Date(Date.UTC(y, m, 0)).getUTCDate();
}

function ymd(y: number, m: number, d: number): string | null {
  return validYmd(y, m, d) ? `${y}-${pad(m)}-${pad(d)}` : null;
}

/** "2026-11-27", "2026/11/27", "2026.11.27", "2026 11 27", "20261127" -> "2026-11-27"; anything else -> null. */
export function parseDate(text: string): string | null {
  const s = text.trim();
  let m = /^(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})\.?$/.exec(s);
  if (m) return ymd(+m[1], +m[2], +m[3]);
  m = /^(\d{4})(\d{2})(\d{2})$/.exec(s);
  return m ? ymd(+m[1], +m[2], +m[3]) : null;
}

/** "14:05", "9:05", "1405", "0905" -> "HH:mm" (24 h); anything else -> null. */
export function parseTime(text: string): string | null {
  const s = text.trim();
  const m = /^(\d{1,2})[:.](\d{2})$/.exec(s) ?? /^(\d{2})(\d{2})$/.exec(s);
  if (!m) return null;
  const h = +m[1];
  const mi = +m[2];
  return h <= 23 && mi <= 59 ? `${pad(h)}:${pad(mi)}` : null;
}

/** "2026-11-27 14:05", "2026-11-27T14:05", "202611271405" -> "2026-11-27T14:05"; a date alone is not enough. */
export function parseDateTime(text: string): string | null {
  const s = text.trim();
  const m = /^(\S+)(?:\s+|T)(\S+)$/.exec(s) ?? /^(\d{8})(\d{4})$/.exec(s);
  if (!m) return null;
  const d = parseDate(m[1]);
  const t = parseTime(m[2]);
  return d && t ? `${d}T${t}` : null;
}

export const isDate = (v: string) => parseDate(v) === v;
export const isTime = (v: string) => parseTime(v) === v;
export const isDateTime = (v: string) => parseDateTime(v.replace("T", " ")) === v;

/** How a value is shown in the text box: "2026-11-27T14:05" -> "2026-11-27 14:05". */
export const showDateTime = (v: string) => v.replace("T", " ");

/** Days of a month for a calendar, weeks starting on Monday; days of the neighbouring months fill the edges. */
export function monthGrid(year: number, month: number): { iso: string; day: number; inMonth: boolean }[][] {
  const first = new Date(Date.UTC(year, month - 1, 1));
  const lead = (first.getUTCDay() + 6) % 7; // Monday = 0
  const start = Date.UTC(year, month - 1, 1 - lead);
  const weeks: { iso: string; day: number; inMonth: boolean }[][] = [];
  for (let w = 0; w < 6; w++) {
    const week = [];
    for (let i = 0; i < 7; i++) {
      const d = new Date(start + (w * 7 + i) * 86_400_000);
      week.push({ iso: d.toISOString().slice(0, 10), day: d.getUTCDate(), inMonth: d.getUTCMonth() === month - 1 });
    }
    if (w > 3 && !week.some((x) => x.inMonth)) break;
    weeks.push(week);
  }
  return weeks;
}

/** "November 2026" in English whatever the browser's language. */
export function monthTitle(year: number, month: number): string {
  return new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(Date.UTC(year, month - 1, 1)));
}

export const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
