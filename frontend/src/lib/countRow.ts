import type { Unit } from "./units";

export type Parts = { qty: string; qty_unit: Unit }[];

const isNum = (s: string) => /^\d+(\.\d+)?$/.test(s.trim());

/**
 * What a row of the count list sends (owner, reply 194; reviewer, reply 195): nothing while its fields are empty, so
 * passing through the rows with Tab sends nothing and erasing a field never clears or zeroes a count; "0" is typed.
 * Bottles and packs: full containers + the open one (either may be left empty when the other is filled).
 */
export function rowParts(unit: Unit, inner: Unit | undefined, input: { full: string; open: string; value: string; unit: Unit }): Parts | null {
  if (inner) {
    const f = input.full.trim();
    const o = input.open.trim();
    if (f === "" && o === "") return null;
    if ((f !== "" && !isNum(f)) || (o !== "" && !isNum(o))) return null;
    return [{ qty: f || "0", qty_unit: unit }, { qty: o || "0", qty_unit: inner }];
  }
  const v = input.value.trim();
  if (v === "" || !isNum(v)) return null;
  return [{ qty: v, qty_unit: input.unit }];
}
