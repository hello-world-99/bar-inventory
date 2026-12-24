import {
  ArrowLeftRight,
  BookOpen,
  ChefHat,
  GlassWater,
  KeyRound,
  ClipboardCheck,
  LayoutDashboard,
  LogOut,
  Menu,
  PackageMinus,
  PackagePlus,
  Receipt,
  Settings,
  ShoppingCart,
  Users,
  Warehouse,
  X,
  type LucideIcon,
  Clock,
  CircleHelp,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { ErrorBoundary } from "./ErrorBoundary";
import { useSites } from "./pickers";
import { useAuth } from "@/auth/AuthContext";
import { loadQueue } from "@/lib/countQueue";
import { openDialog } from "@/lib/dialogs";
import type { Permission } from "@/lib/types";
import { ChangePasswordDialog } from "./ChangePassword";
import { Modal } from "./Modal";
import { Button, cn } from "./ui";

interface NavItem {
  to: string;
  key: string;
  icon: LucideIcon;
  perm?: Permission | Permission[]; // any of them
}

const sections: { key: string; items: NavItem[]; bare?: boolean }[] = [
  {
    key: "",
    items: [
      { to: "/", key: "dashboard", icon: LayoutDashboard },
    ],
  },
  {
    // counts and the POS (Excel) reports they are compared with, one group (owner, reply 209); addresses unchanged
    key: "stocktake",
    items: [
      { to: "/sales", key: "sales", icon: Receipt }, // upload the Excel first, then count: Expected comes from it
      { to: "/inventory", key: "inventory", icon: ClipboardCheck },
      { to: "/write-offs", key: "countReports", icon: PackageMinus }, // was Write-offs (reply 221); everyone (234)
    ],
  },
  {
    key: "operations",
    items: [
      { to: "/shopping", key: "shopping", icon: ShoppingCart, perm: "shopping_fill" }, // daily shopping checklist (reply 355)
      { to: "/deliveries", key: "receipts", icon: PackagePlus },
      { to: "/transfers", key: "transfers", icon: ArrowLeftRight },
      { to: "/journal", key: "journal", icon: BookOpen },
    ],
  },
  {
    // work hours in a group of their own (owner, reply 519: "перемести часы в отдельный раздел"; 501: "раздел у персонала")
    key: "staff",
    items: [
      { to: "/hours", key: "hours", icon: Clock, perm: ["hours_own", "hours_team"] }, // work hours (owner, replies 501, 507)
    ],
  },
  {
    key: "catalog",
    items: [
      { to: "/locations", key: "locations", icon: Warehouse },
      { to: "/pos-items", key: "posItems", icon: ChefHat },
      { to: "/bar-measures", key: "barMeasures", icon: GlassWater },
    ],
  },
  {
    key: "admin",
    items: [
      { to: "/users", key: "users", icon: Users, perm: "manage_users" },
      { to: "/settings", key: "settings", icon: Settings, perm: "manage_settings" },
    ],
  },
  {
    // the guide of one's own role (owner, replies 528, 532); last, for everyone
    key: "help",
    bare: true, // no heading of its own
    items: [{ to: "/help", key: "help", icon: CircleHelp }],
  },
];

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useTranslation();
  const { user, can, logout } = useAuth();
  const [unsent, setUnsent] = useState(0);
  const [changing, setChanging] = useState(false);
  const here = useLocation();
  const sites = useSites().data ?? []; // active sites; a new one shows up as soon as it is saved (cache "sites")
  const siteParam = here.pathname.match(/^\/stock\/(\d+)/)?.[1] ?? null;
  const signOut = () => {
    const n = user ? loadQueue(user.id).length : 0;
    if (n > 0) setUnsent(n);
    else void logout();
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-16 items-center px-5 text-base font-semibold tracking-tight">{t("app.name")}</div>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4">
        {sections.map((s) => {
          const items = s.items.filter((i) => !i.perm || [i.perm].flat().some((p) => can(p)));
          if (!items.length) return null;
          return (
            <div key={s.key || "main"}>
              {s.key && !s.bare && <div className="px-2 pb-1 text-xs font-medium uppercase tracking-wide text-zinc-400">{t(`nav.${s.key}`)}</div>}
              {items.map((i) => (
                <NavLink
                  key={i.to}
                  to={i.to}
                  end={i.to === "/"}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "flex min-h-10 items-center gap-3 rounded-lg px-2 text-sm",
                      isActive ? "bg-zinc-900 text-white" : "text-zinc-700 hover:bg-zinc-100",
                    )
                  }
                >
                  <i.icon className="h-4 w-4 shrink-0" aria-hidden />
                  {t(`nav.${i.key}`)}
                </NavLink>
              ))}
              {/* "Stock": one entry per active site with its Stock and Products, after Dashboard (owner, replies 171-175) */}
              {!s.key && sites.length > 0 && (
                <div className="pt-5">
                  <div className="px-2 pb-1 text-xs font-medium uppercase tracking-wide text-zinc-400">{t("nav.storage")}</div>
                  {sites.map((site) => (
                    <NavLink
                      key={site.id}
                      to={`/stock/${site.id}`}
                      onClick={onNavigate}
                      className={cn(
                        "flex min-h-10 items-center gap-3 rounded-lg px-2 text-sm",
                        siteParam === String(site.id) ? "bg-zinc-900 text-white" : "text-zinc-700 hover:bg-zinc-100",
                      )}
                    >
                      <Warehouse className="h-4 w-4 shrink-0" aria-hidden />
                      {site.name}
                    </NavLink>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </nav>
      <div className="border-t border-zinc-200 p-3">
        <div className="px-2 pb-2">
          <div className="truncate text-sm font-medium">{user?.full_name || user?.username}</div>
          <div className="text-xs text-zinc-500">{user && t(`role.${user.role}`)}</div>
        </div>
        <button
          type="button"
          onClick={() => setChanging(true)}
          className="flex min-h-10 w-full items-center gap-3 rounded-lg px-2 text-sm text-zinc-700 hover:bg-zinc-100"
        >
          <KeyRound className="h-4 w-4" aria-hidden />
          {t("auth.changePassword")}
        </button>
        <button
          type="button"
          onClick={signOut}
          className="flex min-h-10 w-full items-center gap-3 rounded-lg px-2 text-sm text-zinc-700 hover:bg-zinc-100"
        >
          <LogOut className="h-4 w-4" aria-hidden />
          {t("auth.signOut")}
        </button>
      </div>
      {changing && <ChangePasswordDialog onClose={() => setChanging(false)} />}
      {unsent > 0 && (
        <Modal title={t("auth.unsentTitle")} onClose={() => setUnsent(0)}>
          <p className="text-sm">{t("auth.unsentExplain", { count: unsent })}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setUnsent(0)}>
              {t("auth.stayIn")}
            </Button>
            <Button variant="danger" onClick={() => void logout()}>
              {t("auth.signOutAnyway")}
            </Button>
          </div>
        </Modal>
      )}
    </div>
  );
}

export function Layout() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const location = useLocation();

  useEffect(() => setOpen(false), [location.pathname]);

  // the phone menu is a dialog like the others: Escape closes it (the top one only), the page under it does not scroll
  useEffect(() => (open ? openDialog(() => () => setOpen(false)) : undefined), [open]);

  return (
    <div className="min-h-screen lg:flex">
      <aside className="hidden w-64 shrink-0 border-r border-zinc-200 bg-white lg:fixed lg:inset-y-0 lg:block">
        <Sidebar />
      </aside>

      <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-zinc-200 bg-white px-4 lg:hidden">
        <button type="button" aria-label="Open menu" onClick={() => setOpen(true)} className="-ml-2 rounded-lg p-2 hover:bg-zinc-100">
          <Menu className="h-5 w-5" />
        </button>
        <span className="font-semibold">{t("app.name")}</span>
      </header>

      {open && (
        <div className="fixed inset-0 z-30 lg:hidden" role="dialog" aria-modal="true">
          <div className="absolute inset-0 bg-zinc-900/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 max-w-[85vw] bg-white shadow-xl">
            <button
              type="button"
              aria-label="Close menu"
              onClick={() => setOpen(false)}
              className="absolute right-3 top-3 rounded-lg p-2 hover:bg-zinc-100"
            >
              <X className="h-5 w-5" />
            </button>
            <Sidebar onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}

      <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:ml-64 lg:px-8">
        {/* a page that breaks leaves the menu working (reply 385) */}
        <ErrorBoundary resetKey={location.pathname}>
          <Outlet />
        </ErrorBoundary>
      </main>
    </div>
  );
}
