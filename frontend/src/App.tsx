import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import type { Permission } from "./lib/types";
import { DashboardPage } from "./pages/DashboardPage";
import { HelpPage } from "./pages/HelpPage";
import { DocumentsPage } from "./pages/documents/DocumentsPage";
import { CountReportPage, CountReportsPage } from "./pages/inventory/CountReports";
import { InventoryCountPage } from "./pages/inventory/InventoryCountPage";
import { InventoryListPage } from "./pages/inventory/InventoryListPage";
import { JournalPage } from "./pages/JournalPage";
import { LocationsPage } from "./pages/LocationsPage";
import { LoginPage } from "./pages/LoginPage";
import { BarMeasuresPage } from "./pages/sales/BarMeasuresPage";
import { PosItemsPage } from "./pages/sales/PosItemsPage";
import { SalesPage } from "./pages/sales/SalesPage";
import { SalesReportPage } from "./pages/sales/SalesReportPage";
import { SettingsPage } from "./pages/SettingsPage";
import { HoursPage } from "./pages/hours/HoursPage";
import { ShoppingPage } from "./pages/shopping/ShoppingPage";
import { SitePage, ToFirstSite } from "./pages/SitePage";
import { UsersPage } from "./pages/UsersPage";

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const { t } = useTranslation();
  const location = useLocation();
  if (loading) return <div className="grid min-h-screen place-items-center text-sm text-zinc-500">{t("common.loading")}</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

function RequirePerm({ perm, children }: { perm: Permission | Permission[]; children: ReactNode }) {
  const { can } = useAuth();
  return [perm].flat().some((p) => can(p)) ? <>{children}</> : <Navigate to="/" replace />;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<DashboardPage />} />
        {/* Stock and Products live inside each site (owner, replies 171-175); the old URLs open the first site */}
        <Route path="stock" element={<ToFirstSite tab="stock" />} />
        <Route path="stock/:siteId" element={<SitePage />} />
        {/* "Receipts" was renamed "Deliveries" (owner, reply 115); the API keeps /receipts */}
        <Route path="deliveries" element={<DocumentsPage key="receipt" type="receipt" />} />
        <Route path="receipts" element={<Navigate to="/deliveries" replace />} />
        <Route
          path="write-offs"
          element={<CountReportsPage />}
        />
        {/* "Write-offs" is "Count reports" now, the write-offs a tab of it (owner, replies 221/231) */}
        <Route
          path="write-offs/:id"
          element={<CountReportPage />}
        />
        <Route path="transfers" element={<DocumentsPage key="transfer" type="transfer" />} />
        <Route path="inventory" element={<InventoryListPage />} />
        <Route path="inventory/:id" element={<InventoryCountPage />} />
        <Route path="sales" element={<SalesPage />} />
        <Route path="sales/:id" element={<SalesReportPage />} />
        <Route path="pos-items" element={<PosItemsPage />} />
        <Route path="bar-measures" element={<BarMeasuresPage />} />
        <Route path="journal" element={<JournalPage />} />
        <Route
          path="shopping"
          element={
            <RequirePerm perm="shopping_fill">
              <ShoppingPage />
            </RequirePerm>
          }
        />
        <Route
          path="hours"
          element={
            <RequirePerm perm={["hours_own", "hours_team"]}>
              <HoursPage />
            </RequirePerm>
          }
        />
        <Route path="products" element={<ToFirstSite tab="products" />} />
        <Route path="locations" element={<LocationsPage />} />
        <Route
          path="users"
          element={
            <RequirePerm perm="manage_users">
              <UsersPage />
            </RequirePerm>
          }
        />
        <Route
          path="settings"
          element={
            <RequirePerm perm="manage_settings">
              <SettingsPage />
            </RequirePerm>
          }
        />
        <Route path="help" element={<HelpPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
