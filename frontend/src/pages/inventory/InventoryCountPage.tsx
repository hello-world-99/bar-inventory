import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Big from "big.js";
import { ArrowLeft, CloudOff } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { ProductPicker, useActiveLocations, useActiveProducts } from "@/components/pickers";
import { Alert, Badge, Button, Card, cn, Input, PageHeader, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { enqueue, isDefinite, loadQueue, settle, toRequest, type PendingCount } from "@/lib/countQueue";
import { rowParts, type Parts } from "@/lib/countRow";
import { uuidv4 } from "@/lib/uuid";
import { errorMessage } from "@/lib/errors";
import { useDateTime, useQty } from "@/lib/format";
import type { Inventory, InventoryLine, PendingDays, Product } from "@/lib/types";
import { fromBase, plain } from "@/lib/units";
import { DocumentView } from "../documents/DocumentView";
import { statusTone } from "./InventoryListPage";

type Filter = "all" | "todo" | "diff";

/** Sends pending counts of this inventory; keeps them on network failure, drops them on a definite answer. */
function usePendingCounts(inventoryId: number, userId: number, onSent: () => void) {
  const { t } = useTranslation();
  const [pending, setPending] = useState<PendingCount[]>(() => loadQueue(userId, inventoryId));
  const [problems, setProblems] = useState<Record<number, string>>({});
  const busy = useRef(false);
  const again = useRef(false);
  // versions this device just produced, so an input made before the page refetched does not conflict with itself
  const sentVersion = useRef<Record<number, number>>({});

  // One upload at a time, in order; an input saved during a run triggers another run right after it.
  const flush = useCallback(async () => {
    if (busy.current) {
      again.current = true;
      return;
    }
    busy.current = true;
    try {
      do {
        again.current = false;
        for (const queued of loadQueue(userId, inventoryId)) {
          // re-read: an answer to the previous upload may have handed this entry a newer version
          const item = loadQueue(userId, inventoryId).find((x) => x.entryId === queued.entryId);
          if (!item) continue;
          try {
            const line = await api<InventoryLine>(`/inventories/${item.inventoryId}/lines/${item.productId}`, { method: "PUT", body: toRequest(item) });
            settle(item, line.version);
            sentVersion.current[item.productId] = line.version;
            setProblems((p) => ({ ...p, [item.productId]: "" }));
          } catch (err) {
            const definite = err instanceof ApiError && isDefinite(err.status);
            if (!definite) return; // offline, server restarting or signed out: keep the queue, retry later
            settle(item, null);
            setProblems((p) => ({
              ...p,
              [item.productId]: err instanceof ApiError && err.detail?.code === "version_conflict" ? t("inventory.conflict") : errorMessage(err, t),
            }));
          }
        }
      } while (again.current);
    } finally {
      busy.current = false;
      setPending(loadQueue(userId, inventoryId));
      onSent();
    }
  }, [inventoryId, userId, onSent, t]);

  useEffect(() => {
    void flush();
    const retry = () => void flush();
    window.addEventListener("online", retry);
    const timer = window.setInterval(retry, 15_000);
    return () => {
      window.removeEventListener("online", retry);
      window.clearInterval(timer);
    };
  }, [flush]);

  const save = (item: PendingCount) => {
    const own = sentVersion.current[item.productId];
    enqueue(own !== undefined && (item.version === null || own > item.version) ? { ...item, version: own } : item);
    setPending(loadQueue(userId, inventoryId));
    void flush();
  };
  return { pending, problems, save };
}

/** Focus the first input of the next row that has one (Enter moves down the list, owner reply 194; rows of products
 * switched off meanwhile have no input and are skipped, reply 197). */
function focusNextRow(from: HTMLElement): boolean {
  const next = [...document.querySelectorAll<HTMLInputElement>("[data-count-row]")].find(
    (el) => from.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING && !from.closest("[data-row]")?.contains(el),
  );
  next?.focus();
  return !!next;
}

/**
 * One product of the count as a row of a plain list with its input(s) (owner, reply 194: "all positions in a list,
 * I just type the numbers"). Enter or leaving the row saves; Enter also goes to the next row. Empty = not counted.
 */
function CountRow({ line, index, editable, noReport, pending, problem, onSave, onClear }: {
  line: InventoryLine; index: number; editable: boolean; noReport?: boolean; pending?: PendingCount; problem?: string;
  onSave: (parts: Parts) => void; onClear: () => void;
}) {
  const { t } = useTranslation();
  const qty = useQty();
  const dt = useDateTime();
  // bottles: full + open ml; everything else one field in the product's own unit, decimals allowed — no grams field
  // and no unit picker on the count (owner, reply 200: "align the inputs and remove the grams input")
  const inner = line.unit === "bottle" ? ("ml" as const) : undefined;
  const [full, setFull] = useState("");
  const [open, setOpen] = useState("");
  const [value, setValue] = useState("");
  const counted = line.counted_base !== null;
  const diff = line.diff_base !== null ? new Big(line.diff_base) : null;
  const canType = editable && line.product_active;

  // only what was typed is sent, once: an untouched or erased row sends nothing (reviewer, reply 195)
  function submit(): boolean {
    const parts = rowParts(line.unit, inner, { full, open, value, unit: line.unit });
    if (!parts) return false;
    onSave(parts);
    setFull("");
    setOpen("");
    setValue("");
    return true;
  }
  const keys = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (inner && e.currentTarget.dataset.countRow !== undefined) {
      e.currentTarget.parentElement?.querySelector<HTMLInputElement>("[data-open]")?.focus(); // full -> open -> next row
      return;
    }
    if (!focusNextRow(e.currentTarget)) submit(); // moving on blurs this row, and leaving the row saves it (once)
  };
  // what is already counted shows in the field itself, greyed, until something new is typed over it
  const shown = counted ? plain(fromBase(line.counted_base!, line.unit, line)) : "";
  const num = (set: (v: string) => void) => (e: React.ChangeEvent<HTMLInputElement>) => set(e.target.value.replace(",", "."));

  return (
    <div
      data-row
      className={cn(
        "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 px-3 py-2 sm:grid-cols-[minmax(0,1fr)_6.5rem_11.5rem_9rem]",
        counted && "bg-emerald-50/40",
        !line.product_active && "opacity-60",
      )}
      onBlur={(e) => {
        if (canType && !e.currentTarget.contains(e.relatedTarget as Node | null)) submit(); // leaving the row saves what was typed
      }}
    >
      <div className="min-w-0">
        <div className="truncate font-medium">{line.product_name}</div>
        <div className="truncate text-xs text-zinc-500">{line.product_sku}</div>
      </div>
      <div className="hidden text-right text-sm text-zinc-500 sm:block">
        {noReport ? <span className="text-xs text-amber-700">{t("inventory.noReportShort")}</span> : line.expected_base !== null ? qty(line.expected_base, line).main : ""}
      </div>
      <div className="col-span-2 row-start-2 flex items-center gap-1.5 sm:col-span-1 sm:row-start-auto">
        {canType &&
          (inner ? (
            <>
              <Input
                data-count-row={index}
                inputMode="decimal"
                className="w-24 shrink-0"
                enterKeyHint="next"
                placeholder={t("inventory.fullBottlesShort")}
                aria-label={t("inventory.fullBottles")}
                value={full}
                onChange={num(setFull)}
                onKeyDown={keys}
              />
              <Input
                data-open
                inputMode="decimal"
                enterKeyHint="next"
                className="w-20 min-w-0"
                placeholder="+ ml"
                aria-label={t("inventory.openMl", { size: plain(new Big(line.unit_size)) })}
                value={open}
                onChange={num(setOpen)}
                onKeyDown={keys}
              />
            </>
          ) : (
            <>
              <Input data-count-row={index} inputMode="decimal" enterKeyHint="next" className="w-24 shrink-0" placeholder={shown} aria-label={t("inventory.counted")} value={value} onChange={num(setValue)} onKeyDown={keys} />
              <span className="w-20 truncate text-sm text-zinc-500">{t(`units.short.${line.unit}`)}</span>
            </>
          ))}
      </div>
      <div className="col-start-2 row-start-1 flex flex-wrap items-center justify-end gap-1.5 text-sm sm:col-start-auto sm:row-start-auto">
        {counted && (
          <span className="font-semibold" title={line.counted_at ? t("inventory.countedBy", { who: line.counted_by_name, when: dt(line.counted_at) }) : undefined}>
            {qty(line.counted_base!, line).main}
          </span>
        )}
        {diff && !diff.eq(0) && (
          <Badge tone={diff.lt(0) ? "red" : "green"}>
            {diff.gt(0) ? "+" : ""}
            {qty(line.diff_base!, line).main}
          </Badge>
        )}
        {pending && (
          <Badge tone="amber">
            <CloudOff className="mr-1 h-3 w-3" />
            {t("inventory.pending")}
          </Badge>
        )}
        {counted && editable && (
          <button type="button" className="text-xs text-zinc-500 underline hover:text-zinc-800" onClick={onClear}>
            {t("inventory.clear")}
          </button>
        )}
        {!counted && !pending && <span className="text-xs text-zinc-400">—</span>}
      </div>
      {problem && (
        <div className="col-span-full">
          <Alert>{problem}</Alert>
        </div>
      )}
    </div>
  );
}

function CompleteDialog({ inv, onClose }: { inv: Inventory; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [zero, setZero] = useState(false);
  const done = useMutation({
    mutationFn: () => api<Inventory>(`/inventories/${inv.id}/complete`, { method: "POST", body: { zero_uncounted: zero } }),
    onSuccess: (r) => {
      qc.setQueryData(["inventory", inv.id], r);
      void qc.invalidateQueries();
      onClose();
    },
  });
  const uncounted = inv.line_count - inv.counted_count;
  // Sales of days without a POS write-off are still in the expected quantity: they would read as a shortage (reply 32, P3).
  const pendingSales = useQuery({
    queryKey: ["sales-pending", inv.location_id],
    queryFn: () => api<PendingDays>(`/sales-imports/pending-days?location_id=${inv.location_id}`),
  }).data;
  // the evening count of a kitchen: today's sales are expected to be in it (the POS file comes tomorrow), and nothing
  // is zeroed - the list holds norm products that may simply not be on the shelf (replies 189, 191)
  const daily = !!inv.business_date;
  const pendingDays = (pendingSales?.days ?? []).filter((d) => !daily || d !== inv.business_date);
  return (
    <Modal title={t("inventory.completeTitle", { name: inv.location_name })} onClose={onClose}>
      <div className="space-y-4 text-sm">
        {done.error && <Alert>{errorMessage(done.error, t)}</Alert>}
        <p>{t("inventory.completeExplain")}</p>
        {pendingSales && pendingDays.length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
            <p className="font-medium">{t("inventory.pendingSalesTitle")}</p>
            <p>
              {t("inventory.pendingSales", { days: pendingDays.join(", ") })}
              {pendingSales.more > 0 && t("inventory.pendingSalesMore", { count: pendingSales.more })}
            </p>
          </div>
        )}
        {inv.pos_status === "none" && !inv.blind && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">{t("inventory.expectedNoPos", { day: inv.pos_day })}</div>
        )}
        {uncounted > 0 && !daily && (
          <label className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <input type="checkbox" className="mt-0.5 h-4 w-4" checked={zero} onChange={(e) => setZero(e.target.checked)} />
            <span>
              {t("inventory.zeroUncounted", { count: uncounted })}
              <span className="block text-xs text-zinc-600">{t("inventory.zeroUncountedHint")}</span>
            </span>
          </label>
        )}
        <div className="flex gap-2">
          <Button disabled={done.isPending} onClick={() => done.mutate()}>
            {t("inventory.confirmComplete")}
          </Button>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

export function InventoryCountPage() {
  const { id } = useParams();
  const invId = Number(id);
  const { t } = useTranslation();
  const { can, user } = useAuth();
  const qc = useQueryClient();
  const dt = useDateTime();
  const products = useActiveProducts().data ?? [];
  const allLocations = useActiveLocations().data ?? [];
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [extra, setExtra] = useState<Product | null>(null);
  const [completing, setCompleting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [openDoc, setOpenDoc] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ["inventory", invId],
    queryFn: () => api<Inventory>(`/inventories/${invId}`),
    refetchInterval: (query) => (query.state.data?.status === "in_progress" ? 20_000 : false), // see colleagues' counts
  });
  const refresh = useCallback(() => void qc.invalidateQueries({ queryKey: ["inventory", invId] }), [qc, invId]);
  const { pending, problems, save } = usePendingCounts(invId, user?.id ?? 0, refresh);
  const cancel = useMutation({
    mutationFn: () => api<Inventory>(`/inventories/${invId}/cancel`, { method: "POST" }),
    onSuccess: () => {
      setCancelling(false);
      void qc.invalidateQueries();
    },
  });
  const clear = useMutation({
    mutationFn: (l: InventoryLine) => api(`/inventories/${invId}/lines/${l.product_id}/count?version=${l.version}`, { method: "DELETE" }),
    onSettled: refresh,
  });

  const inv = q.data;
  const placeKind = allLocations.find((l) => l.id === inv?.location_id)?.kind ?? null; // bar or kitchen products only (238)
  const editable = inv?.status === "in_progress" && can("inventory_count");
  const noReport = !!inv && !inv.blind && inv.pos_status === "none"; // today's Excel not uploaded (reply 203)
  const lines = useMemo(() => {
    const s = search.trim().toLowerCase();
    // a kitchen count (any, reply 206): Expected = start + in - what today's POS file uses, the difference against it (reply 201); without
    // the file neither is shown, not the book stock (owner, reply 203; reviewer, 204). Completing still sets the stock
    // to what was counted.
    const shown = (inv?.lines ?? []).map((l) =>
      !inv?.pos_status
        ? l
        : {
            ...l,
            expected_base: l.expected_pos_base ?? null,
            diff_base: l.expected_pos_base == null || l.counted_base === null ? null : new Big(l.counted_base).minus(l.expected_pos_base).toString(),
          },
    );
    return shown.filter((l) => {
      if (s && !l.product_name.toLowerCase().includes(s) && !l.product_sku.toLowerCase().includes(s)) return false;
      if (filter === "todo") return l.counted_base === null;
      if (filter === "diff") return l.diff_base !== null && !new Big(l.diff_base).eq(0);
      return true;
    }).sort((a, b) => a.category_name.localeCompare(b.category_name) || a.product_name.localeCompare(b.product_name)); // shelf by shelf
  }, [inv, search, filter]);

  if (!inv) return <PageHeader title={q.error ? errorMessage(q.error, t) : t("common.loading")} />;

  const saveLine = (productId: number, version: number | null) => (parts: Parts) =>
    save({ key: `${invId}:${productId}`, entryId: uuidv4(), userId: user?.id ?? 0, inventoryId: invId, productId, parts, countedAt: new Date().toISOString(), version });
  const extraLine: InventoryLine | null =
    extra && !inv.lines.some((l) => l.product_id === extra.id)
      ? { product_id: extra.id, product_name: extra.name, product_sku: extra.sku, category_code: extra.category_code, category_name: extra.category_name, unit: extra.unit, base_unit: extra.base_unit, unit_size: extra.unit_size, piece_weight_g: extra.piece_weight_g, product_active: true, counted_base: null, counted_at: null, counted_by_name: null, version: 0, expected_at_start_base: null, expected_base: null, diff_base: null, unit_cost_base: null, diff_cost: null }
      : null;

  return (
    <>
      <Link to="/inventory" className="mb-3 inline-flex items-center gap-1 text-sm text-zinc-600 hover:text-zinc-900">
        <ArrowLeft className="h-4 w-4" /> {t("nav.inventory")}
      </Link>
      <PageHeader
        title={`${inv.location_name} · #${inv.id}`}
        actions={
          inv.status === "in_progress" &&
          can("inventory_review") && (
            <>
              <Button onClick={() => setCompleting(true)} disabled={pending.length > 0}>
                {t("inventory.complete")}
              </Button>
              <Button variant="secondary" onClick={() => setCancelling(true)}>
                {t("inventory.cancel")}
              </Button>
            </>
          )
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-zinc-600">
        <Badge tone={statusTone(inv.status)}>{t(`inventory.status.${inv.status}`)}</Badge>
        <span>{t("inventory.progress", { counted: inv.counted_count, total: inv.line_count })}</span>
        <span>· {t("inventory.startedBy", { who: inv.started_by_name, when: dt(inv.started_at) })}</span>
        {inv.blind && <Badge>{t("inventory.blind")}</Badge>}
        {pending.length > 0 && <Badge tone="amber">{t("inventory.pendingCount", { count: pending.length })}</Badge>}
      </div>
      {inv.status === "in_progress" && pending.length > 0 && can("inventory_review") && <p className="mb-3 text-xs text-amber-700">{t("inventory.syncBeforeComplete")}</p>}

      {inv.status !== "in_progress" && inv.adjustment_document_id && (
        <Card className="mb-4">
          {inv.adjustment_document_id && (
            <Button variant="secondary" className="mt-3" onClick={() => setOpenDoc(inv.adjustment_document_id)}>
              {t("inventory.openAdjustment")}
            </Button>
          )}
        </Card>
      )}

      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Input type="search" placeholder={t("common.search")} value={search} onChange={(e) => setSearch(e.target.value)} />
        <Select value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
          <option value="all">{t("inventory.filter.all")}</option>
          <option value="todo">{t("inventory.filter.todo")}</option>
          {!inv.blind && !noReport && <option value="diff">{t("inventory.filter.diff")}</option>}
        </Select>
        {editable && (
          <ProductPicker
            products={products.filter((p) => !inv.lines.some((l) => l.product_id === p.id) && (!placeKind || p.place_kind === placeKind))} // reply 238
            value={extra?.id ?? null}
            onChange={setExtra}
          />
        )}
      </div>
      {editable && <p className="-mt-2 mb-4 text-xs text-zinc-500">{t("inventory.addHint")}</p>}

      {editable && <p className="mb-2 text-xs text-zinc-500">{t("inventory.listHint")}</p>}
      {!inv.blind && inv.pos_status && (
        <p className={cn("mb-2 text-xs", noReport ? "font-medium text-amber-700" : "text-zinc-500")}>
          {t(noReport ? "inventory.expectedNoPos" : "inventory.expectedByPos", { day: inv.pos_day })}
        </p>
      )}
      <Card className="divide-y divide-zinc-100 p-0">
        <div className="hidden grid-cols-[minmax(0,1fr)_6.5rem_11.5rem_9rem] gap-x-3 px-3 py-2 text-xs font-medium text-zinc-500 sm:grid">
          <span>{t("daily.product")}</span>
          <span className="text-right">{inv.blind ? "" : t("inventory.expected")}</span>
          <span>{editable ? t("inventory.enter") : ""}</span>
          <span className="text-right">{t("inventory.counted")}</span>
        </div>
        {extraLine && (
          <CountRow line={extraLine} index={0} editable pending={pending.find((p) => p.productId === extraLine.product_id)} problem={problems[extraLine.product_id]} onSave={saveLine(extraLine.product_id, 0)} onClear={() => undefined} />
        )}
        {lines.map((l, i) => (
          <CountRow
            key={l.product_id}
            line={l}
            index={i + (extraLine ? 1 : 0)}
            editable={editable}
            noReport={noReport}
            pending={pending.find((p) => p.productId === l.product_id)}
            problem={problems[l.product_id]}
            onSave={saveLine(l.product_id, l.version)}
            onClear={() => clear.mutate(l)}
          />
        ))}
        {lines.length === 0 && !extraLine && <p className="py-8 text-center text-sm text-zinc-500">{t("common.noResults")}</p>}
      </Card>

      {completing && <CompleteDialog inv={inv} onClose={() => setCompleting(false)} />}
      {cancelling && (
        <Modal title={t("inventory.cancelTitle")} onClose={() => setCancelling(false)}>
          <p className="text-sm">{t("inventory.cancelExplain")}</p>
          {cancel.error && <Alert>{errorMessage(cancel.error, t)}</Alert>}
          <div className="mt-4 flex gap-2">
            <Button variant="danger" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              {t("inventory.cancel")}
            </Button>
            <Button variant="secondary" onClick={() => setCancelling(false)}>
              {t("common.cancel")}
            </Button>
          </div>
        </Modal>
      )}
      {openDoc && <DocumentView id={openDoc} onClose={() => setOpenDoc(null)} />}
    </>
  );
}
