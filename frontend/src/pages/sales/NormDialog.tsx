import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Big from "big.js";
import { GlassWater, Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Modal } from "@/components/Modal";
import { ProductPicker, useActiveProducts } from "@/components/pickers";
import { Alert, Badge, Button, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useQty } from "@/lib/format";
import type { Measure, NormLine, PosItem, PosStation, Premix, Product, RecipeOffer } from "@/lib/types";
import { baseQtyUnit, baseUnitInfo, inputUnits, plain, type Unit, type UnitInfo } from "@/lib/units";
import { stationByParts } from "@/lib/station";
import { uuidv4 } from "@/lib/uuid";

/**
 * A norm is edited as lines (replies 123-125): an ingredient (product or premix), a quantity and its unit, glass or
 * measure. The server recalculates the components (what is written off per sold unit) from them, also later when a
 * glass, a measure or a premix changes; the components are shown only as the result.
 */
interface Row {
  key: string;
  kind: "product" | "premix";
  product_id: number | null;
  premix_id: number | null;
  qty: string;
  /** a unit ("ml", "wedge", "bottle", ...) or "m:<measure id>" */
  unit: string;
}

/** Norms confirmed by the owner for dishes not yet seen in the POS (reply 32): offered as one-click presets. */
const PRESETS: { key: string; parts: { sku: string; qty: string; unit: Unit }[] }[] = [
  { key: "burger", parts: [{ sku: "KIT-FRIES", qty: "175", unit: "g" }, { sku: "KIT-BURGER-MEAT", qty: "200", unit: "g" }, { sku: "KIT-BURGER-BUN", qty: "1", unit: "pcs" }] },
];

export function useMeasures() {
  return useQuery({ queryKey: ["measures"], queryFn: () => api<Measure[]>("/measures") });
}

export function usePremixes() {
  return useQuery({ queryKey: ["premixes"], queryFn: () => api<Premix[]>("/premixes") });
}

/** Recipes from the owner's file offered as norms, by POS item id (reply 122). Never applied without a click. */
export function useRecipeOffers() {
  const q = useQuery({ queryKey: ["pos-items", "recipes"], queryFn: () => api<RecipeOffer[]>("/pos-items/recipes"), staleTime: 60_000 });
  return new Map((q.data ?? []).map((o) => [o.pos_item_id, o]));
}

/** "Recipe: Moscow Mule" next to an item that has no norm yet but a matching recipe. */
export function RecipeHint({ offer }: { offer?: RecipeOffer }) {
  const { t } = useTranslation();
  return offer ? <Badge tone="green">{t("sales.recipeAvailable", { name: offer.recipe })}</Badge> : null;
}

function rowFromLine(x: NormLine): Row {
  const unit = x.measure_id ? `m:${x.measure_id}` : x.premix_id ? "ml" : baseQtyUnit(x as UnitInfo);
  return { key: uuidv4(), kind: x.premix_id ? "premix" : "product", product_id: x.product_id, premix_id: x.premix_id, qty: plain(new Big(x.amount)), unit };
}

/** "2 oz", "1 Cinder glass", "1 wedge", "60 ml": a line as read in the owner's recipes. */
export function LineText({ x }: { x: NormLine }) {
  const qty = useQty();
  if (x.measure_id) return <span>{x.name} {plain(new Big(x.amount))} × {x.measure_name}</span>;
  const info: UnitInfo = x.unit ? (x as UnitInfo) : { unit: "ml", base_unit: "ml", unit_size: "1" };
  return (
    <span>
      {x.name} {qty(x.amount, baseUnitInfo(info)).main}
    </span>
  );
}

/** What one sold unit of a POS item consumes. `item` may come from a report (only id/code/name known). */
export function NormDialog({ item, onClose }: { item: Pick<PosItem, "id" | "code" | "name"> & Partial<PosItem>; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const qty = useQty();
  const products = useActiveProducts().data ?? [];
  const measures = useMeasures().data ?? [];
  const premixes = usePremixes().data ?? [];
  // a report knows only id/code/name: the station comes from the POS items list then
  const known = useQuery({ queryKey: ["pos-items"], queryFn: () => api<PosItem[]>("/pos-items"), enabled: item.station === undefined });
  const [picked, setStation] = useState<PosStation | null>(null); // chosen in this dialog
  const [rows, setRows] = useState<Row[]>(() =>
    item.lines?.length
      ? item.lines.map(rowFromLine)
      : (item.components ?? []).map((c) => ({ key: uuidv4(), kind: "product", product_id: c.product_id, premix_id: null, qty: plain(new Big(c.qty_base)), unit: baseQtyUnit(c) })),
  );
  const current = known.data?.find((x) => x.id === item.id);
  const hadNorm = !!(item.components?.length || current?.components.length);
  // an item getting its first norm: the station follows what it is made of until one is picked (replies 216-218)
  const suggested = stationByParts(
    rows
      .filter((r) => r.product_id || r.premix_id)
      .map((r) => ({
        categoryCode: products.find((p) => p.id === r.product_id)?.category_code,
        premix: r.kind === "premix",
        measure: r.unit.startsWith("m:"),
      })),
  );
  const station: PosStation = picked ?? (!hadNorm && suggested ? suggested : (item.station ?? current?.station ?? "bar"));
  const skip = station === "skip";
  const save = useMutation({
    mutationFn: () =>
      api<PosItem>(`/pos-items/${item.id}`, {
        method: "PUT",
        body: {
          station,
          lines: skip
            ? []
            : rows
                .filter((r) => (r.product_id || r.premix_id) && r.qty)
                .map((r) => ({
                  product_id: r.kind === "product" ? r.product_id : null,
                  premix_id: r.kind === "premix" ? r.premix_id : null,
                  qty: r.qty,
                  measure_id: r.unit.startsWith("m:") ? Number(r.unit.slice(2)) : null,
                  qty_unit: r.unit.startsWith("m:") ? null : r.unit,
                })),
        },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["pos-items"] });
      void qc.invalidateQueries({ queryKey: ["sales-import"] });
      void qc.invalidateQueries({ queryKey: ["measures"] });
      void qc.invalidateQueries({ queryKey: ["premixes"] });
      onClose();
    },
  });
  const offer = useRecipeOffers().get(item.id);
  const applyOffer = (o: RecipeOffer) => {
    setRows(o.lines.map(rowFromLine));
    if (skip) setStation("bar"); // recipes are drinks
  };
  const presets = PRESETS.filter((p) => p.parts.every((x) => products.some((pr) => pr.sku === x.sku)));
  const applyPreset = (key: string) => {
    const preset = PRESETS.find((p) => p.key === key)!;
    setRows(preset.parts.map((x) => ({ key: uuidv4(), kind: "product", product_id: products.find((p) => p.sku === x.sku)!.id, premix_id: null, qty: x.qty, unit: x.unit })));
    if (skip) setStation("kitchen"); // the presets are kitchen dishes
  };
  const patch = (i: number, p: Partial<Row>) => setRows(rows.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };

  /** units and the measures of the same base unit (a glass is ml) */
  const unitOptions = (r: Row, p: Product | null): { value: string; label: string }[] => {
    const base = r.kind === "premix" ? "ml" : p?.base_unit;
    const units: Unit[] = r.kind === "premix" ? ["ml", "l"] : p ? inputUnits(p) : [];
    return [
      ...units.map((u) => ({ value: u, label: t(`units.short.${u}`) })),
      ...measures
        .filter((m) => m.base_unit === base)
        .map((m) => ({ value: `m:${m.id}`, label: `${m.name} (${m.amount ? `${plain(new Big(m.amount))} ${m.base_unit}` : t("bar.noAmount")})` })),
    ];
  };

  return (
    <Modal title={t("sales.normTitle", { name: item.name, code: item.code })} onClose={onClose} wide>
      <form onSubmit={submit} className="space-y-4 text-sm">
        <p className="text-zinc-600">{t("sales.normExplain")}</p>
        {offer && (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-2">
            <span className="text-emerald-900">{t("sales.recipeFound", { name: offer.recipe })}</span>
            <Button type="button" variant="secondary" onClick={() => applyOffer(offer)}>
              <GlassWater className="h-4 w-4" /> {t("sales.useRecipe")}
            </Button>
          </div>
        )}
        <Field label={t("sales.station")} hint={t("sales.stationHint")}>
          <Select value={station} onChange={(e) => setStation(e.target.value as PosStation)}>
            {(["bar", "kitchen", "skip"] as PosStation[]).map((s) => (
              <option key={s} value={s}>
                {t(`sales.stations.${s}`)}
              </option>
            ))}
          </Select>
        </Field>
        {!skip && (
          <div className="space-y-2">
            {rows.map((r, i) => {
              const p = r.kind === "product" ? (products.find((x) => x.id === r.product_id) ?? null) : null;
              const opts = unitOptions(r, p);
              return (
                <div key={r.key} className="grid gap-2 rounded-lg border border-zinc-200 p-2 sm:grid-cols-12 sm:items-center">
                  <Select
                    className="sm:col-span-2"
                    value={r.kind}
                    aria-label={t("sales.ingredientKind")}
                    onChange={(e) => patch(i, { kind: e.target.value as Row["kind"], product_id: null, premix_id: null, unit: e.target.value === "premix" ? "ml" : "" })}
                  >
                    <option value="product">{t("sales.kindProduct")}</option>
                    <option value="premix">{t("sales.kindPremix")}</option>
                  </Select>
                  <div className="sm:col-span-4">
                    {r.kind === "product" ? (
                      <ProductPicker products={products} value={r.product_id} onChange={(np) => patch(i, { product_id: np.id, unit: baseQtyUnit(np) })} />
                    ) : (
                      <Select value={r.premix_id ?? ""} onChange={(e) => patch(i, { premix_id: Number(e.target.value) })} required aria-label={t("sales.kindPremix")}>
                        <option value="" disabled>
                          {t("common.select")}
                        </option>
                        {premixes.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.name}
                          </option>
                        ))}
                      </Select>
                    )}
                  </div>
                  <Input
                    className="sm:col-span-2"
                    inputMode="decimal"
                    value={r.qty}
                    placeholder="0"
                    onChange={(e) => patch(i, { qty: e.target.value.replace(",", ".") })}
                    required
                    aria-label={t("sales.qty")}
                  />
                  <Select className="sm:col-span-3" value={r.unit} disabled={!opts.length} onChange={(e) => patch(i, { unit: e.target.value })} aria-label={t("sales.unitOrMeasure")}>
                    {!opts.some((o) => o.value === r.unit) && <option value={r.unit}>{r.unit || "—"}</option>}
                    {opts.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </Select>
                  <button type="button" aria-label={t("common.delete")} onClick={() => setRows(rows.filter((_, j) => j !== i))} className="justify-self-end rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 sm:col-span-1">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              );
            })}
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="secondary" onClick={() => setRows([...rows, { key: uuidv4(), kind: "product", product_id: null, premix_id: null, qty: "", unit: "" }])}>
                <Plus className="h-4 w-4" /> {t("sales.addComponent")}
              </Button>
              {presets.map((p) => (
                <Button key={p.key} type="button" variant="secondary" onClick={() => applyPreset(p.key)}>
                  {t(`sales.preset.${p.key}`)}
                </Button>
              ))}
            </div>
            {!!item.components?.length && (
              <div className="rounded-lg bg-zinc-50 p-2 text-zinc-600">
                <div className="mb-1 font-medium text-zinc-800">{t("sales.normResult")}</div>
                <ul className="space-y-0.5">
                  {item.components.map((c) => (
                    <li key={c.product_id}>
                      = {qty(c.qty_base, baseUnitInfo(c)).main} {c.product_name}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
        {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
        <div className="flex gap-2">
          <Button type="submit" disabled={save.isPending}>
            {t("common.save")}
          </Button>
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
