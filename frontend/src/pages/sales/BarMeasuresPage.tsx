import { useMutation, useQueryClient } from "@tanstack/react-query";
import Big from "big.js";
import { Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { ProductPicker, useActiveProducts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Input, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import type { Measure, Premix } from "@/lib/types";
import type { BaseUnit } from "@/lib/units";
import { plain } from "@/lib/units";
import { uuidv4 } from "@/lib/uuid";
import { useMeasures, usePremixes } from "./NormDialog";

const isAmount = (s: string) => /^\d+(\.\d{1,3})?$/.test(s.trim()) && Number(s) > 0;

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["measures", "premixes", "pos-items", "sales-import"]) void qc.invalidateQueries({ queryKey: [key] });
  };
}

/** One glass or measure: its amount is typed by the owner; saving recalculates the norms that use it. */
function MeasureRow({ m, editable }: { m: Measure; editable: boolean }) {
  const { t } = useTranslation();
  const done = useInvalidate();
  const [amount, setAmount] = useState(m.amount ? plain(new Big(m.amount)) : "");
  const save = useMutation({
    mutationFn: () => api<Measure>(`/measures/${m.id}`, { method: "PATCH", body: { amount: amount.trim() ? amount.trim() : null } }),
    onSuccess: done,
  });
  const current = m.amount ? plain(new Big(m.amount)) : "";
  const changed = amount.trim() !== current;
  const bad = amount.trim() !== "" && !isAmount(amount);
  return (
    <tr className="border-t border-zinc-100 align-top">
      <td className="py-2 pr-2">{m.name}</td>
      <td className="py-2 pr-2">
        {editable ? (
          <form
            className="flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!bad) save.mutate();
            }}
          >
            <Input className={bad ? "w-24 border-red-500" : "w-24"} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value.replace(",", "."))} aria-label={m.name} />
            <span className="text-zinc-500">{m.base_unit}</span>
            {changed && (
              <Button type="submit" variant="secondary" disabled={save.isPending || bad}>
                {t("common.save")}
              </Button>
            )}
          </form>
        ) : current ? (
          `${current} ${m.base_unit}`
        ) : (
          <Badge tone="amber">{t("bar.noAmount")}</Badge>
        )}
        {save.error && <div className="mt-1 text-red-700">{errorMessage(save.error, t)}</div>}
      </td>
      <td className="py-2 text-zinc-500">{m.used_in ? t("bar.usedIn", { count: m.used_in }) : "—"}</td>
    </tr>
  );
}

function MeasureTable({ title, hint, rows, editable }: { title: string; hint: string; rows: Measure[]; editable: boolean }) {
  const { t } = useTranslation();
  return (
    <Card className="p-4">
      <h2 className="font-semibold">{title}</h2>
      <p className="mb-2 text-sm text-zinc-600">{hint}</p>
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-zinc-500">
          <tr>
            <th className="py-1">{t("bar.name")}</th>
            <th className="py-1">{t("bar.amount")}</th>
            <th className="py-1">{t("bar.used")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => (
            <MeasureRow key={`${m.id}:${m.updated_at}`} m={m} editable={editable} />
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function NewMeasure() {
  const { t } = useTranslation();
  const done = useInvalidate();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"glass" | "measure">("glass");
  const [base, setBase] = useState<BaseUnit>("ml");
  const [amount, setAmount] = useState("");
  const add = useMutation({
    mutationFn: () => api<Measure>("/measures", { method: "POST", body: { name, kind, base_unit: kind === "glass" ? "ml" : base, amount: amount.trim() || null } }),
    onSuccess: () => {
      setName("");
      setAmount("");
      done();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (amount.trim() && !isAmount(amount)) return;
    add.mutate();
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2 text-sm">
      <Input className="w-48" value={name} onChange={(e) => setName(e.target.value)} placeholder={t("bar.newName")} required maxLength={64} />
      <Select className="w-32" value={kind} onChange={(e) => setKind(e.target.value as "glass" | "measure")} aria-label={t("bar.kind")}>
        <option value="glass">{t("bar.glass")}</option>
        <option value="measure">{t("bar.measure")}</option>
      </Select>
      {kind === "measure" && (
        <Select className="w-20" value={base} onChange={(e) => setBase(e.target.value as BaseUnit)} aria-label={t("bar.unit")}>
          <option value="ml">ml</option>
          <option value="g">g</option>
          <option value="pcs">pcs</option>
        </Select>
      )}
      <Input className="w-24" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value.replace(",", "."))} placeholder={t("bar.amount")} />
      <Button type="submit" variant="secondary" disabled={add.isPending}>
        <Plus className="h-4 w-4" /> {t("bar.add")}
      </Button>
      {add.error && <span className="text-red-700">{errorMessage(add.error, t)}</span>}
    </form>
  );
}

/** A premix: its bottles and their proportion (1 : 1 : 1 by default). Saving recalculates the norms that use it. */
function PremixCard({ mix, editable }: { mix: Premix; editable: boolean }) {
  const { t } = useTranslation();
  const done = useInvalidate();
  const products = (useActiveProducts().data ?? []).filter((p) => p.base_unit === "ml");
  const [parts, setParts] = useState(() => mix.parts.map((p) => ({ key: uuidv4(), product_id: p.product_id as number | null, weight: plain(new Big(p.weight)) })));
  const save = useMutation({
    mutationFn: () =>
      api<Premix>(`/premixes/${mix.id}`, {
        method: "PUT",
        body: { parts: parts.filter((p) => p.product_id).map((p) => ({ product_id: p.product_id, weight: p.weight })) },
      }),
    onSuccess: done,
  });
  const total = parts.reduce((s, p) => (isAmount(p.weight) ? s.plus(p.weight) : s), new Big(0));
  const bad = parts.some((p) => !isAmount(p.weight));
  return (
    <Card className="p-4">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h3 className="font-semibold">{mix.name}</h3>
        <span className="text-sm text-zinc-500">{mix.used_in ? t("bar.usedIn", { count: mix.used_in }) : t("bar.unused")}</span>
      </div>
      {!parts.length && <p className="mb-2 text-sm text-amber-800">{t("bar.premixEmpty")}</p>}
      <div className="space-y-2">
        {parts.map((p, i) => (
          <div key={p.key} className="grid gap-2 sm:grid-cols-12 sm:items-center">
            <div className="sm:col-span-7">
              {editable ? (
                <ProductPicker products={products} value={p.product_id} onChange={(np) => setParts(parts.map((x, j) => (j === i ? { ...x, product_id: np.id } : x)))} />
              ) : (
                mix.parts.find((x) => x.product_id === p.product_id)?.product_name
              )}
            </div>
            <div className="flex items-center gap-2 sm:col-span-4">
              <Input
                className={isAmount(p.weight) ? "w-20" : "w-20 border-red-500"}
                inputMode="decimal"
                value={p.weight}
                disabled={!editable}
                onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, weight: e.target.value.replace(",", ".") } : x)))}
                aria-label={t("bar.part")}
              />
              <span className="text-sm text-zinc-500">{total.gt(0) && isAmount(p.weight) ? `${plain(new Big(p.weight).div(total).times(100), 0)}%` : ""}</span>
            </div>
            {editable && (
              <button type="button" aria-label={t("common.delete")} onClick={() => setParts(parts.filter((_, j) => j !== i))} className="justify-self-end rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 sm:col-span-1">
                <Trash2 className="h-4 w-4" />
              </button>
            )}
          </div>
        ))}
      </div>
      {editable && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button type="button" variant="secondary" onClick={() => setParts([...parts, { key: uuidv4(), product_id: null, weight: "1" }])}>
            <Plus className="h-4 w-4" /> {t("bar.addBottle")}
          </Button>
          <Button type="button" disabled={save.isPending || bad} onClick={() => save.mutate()}>
            {t("common.save")}
          </Button>
          {save.error && <span className="text-sm text-red-700">{errorMessage(save.error, t)}</span>}
        </div>
      )}
    </Card>
  );
}

function NewPremix() {
  const { t } = useTranslation();
  const done = useInvalidate();
  const [name, setName] = useState("");
  const add = useMutation({
    mutationFn: () => api<Premix>("/premixes", { method: "POST", body: { name } }),
    onSuccess: () => {
      setName("");
      done();
    },
  });
  return (
    <form
      className="flex flex-wrap items-center gap-2 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <Input className="w-48" value={name} onChange={(e) => setName(e.target.value)} placeholder={t("bar.newPremix")} required maxLength={64} />
      <Button type="submit" variant="secondary" disabled={add.isPending}>
        <Plus className="h-4 w-4" /> {t("bar.add")}
      </Button>
      {add.error && <span className="text-red-700">{errorMessage(add.error, t)}</span>}
    </form>
  );
}

/** Glasses (ml for FILL), small measures and premixes of the bar norms (replies 123-125). */
export function BarMeasuresPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const editable = can("manage_catalog");
  const measures = useMeasures();
  const premixes = usePremixes();
  const rows = measures.data ?? [];
  return (
    <div className="space-y-4">
      <PageHeader
        title={t("nav.barMeasures")}
        actions={
          <Link to="/pos-items" className="text-sm font-medium text-zinc-700 underline">
            {t("nav.posItems")}
          </Link>
        }
      />
      <p className="max-w-3xl text-sm text-zinc-600">{t("bar.explain")}</p>
      {(measures.error || premixes.error) && <Alert>{errorMessage(measures.error ?? premixes.error, t)}</Alert>}
      <div className="grid gap-4 lg:grid-cols-2">
        <MeasureTable title={t("bar.glasses")} hint={t("bar.glassesHint")} rows={rows.filter((m) => m.kind === "glass")} editable={editable} />
        <MeasureTable title={t("bar.measures")} hint={t("bar.measuresHint")} rows={rows.filter((m) => m.kind === "measure")} editable={editable} />
      </div>
      {editable && <NewMeasure />}
      <h2 className="pt-2 font-semibold">{t("bar.premixes")}</h2>
      <p className="max-w-3xl text-sm text-zinc-600">{t("bar.premixesHint")}</p>
      <div className="grid gap-4 lg:grid-cols-2">
        {(premixes.data ?? []).map((m) => (
          <PremixCard key={`${m.id}:${m.updated_at}`} mix={m} editable={editable} />
        ))}
      </div>
      {editable && <NewPremix />}
    </div>
  );
}
