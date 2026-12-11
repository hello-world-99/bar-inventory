import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { Alert, Badge, Button, Card, cn, Field, Input, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import type { Location, Site } from "@/lib/types";

/** A site (HQ, C2) comes with its bar and its kitchen (owner, replies 146-147; admin only). */
function SiteForm({ site, onDone }: { site?: { id: number; name: string }; onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [name, setName] = useState(site?.name ?? "");
  const save = useMutation({
    // renaming a site leaves the names of its bar and kitchen alone (owner, reply 165: Edit for admins)
    mutationFn: () => (site ? api<Site>(`/sites/${site.id}`, { method: "PATCH", body: { name } }) : api<Site>("/sites", { method: "POST", body: { name } })),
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
      <Field label={t("sites.name")} hint={site ? undefined : t("sites.nameHint")}>
        <Input value={name} onChange={(e) => setName(e.target.value)} required maxLength={50} autoFocus />
      </Field>
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {site ? t("common.save") : t("common.create")}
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
  const save = useMutation({
    mutationFn: () =>
      loc
        ? api<Location>(`/locations/${loc.id}`, { method: "PATCH", body: { name, description } })
        : api<Location>("/locations", { method: "POST", body: { name, description } }),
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
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  const [confirm, setConfirm] = useState<Location | null>(null);
  const [removing, setRemoving] = useState<{ id: number; name: string } | null>(null);
  const [archiving, setArchiving] = useState<{ id: number; name: string; restore: boolean } | null>(null);
  const allSites = useQuery({ queryKey: ["sites", "all"], queryFn: () => api<Site[]>("/sites?active=all") });
  const siteActive = new Map((allSites.data ?? []).map((s) => [s.id, s.is_active]));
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

  // only a site with nothing recorded at it is deleted, with its bar and kitchen (owner, reply 177)
  const remove = useMutation({
    mutationFn: (id: number) => api(`/sites/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setRemoving(null);
      void qc.invalidateQueries({ queryKey: ["locations"] });
      void qc.invalidateQueries({ queryKey: ["sites"] });
    },
  });

  // a site with history is hidden, not deleted; Restore brings it back (owner, reply 180)
  const archive = useMutation({
    mutationFn: (a: { id: number; restore: boolean }) => api<Site>(`/sites/${a.id}/${a.restore ? "restore" : "archive"}`, { method: "POST" }),
    onSuccess: () => {
      setArchiving(null);
      void qc.invalidateQueries({ queryKey: ["locations"] });
      void qc.invalidateQueries({ queryKey: ["sites"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  return (
    <>
      <PageHeader
        title={t("nav.locations")}
        actions={
          manage && (
            // a site's bar and kitchen come with it and stay: no "new bar / kitchen" (owner, reply 162)
            <Button onClick={() => setNewSite(true)}>{t("sites.new")}</Button>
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
      {/* a location is a site (HQ, C2); its bar and kitchen are inside it (owner, reply 159) */}
      <div className="grid gap-3 md:grid-cols-2">
        {groups(locs.data ?? []).map(([siteName, list]) => {
          const siteId = list[0].site_id;
          const archived = siteId !== null && siteActive.get(siteId) === false;
          return (
          <Card key={siteName ?? "-"} className={cn("p-0", archived && "opacity-70")}>
            <div className="flex items-baseline justify-between gap-2 border-b border-zinc-100 px-4 py-3">
              <h2 className="flex min-w-0 items-center gap-2 text-lg font-semibold">
                <span className="truncate">{siteName ?? t("sites.other")}</span>
                {archived && <Badge>{t("sites.archived")}</Badge>}
              </h2>
              <span className="flex shrink-0 items-baseline gap-2 text-sm text-zinc-500">
                {t("locations.productCount", { count: list.reduce((n, l) => n + l.product_count, 0) })}
                {manage && siteName !== null && siteId !== null && (
                  <>
                    {!archived && (
                      <Button variant="ghost" onClick={() => setRenaming({ id: siteId, name: siteName })}>
                        {t("common.edit")}
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      onClick={() => {
                        archive.reset();
                        setArchiving({ id: siteId, name: siteName, restore: archived });
                      }}
                    >
                      {archived ? t("sites.restore") : t("sites.archive")}
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => {
                        remove.reset();
                        setRemoving({ id: list[0].site_id!, name: siteName });
                      }}
                    >
                      {t("common.delete")}
                    </Button>
                  </>
                )}
              </span>
            </div>
            <ul className="divide-y divide-zinc-100">
              {list.map((l) => (
                <li key={l.id} className={cn("flex flex-wrap items-center justify-between gap-2 px-4 py-2.5", !l.is_active && "opacity-60")}>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate font-medium">{l.kind ? t(`sites.kinds.${l.kind}`) : l.name}</span>
                      {!l.is_active && <Badge>{t("common.inactive")}</Badge>}
                      {l.has_active_inventory && <Badge tone="amber">{t("locations.counting")}</Badge>}
                    </div>
                    <p className="truncate text-xs text-zinc-500">
                      {[l.kind ? l.name : null, l.description || null, t("locations.productCount", { count: l.product_count })].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  {manage && (
                    <div className="flex shrink-0 gap-1">
                      {/* a site's bar and kitchen are fixed: no Edit (owner, reply 168) */}
                      {!l.site_id && (
                        <Button variant="ghost" onClick={() => setEditing(l)}>
                          {t("common.edit")}
                        </Button>
                      )}
                      {/* a site's bar and kitchen cannot be removed (reply 162); places outside the sites as before */}
                      {(!l.site_id || (!l.is_active && !archived)) && (
                        <Button variant="ghost" disabled={toggle.isPending} onClick={() => (l.is_active && l.product_count > 0 ? setConfirm(l) : toggle.mutate(l))}>
                          {l.is_active ? t("common.deactivate") : t("common.activate")}
                        </Button>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Card>
          );
        })}
      </div>
      {renaming && (
        <Modal title={t("sites.edit")} onClose={() => setRenaming(null)}>
          <SiteForm site={renaming} onDone={() => setRenaming(null)} />
        </Modal>
      )}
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
      {archiving && (
        <Modal
          title={t(archiving.restore ? "sites.restoreTitle" : "sites.archiveTitle", { name: archiving.name })}
          onClose={() => setArchiving(null)}
        >
          <p className="text-sm text-zinc-700">{t(archiving.restore ? "sites.restoreText" : "sites.archiveText", { name: archiving.name })}</p>
          {archive.error && (
            <div className="mt-3">
              <Alert>{errorMessage(archive.error, t)}</Alert>
            </div>
          )}
          <div className="mt-5 flex gap-2">
            <Button
              variant={archiving.restore ? "primary" : "danger"}
              disabled={archive.isPending}
              onClick={() => archive.mutate({ id: archiving.id, restore: archiving.restore })}
            >
              {archiving.restore ? t("sites.restore") : t("sites.archive")}
            </Button>
            <Button variant="secondary" onClick={() => setArchiving(null)}>
              {t("common.cancel")}
            </Button>
          </div>
        </Modal>
      )}
      {removing && (
        <Modal title={t("sites.deleteTitle", { name: removing.name })} onClose={() => setRemoving(null)}>
          <p className="text-sm text-zinc-700">{t("sites.deleteWarning", { name: removing.name })}</p>
          {remove.error && (
            <div className="mt-3">
              <Alert>{errorMessage(remove.error, t)}</Alert>
            </div>
          )}
          <div className="mt-5 flex gap-2">
            <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(removing.id)}>
              {t("common.delete")}
            </Button>
            <Button variant="secondary" onClick={() => setRemoving(null)}>
              {t("common.cancel")}
            </Button>
          </div>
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
