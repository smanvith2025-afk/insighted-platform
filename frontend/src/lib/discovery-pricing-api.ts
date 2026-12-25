/**
 * Typed client for Phase 4 Discovery, Open-World Search, Pricing Intelligence,
 * EMI / Semester Budget Planner, Watchlist, Price Alerts & Notification Inbox APIs.
 */

import { API_BASE_URL } from "@/lib/api";
import { ApiError, getAccessToken } from "@/lib/auth-api";

export interface Envelope<T> {
  data: T;
  meta: {
    request_id?: string | null;
    currency?: string;
    generated_at?: string;
    page?: number;
    page_size?: number;
    total?: number;
    total_pages?: number;
    cache_status?: string;
    notices?: string[];
    [key: string]: unknown;
  };
}

async function requestJson<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    auth?: boolean;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (options.auth) {
    const token = getAccessToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    credentials: "include",
    cache: "no-store",
  });
  if (res.status === 204) {
    return undefined as T;
  }
  const payload = await res.json().catch(() => null);
  if (!res.ok) {
    const p = payload as { title?: string; detail?: string; errors?: Array<{ field: string; code: string; message: string }> } | null;
    throw new ApiError({
      status: res.status,
      title: p?.title ?? `HTTP ${res.status}`,
      detail: p?.detail ?? `Request failed with status ${res.status}`,
      errors: p?.errors,
    });
  }
  return payload as T;
}

// ---------------------------------------------------------------------------
// Catalog & Discovery Types
// ---------------------------------------------------------------------------

export interface ProductCategory {
  id: string;
  parent_id: string | null;
  slug: string;
  name: string;
  spec_schema_json: Record<string, unknown>;
  product_count: number;
}

export interface ProductBrand {
  id: string;
  name: string;
  slug: string | null;
  official_url: string | null;
  support_url: string | null;
}

export interface VariantSpec {
  attr_key: string;
  value_numeric: string | null;
  unit: string | null;
  value_text: string | null;
  value_bool: boolean | null;
  is_verified: boolean;
  source_type: string | null;
}

export interface ProductVariant {
  id: string;
  product_id: string;
  sku_fingerprint: string;
  variant_label: string;
  differentiators: Record<string, unknown>;
  mpn_or_isbn: string | null;
  gtin: string | null;
  model_number: string | null;
  region_code: string;
  is_demo_seed: boolean;
  specifications: VariantSpec[];
}

export interface ProductSearchCard {
  id: string;
  slug: string;
  title: string;
  description: string | null;
  category_slug: string;
  category_name: string;
  brand_name: string | null;
  variant_count: number;
  default_variant_id: string | null;
  is_demo_seed: boolean;
  relevance_score: number | null;
}

export interface ParsedFilterEcho {
  raw_query: string;
  search_text: string;
  category_hint: string | null;
  min_price_hint_inr: string | null;
  max_price_hint_inr: string | null;
  exam_allowed_hint: boolean | null;
  notes: string[];
}

export interface ProductSearchResponse {
  items: ProductSearchCard[];
  parsed_filters: ParsedFilterEcho;
  facets: Record<string, Array<Record<string, unknown>>>;
  data_notices: string[];
}

export interface ProductDetail {
  id: string;
  slug: string;
  title: string;
  description: string | null;
  is_active: boolean;
  is_demo_seed: boolean;
  created_at: string;
  category: ProductCategory;
  brand: ProductBrand | null;
  variants: ProductVariant[];
  available_differentiators: Record<string, string[]>;
  data_notices: string[];
}

export interface OpenWorldDiscoveryCard {
  product_id: string;
  variant_id: string;
  slug?: string | null;
  title: string;
  brand: string | null;
  model_number: string | null;
  is_demo_seed: boolean;
  price_inr: string | null;
  price_state: string;
  price_notice?: string | null;
  shipping_unknown?: boolean;
  source_url?: string | null;
  evidence_type?: string | null;
  specifications?: Record<string, unknown>;
}

export interface OpenWorldSearchResult {
  job_id: string;
  status: string;
  cache_hit: boolean;
  coverage_assessment: {
    needs_external_discovery?: boolean;
    exact_identity_found?: boolean;
    reason?: string;
    [key: string]: unknown;
  };
  local_matches: OpenWorldDiscoveryCard[];
  initial_verified_discoveries: OpenWorldDiscoveryCard[];
  sources_attempted?: Array<{
    source_key: string;
    status: string;
    candidates_found?: number;
    error?: string | null;
  }>;
  notices?: string[];
}

// ---------------------------------------------------------------------------
// Pricing, Comparison & History Types
// ---------------------------------------------------------------------------

export interface OfferSeller {
  id: string;
  name: string;
  domain: string | null;
  seller_type: string;
  reliability_score: string | null;
}

export interface OfferDTO {
  id: string;
  variant_id: string;
  seller: OfferSeller;
  current_price_inr: string;
  native_price: string | null;
  native_currency: string | null;
  mrp_inr: string | null;
  discount_amount_inr: string | null;
  discount_pct: string | null;
  shipping_charge_inr: string | null;
  shipping_unknown: boolean;
  platform_fee_inr: string;
  other_charges_inr: string;
  tax_status: "inclusive" | "exclusive" | "unknown";
  base_known_cost_inr: string;
  comparable_total_inr: string | null;
  item_condition: "new" | "refurbished" | "used";
  availability: string;
  stock_quantity: number | null;
  price_state: string;
  freshness_tier: string;
  anomaly_flagged: boolean;
  source_type: string;
  seller_url: string;
  confirmation_count: number;
  last_verified_at: string;
  expires_at: string | null;
}

export interface WinnerExplanation {
  winner_category: "cheapest" | "best_value" | "most_reliable" | "within_budget";
  offer_id: string;
  seller_id: string;
  seller_name: string;
  comparable_total_inr: string | null;
  base_known_cost_inr: string;
  tax_status: "inclusive" | "exclusive" | "unknown";
  shipping_unknown: boolean;
  evidence_coverage_pct: number;
  score_int: number | null;
  best_value_score: string | null;
  reliability_score: string | null;
  reliability_evidence_basis: string | null;
  budget_cap_inr: string | null;
  budget_headroom_inr: string | null;
  limitations: string[];
  summary: string;
}

export interface ComparisonWinner {
  offer: OfferDTO;
  best_value_score: string | null;
  score_int: number | null;
  evidence_coverage_pct: number;
  ineligible_reason: string | null;
  explanation: WinnerExplanation;
}

export interface ComparisonResponse {
  variant_id: string;
  winners: {
    cheapest: ComparisonWinner | null;
    best_value: ComparisonWinner | null;
    most_reliable: ComparisonWinner | null;
    within_budget: ComparisonWinner | null;
  };
  lowest_base_price_unconfirmed_shipping: OfferDTO | null;
  ineligible_reasons: Record<string, string>;
  active_new_offers: OfferDTO[];
  refurbished_and_used: OfferDTO[];
  stale_offers: OfferDTO[];
  excluded_anomaly_offers: OfferDTO[];
  weights_used: Record<string, string>;
  notices: string[];
}

export interface PricePoint {
  id: string;
  observed_at: string;
  record_kind: "observation" | "correction" | "retraction";
  effective_status: "active" | "corrected" | "retracted" | "retraction";
  amount_inr: string;
  shipping_charge_inr: string | null;
  other_charges_inr: string;
  tax_status: "inclusive" | "exclusive" | "unknown";
  availability: string;
  price_state: string;
  freshness_tier: string;
  source_type: string;
  gap_after: boolean;
}

export interface PriceHistoryResponse {
  variant_id: string;
  range: "30d" | "90d" | "180d" | "all";
  condition: "new" | "refurbished" | "used";
  series: PricePoint[];
  summary: {
    observation_count: number;
    distinct_days: number;
    first_observed_at: string | null;
    last_observed_at: string | null;
    min_observed_inr: string | null;
    max_observed_inr: string | null;
    median_observed_inr: string | null;
    trend_direction: "falling" | "rising" | "stable" | null;
    price_percentile: number | null;
    insufficient_data_reason: string | null;
  };
  has_sufficient_data: boolean;
  downsampled: boolean;
  gap_notice: string | null;
  notices: string[];
}

export interface CommunityOfferReportPayload {
  variant_id: string;
  seller_name: string;
  seller_url: string;
  observed_price_inr: string;
  mrp_inr?: string;
  shipping_charge_inr?: string;
  tax_status: "inclusive" | "exclusive" | "unknown";
  item_condition: "new" | "refurbished" | "used";
  availability: "in_stock" | "limited_stock" | "out_of_stock" | "preorder";
  note?: string;
}

// ---------------------------------------------------------------------------
// Budget, EMI, Watchlist, Alerts & Notifications Types
// ---------------------------------------------------------------------------

export interface EmiMonthRow {
  month: number;
  opening_balance_inr: string;
  payment_inr: string;
  principal_inr: string;
  interest_inr: string;
  closing_balance_inr: string;
}

export interface EmiCalculationResponse {
  emi_mode: "zero_interest" | "standard_reducing_balance";
  item_price_inr: string;
  down_payment_inr: string;
  financed_principal_inr: string;
  annual_rate_pct: string;
  tenure_months: number;
  monthly_emi_inr: string;
  total_interest_inr: string;
  processing_fee_inr: string;
  fee_gst_pct: string;
  fee_gst_inr: string;
  total_fees_with_gst_inr: string;
  total_payable_inr: string;
  effective_cost_vs_cash_inr: string;
  effective_annualized_cost_pct: string;
  schedule_preview: EmiMonthRow[];
  disclaimer: string;
}

export interface SemesterBudget {
  id: string;
  semester_number: number;
  total_cap_inr: string;
  currency: string;
  category_allocations: Record<string, string>;
}

export interface PlannerItem {
  checklist_item_id: string;
  academic_resource_id: string;
  subject_code: string;
  subject_title: string;
  title: string;
  resource_category: string;
  requirement_level: string;
  checklist_status: string;
  bucket: "priced" | "unpriced" | "unlinked_to_catalog" | "owned_excluded";
  product_id: string | null;
  selected_variant_id: string | null;
  seller_name: string | null;
  comparable_total_inr: string | null;
  base_known_cost_inr: string | null;
  shipping_unknown: boolean | null;
  tax_status: string | null;
  price_state: string | null;
  freshness_tier: string | null;
  note: string | null;
}

export interface ShoppingPlanResponse {
  semester_number: number;
  budget_cap_inr: string | null;
  total_confirmed_tac_inr: string;
  total_unconfirmed_shipping_base_inr: string;
  remaining_budget_inr: string | null;
  over_budget: boolean;
  items_priced: PlannerItem[];
  items_unpriced: PlannerItem[];
  items_unlinked_to_catalog: PlannerItem[];
  items_owned_excluded: number;
  warnings: string[];
}

export interface WatchlistItem {
  id: string;
  variant_id: string;
  product_id: string;
  product_title: string;
  variant_label: string;
  product_is_active: boolean;
  target_budget_inr: string | null;
  notes: string | null;
  best_offer_id: string | null;
  seller_name: string | null;
  comparable_total_inr: string | null;
  base_known_cost_inr: string | null;
  shipping_unknown: boolean | null;
  tax_status: string | null;
  price_state: string | null;
  freshness_tier: string | null;
  last_verified_at: string | null;
  target_delta_inr: string | null;
  created_at: string;
  updated_at: string;
}

export interface PriceAlert {
  id: string;
  variant_id: string;
  product_id: string;
  product_title: string;
  variant_label: string;
  item_condition: "new" | "refurbished" | "used";
  target_price_inr: string | null;
  drop_pct_threshold: string | null;
  baseline_price_inr: string | null;
  cooldown_hours: number;
  channel_in_app: boolean;
  channel_email: boolean;
  trigger_count: number;
  last_triggered_at: string | null;
  last_triggered_price_inr: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface NotificationItem {
  id: string;
  notif_type: string;
  title: string;
  body: string;
  payload: Record<string, unknown>;
  channel: string;
  read_at: string | null;
  created_at: string;
}

export interface NotificationInbox {
  items: NotificationItem[];
  unread_count: number;
}

// ---------------------------------------------------------------------------
// API Methods
// ---------------------------------------------------------------------------

export async function listProductCategories(): Promise<Envelope<ProductCategory[]>> {
  return requestJson("/api/v1/products/categories");
}

export async function searchProducts(params: {
  q?: string;
  category_slug?: string;
  brand_slug?: string;
  include_demo?: boolean;
  sort?: "relevance" | "title_asc" | "title_desc" | "newest";
  page?: number;
  page_size?: number;
}): Promise<Envelope<ProductSearchResponse>> {
  const qs = new URLSearchParams();
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.category_slug) qs.set("category_slug", params.category_slug);
  if (params.brand_slug) qs.set("brand_slug", params.brand_slug);
  if (params.include_demo !== undefined) qs.set("include_demo", String(params.include_demo));
  if (params.sort) qs.set("sort", params.sort);
  qs.set("page", String(params.page ?? 1));
  qs.set("page_size", String(params.page_size ?? 18));
  return requestJson(`/api/v1/products/search?${qs.toString()}`);
}

export async function runOpenWorldDiscovery(payload: {
  query: string;
  category?: string;
  budget_min_inr?: string;
  budget_max_inr?: string;
  trigger_external?: boolean;
}): Promise<Envelope<OpenWorldSearchResult>> {
  return requestJson("/api/v1/discovery/search", {
    method: "POST",
    body: {
      query: payload.query,
      category: payload.category || null,
      budget_min_inr: payload.budget_min_inr || null,
      budget_max_inr: payload.budget_max_inr || null,
      trigger_external: payload.trigger_external ?? true,
      wait_seconds: 2.0,
    },
  });
}

export async function getProductDetail(slugOrId: string): Promise<Envelope<ProductDetail>> {
  return requestJson(`/api/v1/products/${encodeURIComponent(slugOrId)}`);
}

export async function listVariantOffers(
  variantId: string,
  includeStale = false,
): Promise<Envelope<OfferDTO[]>> {
  return requestJson(
    `/api/v1/variants/${encodeURIComponent(variantId)}/offers?condition=all&include_stale=${includeStale}&include_unavailable=true`,
  );
}

export async function compareVariantOffers(
  variantId: string,
  params: { budgetCapInr?: string; includeStale?: boolean } = {},
): Promise<Envelope<ComparisonResponse>> {
  const qs = new URLSearchParams();
  if (params.budgetCapInr?.trim()) qs.set("budget_cap_inr", params.budgetCapInr.trim());
  if (params.includeStale) qs.set("include_stale", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson(`/api/v1/variants/${encodeURIComponent(variantId)}/compare${suffix}`, {
    auth: Boolean(getAccessToken()),
  });
}

export async function getVariantPriceHistory(
  variantId: string,
  range: "30d" | "90d" | "180d" | "all" = "90d",
): Promise<Envelope<PriceHistoryResponse>> {
  return requestJson(
    `/api/v1/variants/${encodeURIComponent(variantId)}/price-history?range=${range}&condition=new`,
    { auth: Boolean(getAccessToken()) },
  );
}

export async function submitCommunityOfferReport(
  payload: CommunityOfferReportPayload,
): Promise<Envelope<{ offer_id: string; price_state: string; confirmation_count: number; anomaly_flagged: boolean }>> {
  return requestJson("/api/v1/offers/community-report", {
    method: "POST",
    body: payload,
    auth: true,
  });
}

export async function calculateEmi(params: {
  item_price_inr: string;
  down_payment_inr: string;
  annual_rate_pct: string;
  tenure_months: number;
  processing_fee_inr: string;
  fee_gst_pct: string;
}): Promise<Envelope<EmiCalculationResponse>> {
  const qs = new URLSearchParams({
    item_price_inr: params.item_price_inr,
    down_payment_inr: params.down_payment_inr,
    annual_rate_pct: params.annual_rate_pct,
    tenure_months: String(params.tenure_months),
    processing_fee_inr: params.processing_fee_inr,
    fee_gst_pct: params.fee_gst_pct,
  });
  return requestJson(`/api/v1/budget/emi-calculate?${qs.toString()}`);
}

export async function listSemesterBudgets(): Promise<Envelope<SemesterBudget[]>> {
  return requestJson("/api/v1/budget/semesters", { auth: true });
}

export async function upsertSemesterBudget(
  semesterNumber: number,
  totalCapInr: string,
): Promise<Envelope<SemesterBudget>> {
  return requestJson(`/api/v1/budget/semester/${semesterNumber}`, {
    method: "PUT",
    body: { total_cap_inr: totalCapInr, category_allocations: {} },
    auth: true,
  });
}

export async function getShoppingPlan(
  semesterNumber: number,
  includeStale = false,
): Promise<Envelope<ShoppingPlanResponse>> {
  return requestJson(
    `/api/v1/budget/shopping-plan?semester_number=${semesterNumber}&include_stale=${includeStale}`,
    { auth: true },
  );
}

export async function listWatchlist(underTargetOnly = false): Promise<Envelope<WatchlistItem[]>> {
  return requestJson(`/api/v1/watchlist?under_target_only=${underTargetOnly}`, { auth: true });
}

export async function addWatchlistItem(payload: {
  variant_id: string;
  target_budget_inr?: string | null;
  notes?: string | null;
}): Promise<Envelope<WatchlistItem>> {
  return requestJson("/api/v1/watchlist", {
    method: "POST",
    body: payload,
    auth: true,
  });
}

export async function updateWatchlistItem(
  variantId: string,
  payload: { target_budget_inr?: string | null; notes?: string | null },
): Promise<Envelope<WatchlistItem>> {
  return requestJson(`/api/v1/watchlist/${encodeURIComponent(variantId)}`, {
    method: "PATCH",
    body: payload,
    auth: true,
  });
}

export async function removeWatchlistItem(variantId: string): Promise<void> {
  await requestJson<void>(`/api/v1/watchlist/${encodeURIComponent(variantId)}`, {
    method: "DELETE",
    auth: true,
  });
}

export async function listPriceAlerts(): Promise<Envelope<PriceAlert[]>> {
  return requestJson("/api/v1/price-alerts", { auth: true });
}

export async function createPriceAlert(payload: {
  variant_id: string;
  item_condition?: "new" | "refurbished" | "used";
  target_price_inr?: string | null;
  drop_pct_threshold?: string | null;
  cooldown_hours?: number;
  channel_in_app?: boolean;
  channel_email?: boolean;
}): Promise<Envelope<PriceAlert>> {
  return requestJson("/api/v1/price-alerts", {
    method: "POST",
    body: payload,
    auth: true,
  });
}

export async function updatePriceAlert(
  alertId: string,
  payload: { is_active?: boolean; target_price_inr?: string | null },
): Promise<Envelope<PriceAlert>> {
  return requestJson(`/api/v1/price-alerts/${encodeURIComponent(alertId)}`, {
    method: "PATCH",
    body: payload,
    auth: true,
  });
}

export async function deletePriceAlert(alertId: string): Promise<void> {
  await requestJson<void>(`/api/v1/price-alerts/${encodeURIComponent(alertId)}`, {
    method: "DELETE",
    auth: true,
  });
}

export async function listNotifications(unreadOnly = false): Promise<Envelope<NotificationInbox>> {
  return requestJson(`/api/v1/notifications?unread_only=${unreadOnly}`, { auth: true });
}

export async function markNotificationRead(notificationId: string): Promise<Envelope<NotificationItem>> {
  return requestJson(`/api/v1/notifications/${encodeURIComponent(notificationId)}/read`, {
    method: "POST",
    auth: true,
  });
}

export async function markAllNotificationsRead(): Promise<Envelope<{ marked_read: number }>> {
  return requestJson("/api/v1/notifications/read-all", {
    method: "POST",
    auth: true,
  });
}
