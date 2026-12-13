/** Bar or kitchen by what a norm is made of (replies 216-218): bar categories, premixes and glass measures are the
 * bar, kitchen categories the kitchen; the majority wins, a tie or nothing known gives null. Categories are only a hint:
 * a product of any category may live in either place (0013). */
const BAR = new Set(["alcohol", "soft_drinks"]);
const KITCHEN = new Set(["kitchen", "food_ingredients"]);

export type Part = { categoryCode?: string | null; premix?: boolean; measure?: boolean };

export function stationByParts(parts: Part[]): "bar" | "kitchen" | null {
  let bar = 0;
  let kitchen = 0;
  for (const p of parts) {
    if (p.premix || p.measure || (p.categoryCode && BAR.has(p.categoryCode))) bar++;
    else if (p.categoryCode && KITCHEN.has(p.categoryCode)) kitchen++;
  }
  return bar > kitchen ? "bar" : kitchen > bar ? "kitchen" : null;
}
