import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { Card, PageHeader } from "@/components/ui";
import { helpSections, visibleSections, type HelpSection } from "@/help/en";
import { images } from "@/help/images";
import { api } from "@/lib/api";
import type { Permission, Role } from "@/lib/types";
import { Segmented } from "./SitePage";

/**
 * Help (owner, agent-room replies 528, 532): the guide of one's own role, by permissions. The admin can switch to the
 * guide of another role ("Guide for"), with that role's permissions from the server (GET /auth/roles), so it shows
 * exactly what a staff member or a manager sees (reviewer, 533).
 */
const ROLES: Role[] = ["staff", "manager", "admin"];
const ROLE_NAME: Record<Role, string> = { staff: "Staff", manager: "Manager", admin: "Admin" };

export function HelpPage() {
  const { t } = useTranslation();
  const { user, can } = useAuth();
  const switcher = can("manage_users"); // the admin only (owner, reply 532)
  const [role, setRole] = useState<Role>(user?.role ?? "staff");
  const matrix = useQuery({ queryKey: ["auth-roles"], queryFn: () => api<Record<Role, Permission[]>>("/auth/roles"), enabled: switcher });
  const has = useMemo(() => {
    if (!switcher || role === user?.role) return can;
    const perms = matrix.data?.[role];
    return perms ? (p: Permission) => perms.includes(p) : null;
  }, [switcher, role, user?.role, can, matrix.data]);
  const sections = useMemo(() => (has ? visibleSections(helpSections(t), has) : []), [has, t]);
  useScrollToHash(sections.length > 0);

  return (
    <>
      <PageHeader title={t("nav.help")} />
      {switcher ? (
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <span className="text-sm text-zinc-600">Guide for</span>
          <Segmented label="Guide for" value={role} options={ROLES.map((r) => ({ value: r, label: ROLE_NAME[r] }))} onChange={setRole} />
        </div>
      ) : null}
      <p className="mb-4 text-sm text-zinc-600">
        {role === user?.role ? (
          <>
            You are signed in as <b>{ROLE_NAME[role]}</b>. This guide shows what your role can do.
          </>
        ) : (
          <>
            What a <b>{ROLE_NAME[role]}</b> sees and can do.
          </>
        )}
      </p>
      {matrix.isError && role !== user?.role ? <p className="text-sm text-red-700">The roles did not load. Reload the page.</p> : null}
      <Contents sections={sections} />
      <div className="space-y-6">
        {sections.map((s) => (
          <Section key={s.id} section={s} />
        ))}
      </div>
    </>
  );
}

/** React Router does not scroll to #anchor: once the guide is drawn, bring the section of /help#hours into view. */
function useScrollToHash(ready: boolean) {
  const { hash } = useLocation();
  useEffect(() => {
    if (!ready || !hash) return;
    document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView();
  }, [ready, hash]);
}

function Contents({ sections }: { sections: HelpSection[] }) {
  return (
    <Card className="mb-6">
      <h2 className="mb-2 text-sm font-medium uppercase tracking-wide text-zinc-400">Contents</h2>
      <ol className="text-sm sm:columns-2 [&>li]:mb-1">
        {sections.map((s, i) => (
          <li key={s.id}>
            <a href={`#${s.id}`} className="text-zinc-800 underline-offset-2 hover:underline">
              {i + 1}. {s.title}
            </a>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function Section({ section }: { section: HelpSection }) {
  return (
    <Card>
      <h2 id={section.id} className="mb-4 scroll-mt-20 text-lg font-semibold tracking-tight">
        {section.title}
      </h2>
      <div className="space-y-6">
        {section.items.map((item) => {
          const img = item.img ? images[item.img] : null;
          return (
            <div key={item.id} id={`${section.id}-${item.id}`} className="scroll-mt-20">
              <h3 className="mb-2 font-medium">{item.title}</h3>
              {item.steps ? (
                <ol className="list-decimal space-y-1 pl-5 text-sm text-zinc-800">
                  {item.steps.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ol>
              ) : null}
              {item.text?.map((p, i) => (
                <p key={i} className="mb-1 text-sm text-zinc-800">
                  {p}
                </p>
              ))}
              {item.note ? <p className="mt-2 rounded-lg bg-zinc-50 px-3 py-2 text-sm text-zinc-600">{item.note}</p> : null}
              {img ? (
                <img
                  src={img.src}
                  width={img.w}
                  height={img.h}
                  alt={img.alt}
                  loading="lazy"
                  className={`mt-3 h-auto rounded-lg border border-zinc-200 ${img.w < 600 ? "max-w-[min(100%,320px)]" : "max-w-full"}`}
                />
              ) : null}
            </div>
          );
        })}
      </div>
    </Card>
  );
}
