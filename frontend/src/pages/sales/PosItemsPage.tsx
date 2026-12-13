import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { useActiveProducts } from "@/components/pickers";
import { DataTable } from "@/components/DataTable";
import { Alert, Badge, Input, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useQty } from "@/lib/format";
import type { PosComponent, PosItem } from "@/lib/types";
import { stationByParts } from "@/lib/station";
import { baseUnitInfo } from "@/lib/units";
import { LineText, NormDialog, RecipeHint, useRecipeOffers } from "./NormDialog";

function NormText({ c }: { c: PosComponent }) {
  const qty = useQty();
  // norms are small (grams, pieces): show them in the base unit rather than "0.35 kg"
  return (
    <span>
      {c.product_name} {qty(c.qty_base, baseUnitInfo(c)).main}
    </span>
  );
}

/** Norms per POS item (kitchen and bar): what one sold unit consumes. */
export function PosItemsPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<PosItem | null>(null);
  const q = useQuery({ queryKey: ["pos-items"], queryFn: () => api<PosItem[]>("/pos-items") });
  const offers = useRecipeOffers();
  const products = useActiveProducts().data;
  // the station disagrees with what the norm is made of: a drink on the kitchen or a dish on the bar (reply 216)
  const mismatch = (i: PosItem) => {
    if (i.station === "skip" || !products) return false;
    const cat = (id: number | null) => products.find((p) => p.id === id)?.category_code;
    const parts = i.lines.length
      ? i.lines.map((x) => ({ categoryCode: cat(x.product_id), premix: !!x.premix_id, measure: !!x.measure_id }))
      : i.components.map((c) => ({ categoryCode: cat(c.product_id) }));
    const s = stationByParts(parts);
    return s !== null && s !== i.station;
  };

  const columns = useMemo<ColumnDef<PosItem>[]>(
    () => [
      { id: "name", header: t("sales.posItem"), accessorKey: "name" },
      { id: "code", header: t("sales.code"), accessorKey: "code" },
      {
        id: "station",
        header: t("sales.station"),
        accessorFn: (i) => t(`sales.stations.${i.station}`),
        cell: ({ row }) => (
          <span className="flex flex-wrap items-center gap-1">
            {t(`sales.stations.${row.original.station}`)}
            {mismatch(row.original) && <Badge tone="amber">{t("sales.stationMismatch")}</Badge>}
          </span>
        ),
      },
      {
        id: "norm",
        header: t("sales.norm"),
        enableSorting: false,
        accessorFn: (i) => [...i.components.map((c) => c.product_name), ...i.lines.map((x) => x.name)].join(" "),
        cell: ({ row }) => {
          const i = row.original;
          if (!i.components.length)
            return (
              <span className="flex flex-wrap gap-1">
                {i.station === "skip" ? <Badge>{t("sales.stations.skip")}</Badge> : <Badge tone="amber">{t("sales.noNorm")}</Badge>}
                <RecipeHint offer={offers.get(i.id)} />
              </span>
            );
          // the lines as defined ("Coke 1 × Cinder glass"); older norms have only components
          return (
            <ul className="space-y-0.5">
              {i.lines.length
                ? i.lines.map((x, n) => (
                    <li key={n}>
                      <LineText x={x} />
                    </li>
                  ))
                : i.components.map((c) => (
                    <li key={c.product_id}>
                      <NormText c={c} />
                    </li>
                  ))}
            </ul>
          );
        },
      },
    ],
    [t, offers, products],
  );

  return (
    <div>
      <PageHeader
        title={t("nav.posItems")}
        actions={
          <Link to="/sales" className="text-sm font-medium text-zinc-700 underline">
            {t("nav.sales")}
          </Link>
        }
      />
      <p className="mb-4 max-w-3xl text-sm text-zinc-600">{t("sales.posItemsExplain")}</p>
      <div className="mb-3 max-w-xs">
        <Input type="search" placeholder={t("common.search")} value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {q.error && <Alert>{errorMessage(q.error, t)}</Alert>}
      <DataTable
        data={q.data}
        columns={columns}
        loading={q.isLoading}
        search={search}
        onRowClick={can("manage_catalog") ? (i) => setEditing(i) : undefined}
        empty={t("sales.noPosItems")}
      />
      {editing && <NormDialog item={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}
