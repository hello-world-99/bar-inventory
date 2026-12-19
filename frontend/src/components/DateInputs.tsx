import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn, Input } from "@/components/ui";
import { openDialog } from "@/lib/dialogs";
import { monthGrid, monthTitle, parseDate, parseDateTime, parseTime, showDateTime, WEEKDAYS } from "@/lib/dateInput";
import { useAppSettings } from "@/lib/format";
import { nowLocalIn } from "@/lib/tz";

/**
 * English date and time inputs (owner, reply 118): native inputs draw their format and calendar in the browser's
 * language. Typed text is parsed on every keystroke; onChange gets the normalized value ("YYYY-MM-DD",
 * "HH:mm", "YYYY-MM-DDTHH:mm"), "" when cleared, or the raw text while it is not a valid value, so a caller
 * that checks isDate/isTime/isDateTime never sends it. An invalid or too late value is outlined in red.
 */
type Props = {
  value: string;
  onChange: (v: string) => void;
  /** latest allowed value, in the same format (string comparison) */
  max?: string;
  className?: string;
  required?: boolean;
  "aria-label"?: string;
};

function useTypedValue(value: string, onChange: (v: string) => void, parse: (s: string) => string | null, show: (v: string) => string) {
  const [text, setText] = useState(() => show(value));
  const emitted = useRef(value);
  useEffect(() => {
    // a new value from outside (reset, default, calendar): show it; our own emissions are already on screen
    if (value !== emitted.current) {
      emitted.current = value;
      setText(show(value));
    }
  }, [value, show]);
  const type = (s: string) => {
    setText(s);
    const v = s.trim() === "" ? "" : (parse(s) ?? s);
    emitted.current = v;
    onChange(v);
  };
  const tidy = () => {
    const v = parse(text);
    if (v) setText(show(v)); // "2026/11/27" -> "2026-11-27"
  };
  return { text, type, tidy, parsed: text.trim() === "" ? "" : parse(text) };
}

const same = (v: string) => v;

export function TimeInput({ value, onChange, className, required, ...rest }: Props) {
  const { text, type, tidy, parsed } = useTypedValue(value, onChange, parseTime, same);
  const bad = parsed === null;
  return (
    <Input
      className={cn(bad && "border-red-500 focus:border-red-600 focus:ring-red-600", className)}
      value={text}
      onChange={(e) => type(e.target.value)}
      onBlur={tidy}
      placeholder="HH:mm"
      inputMode="numeric"
      autoComplete="off"
      maxLength={5}
      required={required}
      aria-invalid={bad || undefined}
      title="24-hour time, HH:mm"
      aria-label={rest["aria-label"]}
    />
  );
}

export function DateInput(props: Props) {
  return <Typed {...props} withTime={false} />;
}

export function DateTimeInput(props: Props) {
  return <Typed {...props} withTime />;
}

function Typed({ value, onChange, max, className, required, withTime, ...rest }: Props & { withTime: boolean }) {
  const parse = withTime ? parseDateTime : parseDate;
  const show = withTime ? showDateTime : same;
  const { text, type, tidy, parsed } = useTypedValue(value, onChange, parse, show);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const bad = parsed === null || (!!parsed && !!max && parsed > max);
  // "today" and the default time on the installation's clock, not the device's (tablets often run in UTC)
  const tz = useAppSettings().data?.timezone ?? "UTC";

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", away);
    // Escape through the dialog stack: it closes the calendar only, not the form the field is in (task 401)
    const closeDialog = openDialog(() => () => setOpen(false), { lockScroll: false });
    return () => {
      document.removeEventListener("mousedown", away);
      closeDialog();
    };
  }, [open]);

  const pick = (day: string) => {
    // keep the typed time; otherwise the current time, never later than max
    let time = parsed && withTime ? parsed.slice(11) : "";
    if (withTime && !time) time = max && max.slice(0, 10) === day ? max.slice(11) : max && max.slice(0, 10) < day ? "00:00" : nowLocalIn(tz).slice(11);
    const v = withTime ? `${day}T${time}` : day;
    onChange(v);
    setOpen(false);
  };

  return (
    <div ref={box} className={cn("relative", className)}>
      <Input
        className={cn("pr-10", bad && "border-red-500 focus:border-red-600 focus:ring-red-600")}
        value={text}
        onChange={(e) => type(e.target.value)}
        onBlur={tidy}
        placeholder={withTime ? "YYYY-MM-DD HH:mm" : "YYYY-MM-DD"}
        autoComplete="off"
        maxLength={withTime ? 17 : 10}
        required={required}
        aria-invalid={bad || undefined}
        title={withTime ? "YYYY-MM-DD HH:mm (24-hour)" : "YYYY-MM-DD"}
        aria-label={rest["aria-label"]}
      />
      <button
        type="button"
        className="absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-lg text-zinc-500 hover:text-zinc-900"
        onClick={() => setOpen((o) => !o)}
        aria-label="Open calendar"
        aria-expanded={open}
      >
        <CalendarDays className="h-4 w-4" />
      </button>
      {open && (
        <Calendar
          selected={parsed ? parsed.slice(0, 10) : ""}
          maxDay={max ? max.slice(0, 10) : undefined}
          today={nowLocalIn(tz).slice(0, 10)}
          onPick={pick}
        />
      )}
    </div>
  );
}

function Calendar({ selected, maxDay, today, onPick }: { selected: string; maxDay?: string; today: string; onPick: (day: string) => void }) {
  const start = selected || today;
  const [ym, setYm] = useState({ y: +start.slice(0, 4), m: +start.slice(5, 7) });
  const shift = (n: number) => setYm(({ y, m }) => ({ y: m + n > 12 ? y + 1 : m + n < 1 ? y - 1 : y, m: ((m + n + 11) % 12) + 1 }));
  return (
    <div className="absolute left-0 top-full z-30 mt-1 w-72 rounded-xl border border-zinc-200 bg-white p-3 shadow-lg" role="dialog" aria-label="Calendar">
      <div className="mb-2 flex items-center justify-between">
        <button type="button" className="rounded-lg p-1.5 hover:bg-zinc-100" onClick={() => shift(-1)} aria-label="Previous month">
          <ChevronLeft className="h-4 w-4" />
        </button>
        <span className="text-sm font-medium">{monthTitle(ym.y, ym.m)}</span>
        <button type="button" className="rounded-lg p-1.5 hover:bg-zinc-100" onClick={() => shift(1)} aria-label="Next month">
          <ChevronRight className="h-4 w-4" />
        </button>
      </div>
      <div className="grid grid-cols-7 text-center text-xs text-zinc-500">
        {WEEKDAYS.map((d) => (
          <div key={d} className="py-1">
            {d}
          </div>
        ))}
      </div>
      <div className="grid grid-cols-7 gap-0.5 text-center text-sm">
        {monthGrid(ym.y, ym.m)
          .flat()
          .map((d) => {
            const late = !!maxDay && d.iso > maxDay;
            return (
              <button
                key={d.iso}
                type="button"
                disabled={late}
                onClick={() => onPick(d.iso)}
                className={cn(
                  "h-8 rounded-lg",
                  !d.inMonth && "text-zinc-400",
                  d.iso === today && "font-semibold underline",
                  d.iso === selected ? "bg-zinc-900 text-white" : "hover:bg-zinc-100",
                  late && "cursor-not-allowed text-zinc-300 hover:bg-transparent",
                )}
              >
                {d.day}
              </button>
            );
          })}
      </div>
      <div className="mt-2 flex justify-end">
        <button type="button" className="rounded-lg px-2 py-1 text-sm font-medium hover:bg-zinc-100" onClick={() => onPick(today)}>
          Today
        </button>
      </div>
    </div>
  );
}
