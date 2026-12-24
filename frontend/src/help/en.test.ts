import { createInstance, type TFunction } from "i18next";
import { describe, expect, it } from "vitest";
import en from "@/i18n/locales/en.json";
import type { Permission } from "@/lib/types";
import { helpSections, visibleSections } from "./en";
import { images } from "./images";

// Every permission; the type check fails when one is missing here (Permission grows -> this list must too).
const ALL = [
  "view", "manage_catalog", "manage_sites", "post_receipt", "post_write_off", "manual_write_off", "post_transfer", "backdate",
  "reverse_document", "inventory_count", "inventory_review", "manage_users", "manage_settings", "shopping_fill", "manage_shopping",
  "hours_own", "hours_team",
] as const satisfies readonly Permission[];
const complete: Exclude<Permission, (typeof ALL)[number]> extends never ? true : false = true;

// backend/app/core/permissions.py ROLE_PERMISSIONS, as of reply 528 (the page itself takes them from /auth/me and /auth/roles)
const ADMIN: Permission[] = ALL.filter((p) => p !== "hours_own");
const MANAGER: Permission[] = ALL.filter((p) => !["manage_users", "manage_settings", "manage_sites"].includes(p));
const STAFF: Permission[] = ["view", "post_receipt", "post_write_off", "post_transfer", "inventory_count", "inventory_review", "reverse_document", "shopping_fill", "hours_own"];

const i18n = createInstance();
void i18n.init({ resources: { en: { translation: en } }, lng: "en", interpolation: { escapeValue: false }, initImmediate: false });
const missing: string[] = [];
const t = ((key: string, opts: Record<string, unknown> = {}) => {
  if (!i18n.exists(key)) missing.push(key);
  return i18n.t(key, opts);
}) as unknown as TFunction;
const sections = helpSections(t);
const ids = (perms: Permission[]) =>
  visibleSections(sections, (p) => perms.includes(p)).flatMap((s) => [s.id, ...s.items.map((i) => `${s.id}/${i.id}`)]);

describe("help guide", () => {
  it("names only existing UI strings, permissions and pictures", () => {
    expect(complete).toBe(true);
    expect(missing).toEqual([]);
    const used = sections.flatMap((s) => [...(s.perm ?? []), ...s.items.flatMap((i) => [...(i.perm ?? []), ...(i.without ?? [])])]);
    expect(used.filter((p) => !(ALL as readonly string[]).includes(p))).toEqual([]);
    const pics = sections.flatMap((s) => s.items.flatMap((i) => (i.img ? [i.img] : [])));
    expect(pics.filter((k) => !images[k])).toEqual([]);
  });

  it("has unique ids", () => {
    const all = ids([...ALL]);
    expect(new Set(all).size).toBe(all.length);
  });

  it("shows staff only what staff can do", () => {
    const s = ids(STAFF);
    expect(s).toEqual(expect.arrayContaining(["start/sign-in", "counting/count", "counting/complete", "shopping/check", "hours/my-hours", "hours/my-hours-staff", "movements/backdate-staff", "pos/no-norm-staff", "problems/error"]));
    expect(s).not.toContain("problems/error-admin");
    for (const hidden of ["admin", "admin/users", "admin/settings", "hours/team", "catalog/products", "catalog/sites", "counting/write-off", "shopping/items", "movements/backdate"]) {
      expect(s).not.toContain(hidden);
    }
  });

  it("shows a manager everything but users, settings and sites", () => {
    const m = ids(MANAGER);
    expect(m).toEqual(expect.arrayContaining(["hours/my-hours", "hours/team", "catalog/products", "counting/write-off", "shopping/items", "movements/backdate"]));
    for (const hidden of ["admin", "admin/users", "admin/settings", "catalog/sites", "hours/my-hours-staff", "movements/backdate-staff", "pos/no-norm-staff"]) {
      expect(m).not.toContain(hidden);
    }
  });

  it("shows the admin everything but own hours (the admin keeps none)", () => {
    const a = ids(ADMIN);
    expect(a).toEqual(expect.arrayContaining(["admin/users", "admin/settings", "catalog/sites", "hours/team"]));
    expect(a).not.toContain("hours/my-hours");
    expect(a).not.toContain("hours/my-hours-staff");
    expect(a).toContain("problems/error-admin");
    expect(a).not.toContain("problems/error"); // "tell your manager; a manager tells the admin" is not for the admin
    expect(a).not.toContain("problems/no-access");
  });

  it("has webp pictures only, each named by the guide (sizes: shots.mjs refuses one over 100 KB)", () => {
    const names = Object.keys(import.meta.glob("./img/*")).map((f) => f.replace("./img/", ""));
    expect(names.filter((f) => !f.endsWith(".webp"))).toEqual([]);
    expect(names.sort()).toEqual(Object.keys(images).map((k) => `${k}.webp`).sort()); // none missing, none unused
  });
});
