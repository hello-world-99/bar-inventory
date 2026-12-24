import { describe, expect, it } from "vitest";
import { hm, shiftMinutes, teamTotals, weekParam, type Shift } from "./hours";

describe("work hours", () => {
  // the same cases as the server's test (reviewer, reply 505, correction 1)
  it("reads HH:MM inside the business day, like the server", () => {
    expect(shiftMinutes("18:00", "02:30")).toBe(510);
    expect(shiftMinutes("02:00", "05:00")).toBe(180); // after midnight: still that business day
    expect(shiftMinutes("22:00", "06:30")).toBe(510); // ends in the morning (reply 511)
    expect(shiftMinutes("11:00", "13:00")).toBe(120); // across 12:00
    expect(shiftMinutes("05:00", "07:00", "06:00")).toBe(120); // with another day start
    expect(shiftMinutes("12:00", "17:00")).toBe(300);
    expect(shiftMinutes("10:00", "03:00")).toBeNull(); // 17 hours
    expect(shiftMinutes("18:00", "")).toBeNull();
    expect(shiftMinutes("18:00", "18:00")).toBeNull(); // the same time: a whole day, more than 16 hours
    expect(shiftMinutes("23:00", "01:00", "00:00")).toBe(120); // a day that starts at midnight
  });

  it("shows hours as h:mm", () => {
    expect(hm(510)).toBe("8:30");
    expect(hm(0)).toBe("0:00");
    expect(hm(605)).toBe("10:05");
  });

  it("takes ?week= only as a real date, as its Monday", () => {
    expect(weekParam("2026-12-24")).toBe("2026-12-21");
    expect(weekParam("2026-02-30")).toBeNull();
    expect(weekParam("abc")).toBeNull();
    expect(weekParam(null)).toBeNull();
  });

  it("adds up by person, by day and in all", () => {
    const s = (user_id: number, business_date: string, minutes: number) => ({ user_id, business_date, minutes }) as Shift;
    const t = teamTotals([s(1, "2026-12-21", 480), s(1, "2026-12-21", 120), s(2, "2026-12-22", 300)]);
    expect(t.cell(1, "2026-12-21")).toBe(600);
    expect(t.cell(2, "2026-12-21")).toBe(0);
    expect(t.person(1)).toBe(600);
    expect(t.day("2026-12-22")).toBe(300);
    expect(t.all).toBe(900);
  });
});
