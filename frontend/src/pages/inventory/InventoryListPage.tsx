import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { LocationSelect, useActiveLocations } from "@/components/pickers";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useDateTime } from "@/lib/format";
import type { Inventory } from "@/lib/types";

export function statusTone(s: Inventory["status"]) {
  return s === "in_progress" ? "amber" : s === "completed" ? "green" : "neutral";
}

export function InventoryListPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const nav = useNavigate();
  const qc = useQueryClient();
  const dt = useDateTime();
  const locations = useActiveLocations().data ?? [];
  const [starting, setStarting] = useState(false);
  const [location, setLocation] = useState<number | null>(null);
  const [comment, setComment] = useState("");
  const [params, setParams] = useSearchParams();
  const locFilter = params.get("location") ?? "";
  const statusFilter = params.get("status") ?? "";
  const setFilter = (key: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(key, v);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const query = `/inventories?limit=100${locFilter ? `&location_id=${locFilter}` : ""}${statusFilter ? `&status=${statusFilter}` : ""}`;
  const list = useQuery({ queryKey: ["inventories", locFilter, statusFilter], queryFn: () => api<Inventory[]>(query) });

  const start = useMutation({
    mutationFn: () => api<Inventory>("/inventories", { method: "POST", body: { location_id: location, comment } }),
    onSuccess: (inv) => {
      void qc.invalidateQueries({ queryKey: ["inventories"] });
      void qc.invalidateQueries({ queryKey: ["locations"] });
      nav(`/inventory/${inv.id}`);
    },
  });
  const running = (list.data ?? []).find((i) => i.status === "in_progress" && i.location_id === location);

  return (
    <>
      <PageHeader title={t("nav.inventory")} actions={can("inventory_count") && <Button onClick={() => setStarting(true)}>{t("inventory.start")}</Button>} />
      {list.error && <Alert>{errorMessage(list.error, t)}</Alert>}
      <div className="mb-3 grid gap-2 sm:grid-cols-[16rem_12rem]">
        <Select value={locFilter} onChange={(e) => setFilter("location", e.target.value)} aria-label={t("docs.location")}>
          <option value="">{t("inventory.allPlaces")}</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </Select>
        <Select value={statusFilter} onChange={(e) => setFilter("status", e.target.value)} aria-label={t("inventory.colStatus")}>
          <option value="">{t("inventory.allStatuses")}</option>
          {(["in_progress", "completed", "cancelled"] as const).map((st) => (
            <option key={st} value={st}>
              {t(`inventory.status.${st}`)}
            </option>
          ))}
        </Select>
      </div>
      {list.data?.length === 0 && (
        <Card>
          <p className="text-sm text-zinc-500">{t("inventory.empty")}</p>
        </Card>
      )}
      {/* counts as a list, newest first (owner, reply 194) */}
      {!!list.data?.length && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-zinc-500">
              <tr className="border-b border-zinc-100">
                <th className="px-3 py-2 font-medium">{t("inventory.colDate")}</th>
                <th className="px-3 py-2 font-medium">{t("docs.location")}</th>
                <th className="px-3 py-2 font-medium">{t("inventory.colKind")}</th>
                <th className="px-3 py-2 font-medium">{t("inventory.colStatus")}</th>
                <th className="px-3 py-2 text-right font-medium">{t("inventory.colProgress")}</th>
                <th className="hidden px-3 py-2 font-medium md:table-cell">{t("inventory.colBy")}</th>
                <th className="hidden px-3 py-2 font-medium lg:table-cell">{t("inventory.colClosed")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {list.data.map((inv) => (
                <tr key={inv.id} className="cursor-pointer hover:bg-zinc-50" onClick={() => nav(`/inventory/${inv.id}`)}>
                  <td className="whitespace-nowrap px-3 py-2">
                    <Link to={`/inventory/${inv.id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                      {inv.business_date ?? dt(inv.started_at, { dateStyle: "medium" })}
                    </Link>
                    <span className="ml-1 text-xs text-zinc-400">#{inv.id}</span>
                  </td>
                  <td className="px-3 py-2">{inv.location_name}</td>
                  <td className="px-3 py-2 text-zinc-600">{inv.business_date ? t("inventory.kindDaily") : t("inventory.kindFull")}</td>
                  <td className="px-3 py-2">
                    <Badge tone={statusTone(inv.status)}>{t(`inventory.status.${inv.status}`)}</Badge>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                    {inv.counted_count} / {inv.line_count}
                  </td>
                  <td className="hidden px-3 py-2 text-zinc-600 md:table-cell">{inv.started_by_name}</td>
                  <td className="hidden px-3 py-2 text-xs text-zinc-500 lg:table-cell">
                    {inv.closed_at && inv.status !== "in_progress" ? t(`inventory.closedBy.${inv.status}`, { when: dt(inv.closed_at), who: inv.closed_by_name }) : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {starting && (
        <Modal title={t("inventory.start")} onClose={() => setStarting(false)}>
          <div className="space-y-4">
            {start.error && !(start.error instanceof ApiError && start.error.status === 409) && <Alert>{errorMessage(start.error, t)}</Alert>}
            <Field label={t("docs.location")}>
              <LocationSelect locations={locations} value={location} onChange={setLocation} />
            </Field>
            <Field label={t("docs.comment")}>
              <Input value={comment} onChange={(e) => setComment(e.target.value)} maxLength={1000} />
            </Field>
            {running || (start.error instanceof ApiError && start.error.status === 409) ? (
              <div className="space-y-2">
                <Alert>{t("inventory.alreadyRunning")}</Alert>
                {running && <Button onClick={() => nav(`/inventory/${running.id}`)}>{t("inventory.openRunning")}</Button>}
              </div>
            ) : (
              <p className="text-sm text-zinc-600">{t("inventory.startHint")}</p>
            )}
            <div className="flex gap-2">
              <Button disabled={!location || start.isPending || !!running} onClick={() => start.mutate()}>
                {t("inventory.start")}
              </Button>
              <Button variant="secondary" onClick={() => setStarting(false)}>
                {t("common.cancel")}
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
