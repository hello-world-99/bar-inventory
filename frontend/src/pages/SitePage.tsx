import { useTranslation } from "react-i18next";
import { Navigate, useParams, useSearchParams } from "react-router-dom";
import { useSites } from "@/components/pickers";
import { Alert, cn, PageHeader } from "@/components/ui";
import { errorMessage } from "@/lib/errors";
import type { LocationKind } from "@/lib/types";
import { DailyCountTab } from "./DailyCountTab";
import { ProductsTab } from "./ProductsPage";
import { StockTab } from "./StockPage";

type Tab = "stock" | "products" | "daily";

/**
 * A site (HQ, C2) from the left menu "Stock" (owner, replies 171-175): its Stock and Products, filtered All / Bar /
 * Kitchen. The tab and the filter live in the URL (?tab=products&place=bar), so the dashboard can link straight in.
 */
export function SitePage() {
  const { t } = useTranslation();
  const { siteId } = useParams();
  const [params, setParams] = useSearchParams();
  const sites = useSites();
  const site = sites.data?.find((s) => String(s.id) === siteId);
  const tab: Tab = params.get("tab") === "products" ? "products" : params.get("tab") === "daily" ? "daily" : "stock";
  const place = (["bar", "kitchen"] as const).find((k) => k === params.get("place")) ?? null;
  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  if (sites.error) return <Alert>{errorMessage(sites.error, t)}</Alert>;
  if (!sites.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  if (!site) return <Navigate to="/stock" replace />;
  const locationId = place ? (site.places.find((p) => p.kind === place && p.is_active)?.id ?? null) : null;
  const kitchenId = site.places.find((p) => p.kind === "kitchen" && p.is_active)?.id ?? null;

  return (
    <>
      <PageHeader title={site.name} />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Segmented
          label={t("site.view")}
          value={tab}
          options={[
            { value: "stock", label: t("nav.stock") },
            { value: "products", label: t("nav.products") },
            // the evening count of the kitchen (owner, replies 184-188)
            ...(kitchenId !== null ? [{ value: "daily", label: t("daily.tab") }] : []),
          ]}
          onChange={(v) => set("tab", v === "stock" ? null : v)}
        />
        {tab !== "daily" && (
        <Segmented
          label={t("site.place")}
          value={place ?? "all"}
          options={[
            { value: "all", label: t("common.all") },
            { value: "bar", label: t("sites.kinds.bar") },
            { value: "kitchen", label: t("sites.kinds.kitchen") },
          ]}
          onChange={(v) => set("place", v === "all" ? null : v)}
        />
        )}
      </div>
      {tab === "daily" && kitchenId !== null ? (
        <DailyCountTab key={site.id} kitchenId={kitchenId} day={params.get("day")} onDay={(d) => set("day", d)} />
      ) : tab === "daily" ? (
        <p className="text-sm text-zinc-500">{t("stock.empty")}</p>
      ) : tab === "stock" && place && locationId === null ? (
        // the chosen place is switched off: nothing here, as on Products (reply 178)
        <p className="text-sm text-zinc-500">{t("stock.empty")}</p>
      ) : tab === "stock" ? (
        <StockTab key={`${site.id}-${place}`} siteId={site.id} locationId={locationId} />
      ) : (
        <ProductsTab key={`${site.id}-${place}`} siteId={site.id} place={place as LocationKind | null} lowFirst={params.get("low") === "1"} />
      )}
    </>
  );
}

export function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-zinc-300 bg-white p-0.5 text-sm">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn("min-h-9 rounded-md px-3", value === o.value ? "bg-zinc-900 text-white" : "text-zinc-700 hover:bg-zinc-100")}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Old /stock and /products links (dashboard, bookmarks): the first site, keeping the query (reply 173). */
export function ToFirstSite({ tab }: { tab: Tab }) {
  const { t } = useTranslation();
  const sites = useSites();
  const [params] = useSearchParams();
  if (!sites.data) return <p className="text-sm text-zinc-500">{t("common.loading")}</p>;
  const first = sites.data[0];
  if (!first) return <p className="text-sm text-zinc-500">{t("site.none")}</p>;
  const next = new URLSearchParams(params);
  if (tab === "products") next.set("tab", "products");
  if (next.get("low_stock") === "true") {
    next.delete("low_stock");
    next.set("low", "1");
  }
  const q = next.toString();
  return <Navigate to={`/stock/${first.id}${q ? `?${q}` : ""}`} replace />;
}
