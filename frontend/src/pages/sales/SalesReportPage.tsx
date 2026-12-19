import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Big from "big.js";
import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Modal } from "@/components/Modal";
import { Alert, Badge, Button, Card, cn, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useCurrency, useDateTime, useQty, type Currency } from "@/lib/format";
import type { LocationKind, PosLine, SalesImport, SalesImportStatus, SalesWarning, UsageItem } from "@/lib/types";
import { baseUnitInfo, plain, type Unit } from "@/lib/units";
import { uuidv4 } from "@/lib/uuid";
import { DocumentView } from "../documents/DocumentView";
import { NormDialog, RecipeHint, useRecipeOffers } from "./NormDialog";

export function StatusBadge({ status }: { status: SalesImportStatus }) {
  const { t } = useTranslation();
  const tone = status === "posted" ? "green" : status === "covered" || status === "ignored" ? "amber" : status === "voided" ? "red" : "neutral";
  return <Badge tone={tone}>{t(`sales.statuses.${status}`)}</Badge>;
}

function Warning({ w }: { w: SalesWarning }) {
  const { t } = useTranslation();
  return <li>{t(`sales.warnings.${w.code}`, { ...w, defaultValue: w.code })}</li>;
}

/** A corrected quantity: the place is needed when a product is used at both the bar and the kitchen. */
interface CorrectedLine {
  product_id: number;
  location_id: number | null;
  qty_base: string;
}

const itemKey = (i: UsageItem) => `${i.product_id}-${i.location_id ?? "none"}`;

/** A product's usage as typed in the draft report: quantity in the base unit, price per product unit (display currency). */
interface UsageEdit {
  qty: string;
  price: string;
}

const isDec = (v: string) => /^\d+(\.\d+)?$/.test(v.trim());

/** Effective quantity (base units) and amount (display currency) of a row, recalculated as the user types. */
function rowValues(item: UsageItem, e: UsageEdit | undefined, cur: Currency) {
  const qtyBase = e && isDec(e.qty) ? new Big(e.qty) : new Big(item.written_off_base ?? item.qty_base);
  const price = e && isDec(e.price) ? new Big(e.price) : cur.toDisplay(new Big(item.unit_cost_base).times(item.unit_size).toString());
  const amount = qtyBase.div(item.unit_size).times(price);
  const valid = !e || (isDec(e.qty) && isDec(e.price));
  return { qtyBase, price, amount, valid };
}

function UsageRow({ item, draft, editable, edit, onEdit, willIgnore, onSetStock }: {
  item: UsageItem; draft: boolean; editable: boolean; edit: UsageEdit | undefined; onEdit: (e: UsageEdit) => void;
  /** draft: its place is ticked "ignore" */
  willIgnore: boolean;
  /** draft, may post: set the stock of this product at its place (reply 289) */
  onSetStock?: () => void;
}) {
  const { t } = useTranslation();
  const qty = useQty();
  const cur = useCurrency();
  const dt = useDateTime();
  const covered = item.covered_inventory_id !== null;
  const ignored = item.ignored || willIgnore; // its place is left out (reply 288): nothing comes off its stock
  // a counted product of a written-off report can be corrected too (reply 48): the count stays true
  const fixable = !ignored && (!covered || (!draft && editable));
  const v = rowValues(item, edit, cur);
  const after = item.balance_base !== null ? new Big(item.balance_base).minus(v.qtyBase) : null;
  // running out = the product's total over all places after the write-off vs its minimum (reply 75); a negative place too
  const totalAfter = item.total_base != null ? new Big(item.total_base).minus(v.qtyBase) : after;
  const low = after !== null && !covered && !ignored && (after.lt(0) || (totalAfter !== null && new Big(item.min_stock_base).gt(0) && totalAfter.lte(item.min_stock_base)));
  const perUnit = (base: string) => qty(base, baseUnitInfo(item)).main;
  const current = edit ?? { qty: plain(new Big(item.qty_base)), price: plain(v.price, cur.decimals) };
  return (
    <tr className={cn("border-t border-zinc-100 align-top", low && "bg-red-50", ignored && "text-zinc-500")}>
      <td className="py-2 pr-3">
        <div className="font-medium">
          {item.product_name} {!item.is_active && <Badge tone="red">{t("common.inactive")}</Badge>}
        </div>
        <div className="text-xs text-zinc-500">{item.location_name ?? t("sales.noPlace", { kind: t(`sites.kinds.${item.location_kind ?? "bar"}`) })}</div>
        {covered && (
          <div className="mt-1">
            <Badge tone="amber">
              {t(draft ? "sales.willBeSkipped" : item.written_off_base && new Big(item.written_off_base).gt(0) ? "sales.countedAfterWrittenOff" : "sales.countedBy", {
                id: String(item.covered_inventory_id),
                at: item.covered_at ? dt(item.covered_at) : "",
              })}
            </Badge>
          </div>
        )}
        {ignored && (
          <div className="mt-1">
            <Badge>{t(item.ignored ? "sales.ignoredRow" : "sales.willBeIgnored", { kind: t(`sites.kinds.${item.location_kind ?? "bar"}`) })}</Badge>
          </div>
        )}
        {covered && !draft && editable && !ignored && <p className="mt-1 text-xs text-amber-800">{t("sales.countedEdit")}</p>}
        <ul className="mt-1 space-y-0.5 text-xs text-zinc-500">
          {item.parts.map((p) => (
            <li key={p.pos_code || "manual"}>
              {p.pos_code ? `${p.pos_name}: ${new Big(p.sold_qty).toString()} × ${perUnit(p.per_unit_base)} = ${perUnit(p.qty_base)}` : `${t("sales.manualCorrection")}: ${new Big(p.qty_base).gt(0) ? "+" : ""}${perUnit(p.qty_base)}`}
            </li>
          ))}
        </ul>
      </td>
      <td className="py-2 pr-3 text-right font-semibold whitespace-nowrap">
        {editable && fixable ? (
          <label className="inline-flex items-center gap-1">
            <Input
              inputMode="decimal"
              aria-label={t("sales.used")}
              className={cn("w-24 text-right", !isDec(current.qty) && "border-red-400")}
              value={current.qty}
              onChange={(e) => onEdit({ ...current, qty: e.target.value.replace(",", ".") })}
            />
            <span className="text-xs font-normal text-zinc-500">{t(`units.short.${item.base_unit}`)}</span>
          </label>
        ) : (
          <>
            {qty(v.qtyBase.toString(), item).main}
            {qty(v.qtyBase.toString(), item).alt && <span className="block text-xs font-normal text-zinc-500">{qty(v.qtyBase.toString(), item).alt}</span>}
          </>
        )}
      </td>
      {item.balance_base !== null && (
        <td className={cn("py-2 pr-3 text-right whitespace-nowrap", low && "font-semibold text-red-700")}>
          {qty(item.balance_base, item).main}
          {after && !covered && !ignored && (
            <span className={cn("block text-xs", low ? "text-red-700" : "text-zinc-500")}>
              → {qty(after.toString(), item).main}
              {low && ` · ${t("sales.runningOut")}`}
            </span>
          )}
          {onSetStock && (
            <button type="button" className="mt-1 block w-full text-right text-xs font-medium text-zinc-800 underline" onClick={onSetStock}>
              {t("sales.setStock")}
            </button>
          )}
        </td>
      )}
    </tr>
  );
}

/** "Prepared by": free text, the person who made the report (reply 48). Changing it moves no stock. */
function PreparedBy({ report }: { report: SalesImport }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const qc = useQueryClient();
  const [value, setValue] = useState<string | null>(null);
  const allowed = report.status === "draft" ? can("post_write_off") : report.status !== "voided" && can("reverse_document");
  const save = useMutation({
    mutationFn: () => api<SalesImport>(`/sales-imports/${report.id}`, { method: "PATCH", body: { prepared_by: (value ?? "").trim() } }),
    onSuccess: () => {
      setValue(null);
      void qc.invalidateQueries({ queryKey: ["sales-import", report.id] });
      void qc.invalidateQueries({ queryKey: ["sales-imports"] });
    },
  });
  return (
    <div>
      <dt className="text-xs text-zinc-500">{t("sales.preparedBy")}</dt>
      <dd>
        {value === null ? (
          <span className="inline-flex items-center gap-2">
            <span className="font-medium">{report.prepared_by || "—"}</span>
            {allowed && (
              <button type="button" className="text-xs underline" onClick={() => setValue(report.prepared_by ?? "")}>
                {t("common.edit")}
              </button>
            )}
          </span>
        ) : (
          <form
            className="flex gap-1"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <Input value={value} maxLength={100} autoFocus onChange={(e) => setValue(e.target.value)} className="min-w-0" />
            <Button type="submit" disabled={save.isPending}>
              {t("common.save")}
            </Button>
          </form>
        )}
        {save.error && <span className="block text-xs text-red-700">{errorMessage(save.error, t)}</span>}
      </dd>
    </div>
  );
}

function UnmappedBlock({ lines, report }: { lines: PosLine[]; report: SalesImport }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const qc = useQueryClient();
  const admin = can("manage_catalog");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [editing, setEditing] = useState<PosLine | null>(null);
  const mark = useMutation({
    mutationFn: () => api(`/pos-items/station`, { method: "POST", body: { ids: [...picked], station: "skip" } }),
    onSuccess: () => {
      setPicked(new Set());
      void qc.invalidateQueries({ queryKey: ["sales-import", report.id] });
      void qc.invalidateQueries({ queryKey: ["pos-items"] });
    },
  });
  const ids = lines.map((l) => l.pos_item_id).filter((x): x is number => x !== null);
  const offers = useRecipeOffers();
  return (
    <Card className="mb-4 border-amber-300 bg-amber-50 p-4">
      <h2 className="font-semibold text-amber-900">{t("sales.unmappedTitle", { count: lines.length })}</h2>
      <p className="mt-1 text-sm text-amber-900">{admin ? t("sales.unmappedExplainAdmin") : t("sales.unmappedExplainStaff")}</p>
      {/* many bar items without a norm yet (reply 154): folded, so the report stays readable */}
      <details className="mt-3 overflow-x-auto" open={lines.length <= 10}>
        <summary className="cursor-pointer text-sm font-medium text-amber-900">{t("sales.unmappedList", { count: lines.length })}</summary>
        <table className="w-full min-w-[28rem] text-sm">
          <thead className="text-left text-xs text-zinc-500">
            <tr>
              {admin && (
                <th className="w-8 py-1">
                  <input
                    type="checkbox"
                    aria-label={t("sales.selectAll")}
                    className="h-4 w-4"
                    checked={ids.length > 0 && picked.size === ids.length}
                    onChange={(e) => setPicked(e.target.checked ? new Set(ids) : new Set())}
                  />
                </th>
              )}
              <th className="py-1">{t("sales.posItem")}</th>
              <th className="py-1 text-right">{t("sales.sold")}</th>
              {admin && <th />}
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.code} className="border-t border-amber-200">
                {admin && (
                  <td className="py-1.5">
                    {l.pos_item_id !== null && (
                      <input
                        type="checkbox"
                        aria-label={l.name}
                        className="h-4 w-4"
                        checked={picked.has(l.pos_item_id)}
                        onChange={(e) => {
                          const next = new Set(picked);
                          if (e.target.checked) next.add(l.pos_item_id!);
                          else next.delete(l.pos_item_id!);
                          setPicked(next);
                        }}
                      />
                    )}
                  </td>
                )}
                <td className="py-1.5">
                  {l.name} <span className="text-xs text-zinc-500">{l.code}</span>{" "}
                  {l.pos_item_id !== null && <RecipeHint offer={offers.get(l.pos_item_id)} />}
                </td>
                <td className="py-1.5 text-right">{new Big(l.qty).toString()}</td>
                {admin && (
                  <td className="py-1.5 text-right">
                    {l.pos_item_id !== null && (
                      <button type="button" className="text-sm font-medium text-zinc-800 underline" onClick={() => setEditing(l)}>
                        {t("sales.setNorm")}
                      </button>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {admin && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="secondary" disabled={picked.size === 0 || mark.isPending} onClick={() => mark.mutate()}>
            {t("sales.markSkip", { count: picked.size })}
          </Button>
          {mark.error && <span className="text-sm text-red-700">{errorMessage(mark.error, t)}</span>}
        </div>
      )}
      {editing && editing.pos_item_id !== null && (
        <NormDialog item={{ id: editing.pos_item_id, code: editing.code, name: editing.name }} onClose={() => setEditing(null)} />
      )}
    </Card>
  );
}

function VoidDialog({ report, onClose }: { report: SalesImport; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [id] = useState(uuidv4);
  const v = useMutation({
    mutationFn: () => api<SalesImport>(`/sales-imports/${report.id}/void`, { method: "POST", body: { reversal_id: id } }),
    onSuccess: (r) => {
      qc.setQueryData(["sales-import", report.id, null], r);
      void qc.invalidateQueries();
      onClose();
    },
  });
  return (
    <Modal title={t("sales.voidTitle", { date: report.sales_date })} onClose={onClose}>
      <div className="space-y-4 text-sm">
        <p>{report.status === "posted" ? t("sales.voidExplainPosted") : t("sales.voidExplain")}</p>
        {v.error && <Alert>{errorMessage(v.error, t)}</Alert>}
        <div className="flex gap-2">
          <Button variant="danger" disabled={v.isPending} onClick={() => v.mutate()}>
            {t("sales.void")}
          </Button>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

/** Units a stock can be typed in: the product's own unit, and its base unit (not for wedges: a wedge is not a piece). */
function stockUnits(item: UsageItem): Unit[] {
  const base = item.base_unit as Unit;
  return item.unit === "wedge" || item.unit === base ? [item.unit] : [item.unit, base];
}

/** Set the stock of a product at its place as it was at the start of the report's day (owner, reply 289): an
 *  adjustment of the difference, dated at that moment, in the journal. The day's sales come off it. */
function SetStockDialog({ report, item, onClose }: { report: SalesImport; item: UsageItem; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const qty = useQty();
  const [id] = useState(uuidv4); // same id on retry
  const units = stockUnits(item);
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState<Unit>(units[0]);
  const save = useMutation({
    mutationFn: () =>
      api<SalesImport>(`/sales-imports/${report.id}/stock`, {
        method: "POST",
        body: { id, product_id: item.product_id, location_id: item.location_id, qty: value.trim(), qty_unit: unit },
      }),
    onSuccess: (r) => {
      qc.setQueryData(["sales-import", report.id], r);
      void qc.invalidateQueries();
      onClose();
    },
  });
  return (
    <Modal title={t("sales.setStockTitle", { product: item.product_name, place: item.location_name ?? "" })} onClose={onClose}>
      <form
        className="space-y-4 text-sm"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <p>{t("sales.setStockExplain", { date: report.sales_date })}</p>
        {item.balance_base !== null && <p className="text-zinc-600">{t("sales.setStockOnHand", { qty: qty(item.balance_base, item).main })}</p>}
        <div className="flex items-end gap-2">
          <Field label={t("sales.setStockQty")}>
            <Input inputMode="decimal" autoFocus value={value} onChange={(e) => setValue(e.target.value.replace(",", "."))} className="w-32 text-right" />
          </Field>
          {units.length > 1 ? (
            <Select aria-label={t("sales.setStockQty")} value={unit} onChange={(e) => setUnit(e.target.value as Unit)} className="w-24">
              {units.map((u) => (
                <option key={u} value={u}>
                  {t(`units.short.${u}`)}
                </option>
              ))}
            </Select>
          ) : (
            <span className="pb-2 text-zinc-500">{t(`units.short.${unit}`)}</span>
          )}
        </div>
        {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
        <div className="flex gap-2">
          <Button type="submit" disabled={save.isPending || !isDec(value)}>
            {t("sales.setStockSave")}
          </Button>
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** A closed report with a place left out (reply 288): write that place off later through a correction. */
function IgnoredCard({ report }: { report: SalesImport }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const qc = useQueryClient();
  const [ids] = useState(() => ({ document_id: uuidv4(), reversal_id: uuidv4() })); // same ids on retry
  const save = useMutation({
    mutationFn: (kind: LocationKind) =>
      api<SalesImport>(`/sales-imports/${report.id}/correct`, {
        method: "POST",
        body: { ...ids, ignore: report.ignored_places.filter((k) => k !== kind), lines: [] },
      }),
    onSuccess: (r) => {
      qc.setQueryData(["sales-import", report.id], r);
      void qc.invalidateQueries();
    },
  });
  const kinds = report.ignored_places.map((k) => t(`sites.kinds.${k}`)).join(", ");
  return (
    <Card className="mb-4 space-y-3 p-4 text-sm">
      <p>{t("sales.ignoredNote", { kinds })}</p>
      {can("reverse_document") &&
        report.ignored_places.map((k) => (
          <div key={k} className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" disabled={save.isPending} onClick={() => save.mutate(k)}>
              {t("sales.writeOffIgnored", { kind: t(`sites.kinds.${k}`) })}
            </Button>
            <span className="text-xs text-zinc-500">{t("sales.writeOffIgnoredHint", { kind: t(`sites.kinds.${k}`) })}</span>
          </div>
        ))}
      {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
    </Card>
  );
}

/** Save corrections of a written-off report: its write-off is reversed and the corrected one posted. */
function CorrectPanel({ report, lines, valid, onDone, onCancel }: {
  report: SalesImport; lines: CorrectedLine[]; valid: boolean; onDone: () => void; onCancel: () => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [ids] = useState(() => ({ document_id: uuidv4(), reversal_id: uuidv4() })); // same ids on retry
  const save = useMutation({
    mutationFn: () => api<SalesImport>(`/sales-imports/${report.id}/correct`, { method: "POST", body: { ...ids, lines } }),
    onSuccess: () => {
      void qc.invalidateQueries();
      onDone();
    },
  });
  return (
    <div className="space-y-3">
      {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
      <div className="flex flex-wrap gap-2">
        <Button disabled={save.isPending || !valid || lines.length === 0} onClick={() => save.mutate()}>
          {t("sales.saveCorrections")}
        </Button>
        <Button variant="secondary" disabled={save.isPending} onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
    </div>
  );
}

function PostPanel({ report, lines, valid, ignore, onIgnore }: {
  report: SalesImport; lines: CorrectedLine[]; valid: boolean; ignore: LocationKind[]; onIgnore: (kinds: LocationKind[]) => void;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [docId] = useState(uuidv4); // same id on every retry of this page's write-off
  const [ack, setAck] = useState(false);
  const done = (r: SalesImport) => {
    void qc.invalidateQueries();
    qc.setQueryData(["sales-import", report.id], r);
  };
  const post = useMutation({
    mutationFn: () =>
      api<SalesImport>(`/sales-imports/${report.id}/post`, {
        method: "POST",
        body: { document_id: docId, acknowledge_unmapped: ack, ignore, lines },
      }),
    onSuccess: done,
  });
  // deleting the upload asks first, like the other actions a stray tap should not do (task 401, reply 411)
  const [discarding, setDiscarding] = useState(false);
  const discard = useMutation({
    mutationFn: () => api(`/sales-imports/${report.id}`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["sales-imports"] });
      navigate("/sales");
    },
  });
  const skipped = report.items.filter((i) => i.covered_inventory_id !== null).length;
  const blocked = report.unmapped.length > 0 && !ack;
  const allIgnored = report.places.length > 0 && report.places.every((k) => ignore.includes(k));

  return (
    <div className="space-y-3">
      {report.unmapped.length > 0 && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5 h-4 w-4" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          <span>{t("sales.ackUnmapped", { count: report.unmapped.length })}</span>
        </label>
      )}
      {skipped > 0 && <p className="text-sm text-amber-800">{t("sales.skipExplain", { count: skipped })}</p>}
      {report.places.length > 0 && (
        <fieldset className="space-y-1">
          <legend className="text-xs text-zinc-500">{t("sales.ignoreTitle")}</legend>
          {report.places.map((k) => (
            <label key={k} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4"
                checked={ignore.includes(k)}
                onChange={(e) => onIgnore(e.target.checked ? [...ignore, k] : ignore.filter((x) => x !== k))}
              />
              <span>{t("sales.ignorePlace", { kind: t(`sites.kinds.${k}`) })}</span>
            </label>
          ))}
          {allIgnored && <p className="text-sm text-amber-800">{t("sales.ignoreAll")}</p>}
        </fieldset>
      )}
      {report.missing_places.length > 0 && (
        <Alert>{t("sales.missingPlaces", { kinds: report.missing_places.map((k) => t(`sites.kinds.${k}`)).join(", "), site: report.site_name })}</Alert>
      )}
      {post.error && <Alert>{errorMessage(post.error, t)}</Alert>}
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={post.isPending || report.missing_places.length > 0 || blocked || !valid || report.items.length === 0}
          onClick={() => post.mutate()}
        >
          {t(allIgnored ? "sales.closeIgnored" : "sales.writeOff")}
        </Button>
        <Button variant="secondary" disabled={discard.isPending} onClick={() => setDiscarding(true)}>
          {t("sales.discard")}
        </Button>
      </div>
      {discarding && (
        <ConfirmDialog
          title={t("sales.discardTitle", { day: report.sales_date })}
          confirm={t("sales.discard")}
          danger
          pending={discard.isPending}
          error={discard.error}
          onConfirm={() => discard.mutate()}
          onClose={() => {
            discard.reset();
            setDiscarding(false);
          }}
        >
          {t("sales.discardText")}
        </ConfirmDialog>
      )}
    </div>
  );
}

export function SalesReportPage() {
  const { id } = useParams();
  const { t } = useTranslation();
  const { can } = useAuth();
  const dt = useDateTime();
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [voiding, setVoiding] = useState(false);
  const [editMode, setEditMode] = useState(false); // editing a written-off report (admin)
  const [editing, setEditing] = useState<PosLine | null>(null);
  const [edits, setEdits] = useState<Record<string, UsageEdit>>({}); // by place: `${product_id}-${location_id}`
  const [ignore, setIgnore] = useState<LocationKind[]>([]); // places left out of the write-off (reply 288)
  const [settingStock, setSettingStock] = useState<UsageItem | null>(null);
  const cur = useCurrency();
  const offers = useRecipeOffers();
  const q = useQuery({
    queryKey: ["sales-import", id],
    queryFn: () => api<SalesImport>(`/sales-imports/${id}`),
    placeholderData: (prev) => prev,
  });
  const r = q.data;
  if (q.error) return <Alert>{errorMessage(q.error, t)}</Alert>;
  if (!r) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const draft = r.status === "draft";
  const editable = (draft && can("post_write_off")) || (editMode && r.status === "posted");
  // recalculated at once from what is typed (owner, 2026-11-25)
  const allValid = r.items.every((i) => rowValues(i, edits[itemKey(i)], cur).valid);
  const isIgnored = (i: UsageItem) => i.ignored || (draft && i.location_kind !== null && ignore.includes(i.location_kind));
  const lines: CorrectedLine[] = r.items
    .filter((i) => edits[itemKey(i)] && !isIgnored(i) && (i.covered_inventory_id === null || !draft))
    // quantities only (owner, reply 68): no prices are sent
    .map((i) => ({ product_id: i.product_id, location_id: i.location_id, qty_base: edits[itemKey(i)].qty.trim() }));

  return (
    <div>
      <Link to="/sales" className="mb-3 inline-flex items-center gap-1 text-sm text-zinc-600 hover:text-zinc-900">
        <ArrowLeft className="h-4 w-4" /> {t("nav.sales")}
      </Link>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{t("sales.reportTitle", { date: r.sales_date })}</h1>
        <StatusBadge status={r.status} />
      </div>
      <dl className="mb-4 grid gap-3 text-sm sm:grid-cols-6">
        <div>
          <dt className="text-xs text-zinc-500">{t("sales.site")}</dt>
          <dd className="font-medium">{r.site_name}</dd>
        </div>
        <div>
          <dt className="text-xs text-zinc-500">{t("sales.file")}</dt>
          <dd className="break-all">{r.file_name || "—"}</dd>
        </div>
        <PreparedBy report={r} />
        <div>
          <dt className="text-xs text-zinc-500">{t("sales.uploadedBy")}</dt>
          <dd>
            {r.uploaded_by_name} · {dt(r.uploaded_at)}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-zinc-500">{t("sales.itemsSold")}</dt>
          <dd>
            {new Big(r.total_qty).toString()} · {t("sales.positions", { count: r.line_count })}
          </dd>
        </div>
        {r.closed_by_name && r.closed_at && (
          <div>
            <dt className="text-xs text-zinc-500">{t(`sales.closedBy.${r.status}`)}</dt>
            <dd>
              {r.closed_by_name} · {dt(r.closed_at)}
            </dd>
          </div>
        )}
      </dl>

      {r.warnings.length > 0 && (
        <Card className="mb-4 border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <ul className="list-disc space-y-1 pl-5">
            {r.warnings.map((w, i) => (
              <Warning key={i} w={w} />
            ))}
          </ul>
        </Card>
      )}

      {r.status === "posted" && r.write_off_id && (
        <Card className="mb-4 flex flex-wrap items-center gap-3 p-4 text-sm">
          <span>{t("sales.postedAt", { location: r.location_name ?? r.site_name })}</span>
          <Button variant="secondary" onClick={() => setOpenDoc(r.write_off_id)}>
            {t("sales.openDocument")}
          </Button>
        </Card>
      )}
      {r.status === "covered" && (
        <Card className="mb-4 p-4 text-sm">{t("sales.coveredBy", { id: String(r.covered_inventory_id ?? ""), location: r.location_name ?? r.site_name })}</Card>
      )}
      {r.status === "voided" && <Card className="mb-4 p-4 text-sm text-zinc-600">{t("sales.voidedNote")}</Card>}
      {r.status !== "voided" && r.status !== "draft" && r.ignored_places.length > 0 && <IgnoredCard report={r} />}

      {r.unmapped.length > 0 && r.status !== "voided" && <UnmappedBlock lines={r.unmapped} report={r} />}

      <Card className="mb-4 p-4">
        <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
          <h2 className="font-semibold">{t("sales.usageTitle")}</h2>
          <p className="text-xs text-zinc-500">{t("sales.splitHint", { site: r.site_name })}</p>
        </div>
        {r.items.length === 0 ? (
          <p className="text-sm text-zinc-500">{t("sales.noUsage")}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] text-sm">
              <thead className="text-left text-xs text-zinc-500">
                <tr>
                  <th className="py-1 pr-3">{t("sales.product")}</th>
                  <th className="py-1 pr-3 text-right">{t("sales.used")}</th>
                  {r.items[0]?.balance_base !== null && <th className="py-1 pr-3 text-right">{t("sales.onHand")}</th>}
                </tr>
              </thead>
              <tbody>
                {r.items.map((i) => (
                  <UsageRow
                    key={itemKey(i)}
                    item={i}
                    draft={draft}
                    editable={editable}
                    edit={edits[itemKey(i)]}
                    onEdit={(e) => setEdits((x) => ({ ...x, [itemKey(i)]: e }))}
                    willIgnore={draft && i.location_kind !== null && ignore.includes(i.location_kind)}
                    onSetStock={draft && can("post_write_off") && i.location_id !== null ? () => setSettingStock(i) : undefined}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {draft && can("post_write_off") && (
          <div className="mt-4 border-t border-zinc-100 pt-4">
            {editable && <p className="mb-3 text-xs text-zinc-500">{t("sales.editHint")}</p>}
            <PostPanel report={r} lines={lines} valid={allValid} ignore={ignore} onIgnore={setIgnore} />
          </div>
        )}
        {editable && !draft && (
          <div className="mt-4 border-t border-zinc-100 pt-4">
            <p className="mb-3 text-xs text-zinc-500">{t("sales.correctHint")}</p>
            <CorrectPanel
              report={r}
              lines={lines}
              valid={allValid}
              onDone={() => {
                setEditMode(false);
                setEdits({});
              }}
              onCancel={() => {
                setEditMode(false);
                setEdits({});
              }}
            />
          </div>
        )}
        {(r.status === "posted" || r.status === "covered" || r.status === "ignored") && can("reverse_document") && !editMode && (
          <div className="mt-4 flex flex-wrap gap-2 border-t border-zinc-100 pt-4">
            {r.status === "posted" && <Button onClick={() => setEditMode(true)}>{t("sales.editUsage")}</Button>}
            <Button variant="secondary" onClick={() => setVoiding(true)}>
              {t("sales.voidAndReimport")}
            </Button>
          </div>
        )}
      </Card>

      {r.skipped.length > 0 && (
        <details className="mb-4 rounded-xl border border-zinc-200 bg-white p-4 text-sm">
          <summary className="cursor-pointer font-medium">{t("sales.skippedTitle", { count: r.skipped.length })}</summary>
          <ul className="mt-2 grid gap-1 sm:grid-cols-2">
            {r.skipped.map((l) => (
              <li key={l.code} className="flex justify-between gap-2">
                <span>
                  {l.name} <span className="text-xs text-zinc-500">{l.code}</span>{" "}
                  {l.pos_item_id !== null && <RecipeHint offer={offers.get(l.pos_item_id)} />}
                </span>
                <span className="flex items-center gap-2">
                  {new Big(l.qty).toString()}
                  {can("manage_catalog") && l.pos_item_id !== null && (
                    <button type="button" className="text-xs underline" onClick={() => setEditing(l)}>
                      {t("common.edit")}
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {openDoc && <DocumentView id={openDoc} onClose={() => setOpenDoc(null)} />}
      {voiding && <VoidDialog report={r} onClose={() => setVoiding(false)} />}
      {settingStock && <SetStockDialog report={r} item={settingStock} onClose={() => setSettingStock(null)} />}
      {editing && editing.pos_item_id !== null && (
        <NormDialog item={{ id: editing.pos_item_id, code: editing.code, name: editing.name, station: "skip", components: [] }} onClose={() => setEditing(null)} />
      )}
    </div>
  );
}
