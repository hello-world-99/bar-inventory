import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { useSites } from "@/components/pickers";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import type { Location, LocationKind, Site } from "@/lib/types";

/** A site (HQ, C2) comes with its bar and its kitchen (owner, replies 146-147; admin only). */
function SiteForm({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const save = useMutation({
    mutationFn: () => api<Site>("/sites", { method: "POST", body: { name } }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["sites"] });
      void qc.invalidateQueries({ queryKey: ["locations"] });
      onDone();
    },
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
      className="space-y-4"
    >
      {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
      <Field label={t("sites.name")} hint={t("sites.nameHint")}>
        <Input value={name} onChange={(e) => setName(e.target.value)} required maxLength={50} autoFocus />
      </Field>
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {t("common.create")}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function LocationForm({ loc, onDone }: { loc?: Location; onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [name, setName] = useState(loc?.name ?? "");
  const [description, setDescription] = useState(loc?.description ?? "");
  const sites = useSites().data ?? [];
  const [site, setSite] = useState("");
  const [kind, setKind] = useState<LocationKind>("bar");
  const save = useMutation({
    mutationFn: () =>
      loc
        ? api<Location>(`/locations/${loc.id}`, { method: "PATCH", body: { name, description } })
        : api<Location>("/locations", {
            method: "POST",
            body: { name, description, ...(site ? { site_id: Number(site), kind } : {}) },
          }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["locations"] });
      onDone();
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
      <Field label={t("locations.name")}>
        <Input value={name} onChange={(e) => setName(e.target.value)} required maxLength={64} autoFocus placeholder={t("locations.namePlaceholder")} />
      </Field>
      <Field label={t("locations.description")}>
        <Input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={255} />
      </Field>
      {!loc && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("sites.site")} hint={t("sites.placeHint")}>
            <Select value={site} onChange={(e) => setSite(e.target.value)}>
              <option value="">{t("sites.none")}</option>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </Field>
          {site && (
            <Field label={t("sites.kind")}>
              <Select value={kind} onChange={(e) => setKind(e.target.value as LocationKind)}>
                <option value="bar">{t("sites.kinds.bar")}</option>
                <option value="kitchen">{t("sites.kinds.kitchen")}</option>
              </Select>
            </Field>
          )}
        </div>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {loc ? t("common.save") : t("common.create")}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

export function LocationsPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const qc = useQueryClient();
  const manage = can("manage_sites"); // sites and places: admin only (owner, reply 147)
  const [showInactive, setShowInactive] = useState(false);
  const [editing, setEditing] = useState<Location | "new" | null>(null);
  const [newSite, setNewSite] = useState(false);
  const [confirm, setConfirm] = useState<Location | null>(null);
  const locs = useQuery({
    queryKey: ["locations", showInactive ? "all" : "active"],
    queryFn: () => api<Location[]>(`/locations?active=${showInactive ? "all" : "active"}`),
  });
  const toggle = useMutation({
    mutationFn: (l: Location) => api<Location>(`/locations/${l.id}`, { method: "PATCH", body: { is_active: !l.is_active } }),
    onSuccess: () => {
      setConfirm(null);
      void qc.invalidateQueries({ queryKey: ["locations"] });
    },
  });

  return (
    <>
      <PageHeader
        title={t("nav.locations")}
        actions={
          manage && (
            <>
              <Button variant="secondary" onClick={() => setEditing("new")}>
                {t("locations.new")}
              </Button>
              <Button onClick={() => setNewSite(true)}>{t("sites.new")}</Button>
            </>
          )
        }
      />
      <label className="mb-4 flex items-center gap-2 text-sm">
        <input type="checkbox" className="h-4 w-4" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
        {t("locations.showInactive")}
      </label>
      {toggle.error && (
        <div className="mb-4">
          <Alert>{errorMessage(toggle.error, t)}</Alert>
        </div>
      )}
      {locs.isLoading && <p className="text-sm text-zinc-500">{t("common.loading")}</p>}
      {locs.data?.length === 0 && (
        <Card>
          <p className="text-sm text-zinc-500">{t("locations.empty")}</p>
        </Card>
      )}
      {groups(locs.data ?? []).map(([siteName, list]) => (
        <section key={siteName ?? "-"} className="mb-5">
          <h2 className="mb-2 text-sm font-semibold text-zinc-800">{siteName ?? t("sites.other")}</h2>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {list.map((l) => (
          <Card key={l.id} className={l.is_active ? "" : "opacity-60"}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h3 className="truncate font-semibold">{l.name}</h3>
                {l.kind && <p className="text-xs text-zinc-500">{t(`sites.kinds.${l.kind}`)}</p>}
                {l.description && <p className="mt-0.5 text-sm text-zinc-500">{l.description}</p>}
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                {!l.is_active && <Badge>{t("common.inactive")}</Badge>}
                {l.has_active_inventory && <Badge tone="amber">{t("locations.counting")}</Badge>}
              </div>
            </div>
            <p className="mt-3 text-sm text-zinc-600">{t("locations.productCount", { count: l.product_count })}</p>
            {manage && (
              <div className="mt-4 flex gap-2">
                <Button variant="secondary" onClick={() => setEditing(l)}>
                  {t("common.edit")}
                </Button>
                <Button variant="ghost" disabled={toggle.isPending} onClick={() => (l.is_active && l.product_count > 0 ? setConfirm(l) : toggle.mutate(l))}>
                  {l.is_active ? t("common.deactivate") : t("common.activate")}
                </Button>
              </div>
            )}
          </Card>
        ))}
      </div>
        </section>
      ))}
      {newSite && (
        <Modal title={t("sites.new")} onClose={() => setNewSite(false)}>
          <SiteForm onDone={() => setNewSite(false)} />
        </Modal>
      )}
      {editing && (
        <Modal title={editing === "new" ? t("locations.new") : t("locations.edit")} onClose={() => setEditing(null)}>
          <LocationForm loc={editing === "new" ? undefined : editing} onDone={() => setEditing(null)} />
        </Modal>
      )}
      {confirm && (
        <Modal title={t("locations.deactivateTitle", { name: confirm.name })} onClose={() => setConfirm(null)}>
          <p className="text-sm text-zinc-700">{t("locations.deactivateWarning", { count: confirm.product_count })}</p>
          <div className="mt-5 flex gap-2">
            <Button variant="danger" disabled={toggle.isPending} onClick={() => toggle.mutate(confirm)}>
              {t("common.deactivate")}
            </Button>
            <Button variant="secondary" onClick={() => setConfirm(null)}>
              {t("common.cancel")}
            </Button>
          </div>
        </Modal>
      )}
    </>
  );
}

/** Places grouped by site (in the order the sites come), places outside the sites last. */
function groups(locs: Location[]): [string | null, Location[]][] {
  const out = new Map<string | null, Location[]>();
  const sorted = [...locs].sort((a, b) => (a.site_id ?? Infinity) - (b.site_id ?? Infinity) || (a.kind ?? "").localeCompare(b.kind ?? ""));
  for (const l of sorted) out.set(l.site_name, [...(out.get(l.site_name) ?? []), l]);
  return [...out.entries()];
}
