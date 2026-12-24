import type { UnitInfo } from "./units";

export type Role = "admin" | "manager" | "staff";

export type Permission =
  | "view"
  | "manage_catalog"
  | "manage_sites"
  | "post_receipt"
  | "post_write_off"
  | "manual_write_off"
  | "post_transfer"
  | "backdate"
  | "reverse_document"
  | "inventory_count"
  | "inventory_review"
  | "manage_users"
  | "manage_settings"
  | "shopping_fill"
  | "manage_shopping"
  | "hours_own"
  | "hours_team";

export interface User {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  permissions: Permission[];
}

export interface AppSettings {
  /** display currency; all money is stored in won */
  currency: "KRW" | "USD";
  currency_decimals: number;
  timezone: string;
  business_day_starts_at: string;
  blind_count: boolean;
  usage_diff_pct: number;
  usd_krw_rate: string | null;
  rate_mode: "auto" | "manual";
  rate_source: string | null;
  rate_date: string | null;
  rate_updated_at: string | null;
  rate_checked_at: string | null;
  rate_error: string | null;
}

export interface TokenOut {
  access_token: string;
  token_type: string;
  expires_in: number;
}

/** A place of a site: its bar or its kitchen. */
export type LocationKind = "bar" | "kitchen";

/** A venue (HQ, C2) with its own bar and kitchen; created by an admin only. */
export interface Site {
  id: number;
  name: string;
  is_active: boolean;
  places: { id: number; name: string; kind: LocationKind; is_active: boolean }[];
}

export interface Category {
  id: number;
  code: string | null;
  name: string;
  is_active: boolean;
}

/** A product's own minimum at one location, on top of its overall minimum. */
export interface LocationMin {
  location_id: number;
  min_stock_base: string;
}

export interface Location {
  id: number;
  name: string;
  description: string;
  is_active: boolean;
  site_id: number | null;
  site_name: string | null;
  /** the bar or the kitchen of the site; null: a place outside the sites */
  kind: LocationKind | null;
  product_count: number;
  has_active_inventory: boolean;
}

export interface Product {
  id: number;
  name: string;
  sku: string;
  category_id: number;
  category_code: string | null;
  category_name: string;
  unit: import("./units").Unit;
  base_unit: import("./units").BaseUnit;
  unit_size: string;
  purchase_price: string;
  price_updated_at: string | null;
  min_stock_base: string;
  barcode: string | null;
  full_weight_g: string | null;
  empty_weight_g: string | null;
  piece_weight_g?: string | null;
  /** the bar or the kitchen: never kept in the other one (owner, reply 238) */
  place_kind: LocationKind;
  is_active: boolean;
  total_qty_base: string;
  stock_value: string;
  is_low_stock: boolean;
  /** with site_id (a site's Products tab): stock and minimums of its bar / kitchen only */
  here_qty_base?: string | null;
  here_min_base?: string | null;
  here_low?: boolean | null;
  units_locked: boolean;
  /** usage over the requested period (used_days) */
  used_base?: string | null;
  count_loss_base?: string | null;
}

export interface ProductDetail extends Product {
  balances: { location_id: number; location_name: string; location_active: boolean; qty_base: string }[];
  location_mins: LocationMin[];
}

export interface Page<T> {
  items: T[];
  total: number;
}

export type DocType = "receipt" | "write_off" | "transfer" | "inventory_adjustment" | "reversal";
export type WriteOffReason = "spoilage" | "expired" | "breakage" | "staff_use" | "other" | "sales";
// "sales" is set only by POS sales imports, never offered in the write-off form.
export const WRITE_OFF_REASONS: WriteOffReason[] = ["spoilage", "expired", "breakage", "staff_use", "other"];

export interface DocLine {
  line_no: number;
  product_id: number;
  product_name: string;
  product_sku: string;
  unit: import("./units").Unit;
  base_unit: import("./units").BaseUnit;
  unit_size: string;
  location_from_id: number | null;
  location_from_name: string | null;
  location_to_id: number | null;
  location_to_name: string | null;
  qty_base: string;
  unit_price: string | null;
  unit_cost_base: string | null;
  amount: string;
  /** balance right after this line (posted documents) */
  balance_after_from: string | null;
  balance_after_to: string | null;
  min_stock_base: string;
}

export interface StockDocument {
  id: string;
  type: DocType;
  status: "draft" | "posted";
  doc_date: string;
  reason: WriteOffReason | null;
  supplier: string | null;
  invoice_no: string | null;
  comment: string;
  reversal_of: string | null;
  reversed_by: string | null;
  allow_negative: boolean;
  backdate_confirmed: boolean;
  created_by: number;
  /** POS documents: the report's author */
  created_by_name: string;
  /** the account that posted it */
  entered_by_name?: string;
  created_at: string;
  posted_at: string | null;
  inventory_id: number | null;
  /** compensation of a POS report corrected after an inventory */
  sales_import_id?: string | null;
  total_amount: string;
  lines: DocLine[];
}

export interface DocSummary {
  id: string;
  type: DocType;
  doc_date: string;
  reason: WriteOffReason | null;
  supplier: string | null;
  invoice_no: string | null;
  comment: string;
  reversal_of: string | null;
  reversed_by: string | null;
  created_by_name: string;
  posted_at: string | null;
  line_count: number;
  total_amount: string;
}

export interface Movement {
  id: number;
  document_id: string;
  doc_type: DocType;
  reason: WriteOffReason | null;
  doc_date: string;
  created_at: string;
  product_id: number;
  product_name: string;
  product_sku: string;
  unit: import("./units").Unit;
  base_unit: import("./units").BaseUnit;
  unit_size: string;
  location_id: number;
  location_name: string;
  delta_base: string;
  balance_after: string;
  min_stock_base: string;
  unit_cost_base: string;
  amount: string;
  user_name: string;
  comment: string;
}

export interface StockRow {
  product_id: number;
  product_name: string;
  product_sku: string;
  category_code: string | null;
  category_name: string;
  unit: import("./units").Unit;
  base_unit: import("./units").BaseUnit;
  unit_size: string;
  location_id: number;
  location_name: string;
  qty_base: string;
  value: string;
  min_stock_base: string;
  /** the product's total is at or below its minimum: shown red */
  is_low_stock: boolean;
  /** usage over the requested period (used_days) */
  used_base?: string | null;
  count_loss_base?: string | null;
}

export type InventoryStatus = "in_progress" | "completed" | "cancelled";

export interface InventoryLine {
  product_id: number;
  product_name: string;
  product_sku: string;
  category_code: string | null;
  category_name: string;
  unit: import("./units").Unit;
  base_unit: import("./units").BaseUnit;
  unit_size: string;
  piece_weight_g?: string | null;
  product_active: boolean;
  counted_base: string | null;
  counted_at: string | null;
  counted_by_name: string | null;
  version: number;
  expected_at_start_base: string | null;
  expected_base: string | null;
  diff_base: string | null;
  unit_cost_base: string | null;
  diff_cost: string | null;
  /** daily count: start + in - today's POS file (reply 201); null without a file for the day */
  expected_pos_base?: string | null;
  /** count reports (reply 221): why counted and expected differ */
  diff_reason?: string | null;
  diff_reason_by_name?: string | null;
  diff_reason_at?: string | null;
}

/** A completed count as a report (reply 222) */
export interface CountReport extends Inventory {
  diff_count: number;
  red_count: number;
  missing_reason: number;
}

export interface Inventory {
  id: number;
  location_id: number;
  location_name: string;
  status: InventoryStatus;
  comment: string;
  /** the evening count of a kitchen (replies 184-188) */
  business_date?: string | null;
  /** kitchen count: the POS file of its business day — none / draft / done (replies 201, 206) */
  pos_status?: "none" | "draft" | "done" | null;
  pos_day?: string | null;
  started_at: string;
  started_by_name: string;
  closed_at: string | null;
  closed_by_name: string | null;
  adjustment_document_id: string | null;
  line_count: number;
  counted_count: number;
  blind: boolean;
  surplus_cost: string | null;
  shortage_cost: string | null;
  net_cost: string | null;
  lines: InventoryLine[];
}

export interface LowStockItem extends UnitInfo {
  product_id: number;
  name: string;
  sku: string;
  total_qty_base: string;
  min_stock_base: string;
}

/** Low against the product's minimum at one location; total_qty_base is the stock there. */
export interface LowAtLocationItem extends LowStockItem {
  location_id: number;
  location_name: string;
}

/** Usage over usage_days: fact = what left the stock (POS, manual write-offs, count shortages); ideal = POS by norms. */
export interface FactUsageItem extends UnitInfo {
  product_id: number;
  name: string;
  sku: string;
  fact_base: string;
  ideal_base: string;
}

/** Stock of the place against its average fact usage over forecast_days closed days; days_left null = no usage. */
export interface RunOutItem extends UnitInfo {
  product_id: number;
  name: string;
  sku: string;
  total_qty_base: string;
  daily_base: string;
  days_left: number | null;
  /** at or below the product's minimum at this place */
  is_low: boolean;
  min_stock_base: string | null;
}

/** One bar or kitchen. */
export interface PlaceUsage {
  location_id: number;
  name: string;
  kind: LocationKind;
  top: FactUsageItem[];
  running_out: RunOutItem[];
}

/** Daily kitchen count compared with the POS file (replies 184-188). */
export interface DailyItem extends UnitInfo {
  product_id: number;
  name: string;
  sku: string;
  start_base: string | null;
  start_counted: boolean;
  in_base: string | null;
  end_base: string | null;
  fact_base: string | null;
  ideal_base: string | null;
  diff_base: string | null;
  red: boolean;
}

export type DailyPos = "none" | "draft" | "done";

export interface DailyReport {
  location_id: number;
  location_name: string;
  site_id: number;
  site_name: string;
  business_date: string;
  today: string;
  count_id: number | null;
  count_status: InventoryStatus | null;
  previous_count_id: number | null;
  pos_status: DailyPos;
  pos_import_id: string | null;
  yesterday_pos_missing: boolean;
  diff_pct: number;
  items: DailyItem[];
  red_count: number;
}

export interface DailyDay {
  business_date: string;
  count_status: InventoryStatus | null;
  pos_status: DailyPos;
  compared: number;
  red_count: number;
}

export interface MissingCount {
  site_id: number;
  site_name: string;
  location_id: number;
  business_date: string;
}

export interface SiteUsage {
  site_id: number;
  name: string;
  places: PlaceUsage[];
  /** products at or below their minimum at this site's bar or kitchen */
  low_count: number;
}

export interface LocationValue {
  location_id: number;
  name: string;
  value: string;
  product_count: number;
  is_active: boolean;
  site_id: number | null;
  site_name: string | null;
  kind: LocationKind | null;
}

export interface Dashboard {
  product_count: number;
  location_count: number;
  stock_value: string;
  in_stock_count: number;
  low_stock_count: number;
  negative_count: number;
  by_location: LocationValue[];
  low_stock: LowStockItem[];
  low_at_location_count: number;
  low_at_location: LowAtLocationItem[];
  usage_days: number;
  forecast_days: number;
  /** usage and forecast per bar and kitchen, grouped by site */
  sites: SiteUsage[];
  daily_missing: MissingCount[];
  counts_in_progress: number;
  recent_activity: DocSummary[];
  recent_inventories: Inventory[];
}

// ------------------------------------------------------------ POS sales imports
export type SalesImportStatus = "draft" | "posted" | "covered" | "ignored" | "voided";

export interface SalesImportSummary {
  id: string;
  sales_date: string; // YYYY-MM-DD, business day
  status: SalesImportStatus;
  file_name: string;
  total_qty: string;
  total_revenue: string | null;
  /** "which bar the report is from", chosen at upload */
  site_id: number;
  site_name: string;
  /** days written off at one location before the sites */
  location_id: number | null;
  location_name: string | null;
  write_off_id: string | null;
  uploaded_by_name: string;
  uploaded_at: string;
  closed_by_name: string | null;
  closed_at: string | null;
  warning_count: number;
  /** free text: who made the report */
  prepared_by: string | null;
  /** places left out when the report was written off (reply 288) */
  ignored_places: LocationKind[];
}

export interface UsagePart {
  pos_code: string;
  pos_name: string;
  sold_qty: string;
  per_unit_base: string;
  qty_base: string;
}

/** A product's usage at one place: used at the bar and at the kitchen = two items. */
export interface UsageItem extends UnitInfo {
  product_id: number;
  /** null: the site has no active place of this kind */
  location_id: number | null;
  location_name: string | null;
  location_kind: LocationKind | null;
  product_name: string;
  product_sku: string;
  is_active: boolean;
  qty_base: string;
  unit_cost_base: string;
  amount: string;
  balance_base: string | null;
  /** over all places (drafts): running out compares this to the minimum */
  total_base?: string | null;
  min_stock_base: string;
  /** not written off: this completed inventory counted it after the sales (drafts: will be skipped) */
  covered_inventory_id: number | null;
  covered_at: string | null;
  /** what the write-off holds for this product (written-off reports) */
  written_off_base: string | null;
  /** its place was ignored when the report was written off: not written off (reply 288) */
  ignored: boolean;
  parts: UsagePart[];
}

export interface PosLine {
  pos_item_id: number | null;
  code: string;
  name: string;
  qty: string;
  revenue: string | null;
}

export interface SalesWarning {
  code: "negative_qty" | "total_mismatch" | "file_date_far" | string;
  [k: string]: string;
}

export interface SalesImport extends SalesImportSummary {
  file_sha256: string;
  covered_inventory_id: number | null;
  warnings: SalesWarning[];
  items: UsageItem[];
  unmapped: PosLine[];
  /** items marked "skip": never written off */
  skipped: PosLine[];
  /** the site has no active bar / kitchen for some sold items */
  missing_places: LocationKind[];
  /** the places the usage is at: the ones "ignore" can choose */
  places: LocationKind[];
  line_count: number;
}

export interface SalesImportList {
  default_sales_date: string;
  items: SalesImportSummary[];
}

export interface PosComponent extends UnitInfo {
  product_id: number;
  product_name: string;
  product_sku: string;
  is_active: boolean;
  qty_base: string;
}

/** A line of a norm (reply 123): `amount` measures, or base units of the ingredient without a measure. */
export interface NormLine {
  product_id: number | null;
  premix_id: number | null;
  name: string;
  base_unit: import("./units").BaseUnit;
  unit: import("./units").Unit | null;
  unit_size: string | null;
  piece_weight_g: string | null;
  amount: string;
  measure_id: number | null;
  measure_name: string | null;
  measure_amount: string | null;
}

export type PosStation = "kitchen" | "bar" | "skip";

export interface PosItem {
  id: number;
  code: string;
  name: string;
  /** where it is written off: the bar or the kitchen of the report's site, or never (skip) */
  station: PosStation;
  /** recalculated from the lines: the result, never edited directly */
  components: PosComponent[];
  lines: NormLine[];
  updated_at: string;
}

export interface Measure {
  id: number;
  code: string;
  name: string;
  kind: "glass" | "measure";
  base_unit: import("./units").BaseUnit;
  amount: string | null;
  used_in: number;
  updated_at: string;
}

export interface Premix {
  id: number;
  code: string;
  name: string;
  parts: { product_id: number; product_name: string; weight: string }[];
  used_in: number;
  updated_at: string;
}

/** A recipe offered as the norm of a POS item without one, matched by name (reply 122). */
export interface RecipeOffer {
  pos_item_id: number;
  code: string;
  recipe: string;
  lines: NormLine[];
  components: PosComponent[];
}

export interface PendingDays {
  location_id: number;
  last_imported: string | null;
  days: string[];
  more: number;
}

/** GET /settings/backup-status: what the backup service last found (times in epoch seconds, sizes in bytes). */
export interface BackupStatus {
  available: boolean;
  stale: boolean;
  checked_at: number | null;
  healthy: boolean | null;
  problem: string | null;
  /** false on a machine without the off-site copy (the PC) */
  r2_configured: boolean | null;
  r2: {
    used_bytes: number | null;
    cap_bytes: number | null;
    warn_bytes: number | null;
    forecast_bytes: number | null;
    counted_at: number | null;
  } | null;
}
