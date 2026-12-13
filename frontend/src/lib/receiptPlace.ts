import { stationByParts } from "./station";

/**
 * Where a delivered product goes inside the chosen site (owner, reply 225; reviewer, 226): the bar or the kitchen.
 *   1. it is in stock (above zero) in exactly one of the two places -> there;
 *   2. else by category: kitchen categories -> the kitchen, bar categories -> the bar;
 *   3. else the one place it has ever been kept in (a balance row, even zero);
 *   4. else unknown: the person picks.
 */
export type SitePlaces = { bar: number | null; kitchen: number | null };
export type Held = { location_id: number; qty_base: string };

export function receiptPlace(categoryCode: string | null | undefined, places: SitePlaces, held: Held[]): number | null {
  const ids = [places.bar, places.kitchen].filter((x): x is number => x !== null);
  if (ids.length === 1) return ids[0];
  const here = held.filter((h) => ids.includes(h.location_id));
  const stocked = here.filter((h) => Number(h.qty_base) > 0);
  if (stocked.length === 1) return stocked[0].location_id;
  const byCategory = stationByParts([{ categoryCode }]);
  if (byCategory) return places[byCategory];
  const known = Array.from(new Set(here.map((h) => h.location_id)));
  return known.length === 1 ? known[0] : null;
}
