import { describe, expect, it } from "vitest";
import { isDate, isDateTime, isTime, monthGrid, monthTitle, parseDate, parseDateTime, parseTime, showDateTime } from "./dateInput";

describe("parseDate", () => {
  it("accepts ISO and common separators, returns the API value", () => {
    for (const s of ["2026-11-27", "2026/11/27", "2026.11.27", "2026.11.27.", "2026 11 27", "20261127", " 2026-11-27 ", "2026-1-5"]) {
      expect(parseDate(s), s).toBe(s.includes("1-5") ? "2026-01-05" : "2026-11-27");
    }
  });
  it("refuses garbage and impossible days", () => {
    for (const s of ["", "27.11.2026", "11/27/2026", "2026-13-01", "2026-02-29", "2026-11-31", "abc", "2026-11", "202611270"]) {
      expect(parseDate(s), s).toBeNull();
    }
    expect(parseDate("2028-02-29")).toBe("2028-02-29"); // leap year
  });
});

describe("parseTime", () => {
  it("24-hour HH:mm", () => {
    expect(parseTime("14:05")).toBe("14:05");
    expect(parseTime("9:05")).toBe("09:05");
    expect(parseTime("1405")).toBe("14:05");
    expect(parseTime("06.00")).toBe("06:00");
    for (const s of ["24:00", "12:60", "2 pm", "", "1:5", "12345"]) expect(parseTime(s), s).toBeNull();
  });
});

describe("parseDateTime", () => {
  it("date and time in one box -> YYYY-MM-DDTHH:mm", () => {
    expect(parseDateTime("2026-11-27 14:05")).toBe("2026-11-27T14:05");
    expect(parseDateTime("2026-11-27T14:05")).toBe("2026-11-27T14:05");
    expect(parseDateTime("2026/11/27  9:30")).toBe("2026-11-27T09:30");
    expect(parseDateTime("202611271405")).toBe("2026-11-27T14:05");
  });
  it("refuses a date alone, garbage and impossible parts", () => {
    for (const s of ["2026-11-27", "garbage", "2026-11-27 25:00", "2026-02-30 10:00", "27.11.2026, 14:05"]) {
      expect(parseDateTime(s), s).toBeNull();
    }
  });
  it("values compare as strings, which is how max is checked", () => {
    const max = "2026-11-27T14:05";
    expect(parseDateTime("2026-11-27 14:06")! > max).toBe(true);
    expect(parseDateTime("2026-11-27 14:05")! > max).toBe(false);
    expect(parseDateTime("2026-11-26 23:59")! > max).toBe(false);
  });
  it("shows the value with a space", () => {
    expect(showDateTime("2026-11-27T14:05")).toBe("2026-11-27 14:05");
  });
});

describe("validators", () => {
  it("accept only normalized values", () => {
    expect(isDate("2026-11-27")).toBe(true);
    expect(isDate("2026/11/27")).toBe(false);
    expect(isTime("06:00")).toBe(true);
    expect(isTime("6:00")).toBe(false);
    expect(isDateTime("2026-11-27T14:05")).toBe(true);
    expect(isDateTime("2026-11-27 14:05")).toBe(false);
    expect(isDateTime("junk")).toBe(false);
  });
});

describe("calendar", () => {
  it("weeks start on Monday", () => {
    const g = monthGrid(2026, 11); // 1 Nov 2026 is a Sunday
    expect(g[0][0].iso).toBe("2026-10-26");
    expect(g[0][6]).toEqual({ iso: "2026-11-01", day: 1, inMonth: true });
    expect(g.flat().filter((d) => d.inMonth)).toHaveLength(30);
    expect(g.every((w) => w.length === 7)).toBe(true);
  });
  it("English month names", () => {
    expect(monthTitle(2026, 11)).toBe("November 2026");
  });
});
