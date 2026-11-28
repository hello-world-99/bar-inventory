import Big from "big.js";

export type Unit = "pcs" | "bottle" | "pack" | "l" | "ml" | "kg" | "g" | "wedge";
export type BaseUnit = "ml" | "g" | "pcs";

export interface UnitInfo {
  unit: Unit;
  base_unit: BaseUnit;
  unit_size: string; // decimal string, base units per `unit`
  /** g in one wedge (unit "wedge"): grams can be entered and are shown next to the wedges (reply 123) */
  piece_weight_g?: string | null;
}

export const UNITS: Unit[] = ["pcs", "bottle", "pack", "wedge", "l", "ml", "kg", "g"];

export const BASE_OF: Record<Unit, BaseUnit> = { pcs: "pcs", bottle: "ml", pack: "g", l: "ml", ml: "ml", kg: "g", g: "g", wedge: "pcs" };

/** Containers have a per-product size: a bottle of N ml, a pack of N g (mirrors backend CONTAINERS). */
export const CONTAINERS: Partial<Record<Unit, BaseUnit>> = { bottle: "ml", pack: "g" };
export const isContainer = (u: Unit) => u in CONTAINERS;

/** The same product measured in its base unit (g, ml, pcs): for small amounts such as norms per portion. */
export function baseUnitInfo(p: UnitInfo): UnitInfo {
  if (p.unit === "wedge") return p; // the base of a wedge product is wedges
  return { unit: p.base_unit, base_unit: p.base_unit, unit_size: "1" };
}

/** The unit meaning "base units" of this product when sending a quantity (wedges for a wedge product). */
export const baseQtyUnit = (p: UnitInfo): Unit => (p.unit === "wedge" ? "wedge" : p.base_unit);

const FIXED: Partial<Record<Unit, number>> = { pcs: 1, l: 1000, ml: 1, kg: 1000, g: 1, wedge: 1 };

/** Units in which a quantity of this product may be entered (mirrors backend app/core/units.py). */
export function inputUnits(p: UnitInfo): Unit[] {
  if (p.unit === "wedge") return p.piece_weight_g ? ["wedge", "g"] : ["wedge"]; // a wedge is not a piece
  const metric: Record<BaseUnit, Unit[]> = { ml: ["ml", "l"], g: ["g", "kg"], pcs: ["pcs"] };
  return Array.from(new Set<Unit>([p.unit, ...metric[p.base_unit]]));
}

/** Base units held by one `qtyUnit` of this product. */
export function factor(qtyUnit: Unit, p: UnitInfo): Big {
  if (qtyUnit === p.unit) return new Big(p.unit_size);
  if (p.unit === "wedge" && qtyUnit === "g" && p.piece_weight_g) return new Big(1).div(p.piece_weight_g);
  if (p.unit === "wedge" || qtyUnit === "wedge") throw new Error(`Unit ${qtyUnit} not compatible`);
  if (BASE_OF[qtyUnit] !== p.base_unit || isContainer(qtyUnit)) throw new Error(`Unit ${qtyUnit} not compatible`);
  return new Big(FIXED[qtyUnit]!);
}

export function toBase(qty: string, qtyUnit: Unit, p: UnitInfo): Big {
  return new Big(qty).times(factor(qtyUnit, p)).round(3, Big.roundHalfUp);
}

export function fromBase(qtyBase: string, qtyUnit: Unit, p: UnitInfo, dp = 3): Big {
  return new Big(qtyBase).div(factor(qtyUnit, p)).round(dp, Big.roundHalfUp);
}

/** Trim trailing zeros: "2.500" -> "2.5", "3.000" -> "3". */
export function plain(b: Big, dp = 3): string {
  const s = b.round(dp, Big.roundHalfUp).toFixed(dp);
  return s.includes(".") ? s.replace(/\.?0+$/, "") : s;
}

export interface QtyParts {
  /** e.g. "2 btl + 350 ml" for bottles, "1.25 l" otherwise */
  main: string;
  /** e.g. "2.5 btl" for partial bottles; undefined when it would repeat `main` */
  alt?: string;
}

/**
 * Human-readable quantity. Partially used bottles are shown as full bottles plus the open one in ml,
 * with the fractional bottle count as an alternative (requirements section 3).
 */
export function formatQty(qtyBase: string, p: UnitInfo, label: (u: Unit, n?: Big) => string): QtyParts {
  const q = new Big(qtyBase);
  const neg = q.lt(0);
  const abs = q.abs();
  const sign = neg ? "−" : "";
  const inner = CONTAINERS[p.unit];
  if (p.unit === "wedge") {
    // "12 wedges", with "≈ 96 g" when the weight of a wedge is known
    const main = `${sign}${plain(abs)} ${label("wedge", abs)}`;
    return p.piece_weight_g ? { main, alt: `≈ ${sign}${plain(abs.times(p.piece_weight_g), 0)} ${label("g")}` } : { main };
  }
  if (inner) {
    // bottles: "2 btl + 350 ml" (alt "2.5 btl"); packs: "2 pk + 50 g" (alt "450 g", reply 37)
    const size = new Big(p.unit_size);
    const full = abs.div(size).round(0, Big.roundDown);
    const rest = abs.minus(full.times(size));
    const frac = plain(abs.div(size), 2);
    const alt =
      p.unit === "bottle"
        ? frac === "0" // a few ml would round to "0 btl"; say "< 0.01 btl" instead of something that reads as empty
          ? `${sign}< 0.01 ${label("bottle")}`
          : `${sign}${frac} ${label("bottle")}`
        : `${sign}${plain(abs)} ${label(inner)}`;
    if (rest.eq(0)) return p.unit === "bottle" || abs.eq(0) ? { main: `${sign}${full.toFixed(0)} ${label(p.unit)}` } : { main: `${sign}${full.toFixed(0)} ${label(p.unit)}`, alt };
    if (full.eq(0)) return p.unit === "bottle" ? { main: `${sign}${plain(rest)} ${label(inner)}`, alt } : { main: `${sign}${plain(rest)} ${label(inner)}` };
    return { main: `${sign}${full.toFixed(0)} ${label(p.unit)} + ${plain(rest)} ${label(inner)}`, alt };
  }
  return { main: `${sign}${plain(fromBase(abs.toString(), p.unit, p))} ${label(p.unit)}` };
}
