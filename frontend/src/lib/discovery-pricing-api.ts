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
  generation_year?: number | null;
  identity_status?: string;
  primary_image_url?: string | null;
  is_demo_seed: boolean;
  specifications: VariantSpec[];
  price_inr?: string | null;
  price_provenance?: PriceProvenanceInfo | null;
  secondary_price_reference?: Record<string, unknown> | null;
  all_price_sources?: Array<{
    price_inr: string;
    price_state?: string;
    seller_name?: string | null;
    source_tier_label?: string | null;
    source_url?: string | null;
    is_official_brand?: boolean;
  }>;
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
  family_slug?: string | null;
  family_name?: string | null;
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

export interface OfferFxSnapshotDTO {
  rate: string;
  source_name: string;
  observed_at: string;
  disclaimer?: string;
}

export interface OfferDTO {
  id: string;
  variant_id: string;
  seller: OfferSeller;
  current_price_inr: string;
  native_price: string | null;
  native_currency: string | null;
  fx_snapshot?: OfferFxSnapshotDTO | null;
  mrp_inr: string | null;
  discount_amount_inr: string | null;
  discount_pct: string | null;
  shipping_charge_inr: string | null;
  shipping_unknown: boolean;
  platform_fee_inr: string;
  other_charges_inr: string;
  tax_status: "included" | "excluded" | "unknown";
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
  tax_status: "included" | "excluded" | "unknown";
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
  tax_status: "included" | "excluded" | "unknown";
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
  tax_status: "included" | "excluded" | "unknown";
  item_condition: "new" | "refurbished" | "used";
  availability: "in_stock" | "limited_stock" | "out_of_stock";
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
  features?: string[];
  sort?: "relevance" | "price_asc" | "performance" | "portability";
  trigger_external?: boolean;
}): Promise<Envelope<OpenWorldSearchResult>> {
  return requestJson("/api/v1/discovery/search", {
    method: "POST",
    body: {
      query: payload.query,
      category: payload.category || null,
      budget_min_inr: payload.budget_min_inr || null,
      budget_max_inr: payload.budget_max_inr || null,
      features: payload.features ?? [],
      sort: payload.sort ?? "relevance",
      trigger_external: payload.trigger_external ?? true,
      wait_seconds: 2.0,
    },
  });
}

export interface BudgetProximityInfo {
  outcome:
    | "Likely within budget"
    | "Possibly near budget limit"
    | "Likely above budget"
    | "Insufficient information to estimate";
  label: string;
  explanation: string;
  evidence_count: number;
}

export interface BestRecommendationSummary {
  verdict_title: string;
  variant_id: string;
  slug: string;
  title: string;
  variant_label: string;
  brand: string | null;
  price_inr: string | null;
  price_source_kind?: string;
  price_provenance?: PriceProvenanceInfo | null;
  budget_status?: BudgetStatusInfo | null;
  match_score?: number;
  ranking_score?: number;
  evidence_confidence?: "high" | "medium" | "low";
  evidence_readiness?: string;
  why_it_wins: string[];
  display_evidence: {
    summary: string;
    measured: boolean;
    score: number | null;
    missing: string[];
  };
  battery_evidence: {
    summary: string;
    evidence_type: "measured_independent" | "capacity_supporting_only" | "unknown";
    methodology: string;
    score: number | null;
  };
  advantages: string[];
  compromises: string[];
  evidence_summary: {
    confidence: string;
    verified_spec_count: number;
    total_spec_count: number;
    review_scope: string;
    pro_score_label: string | null;
    owner_review_count: number;
    missing_critical: string[];
  };
  runner_up_comparison: {
    variant_id: string;
    title: string;
    variant_label: string;
    price_inr: string | null;
    why_winner_beats_runner_up: string[];
    what_runner_up_does_better: string[];
  } | null;
  priority_alternatives: Array<{
    priority: string;
    variant_id: string;
    title: string;
    price_inr: string | null;
    reason: string;
  }>;
}

export interface UnifiedDiscoveryResponse {
  job_id: string;
  status: string;
  cache_hit: boolean;
  live_search_executed?: boolean;
  dynamic_weights?: Record<string, number>;
  search_summary: string;
  applied_features: string[];
  budget_resolution: {
    applied_max_inr: string | null;
    applied_min_inr: string | null;
    query_extracted_max_inr: string | null;
    source: string;
    explanation: string;
  };
  query_intent: Record<string, unknown>;
  best_recommendation?: BestRecommendationSummary | null;
  priced_results?: UnifiedDiscoveryResponse["unified_results"];
  unpriced_results?: UnifiedDiscoveryResponse["unified_results"];
  unified_results: Array<{
    product_id: string;
    variant_id: string;
    slug: string;
    title: string;
    brand: string | null;
    variant_label: string;
    model_number: string | null;
    is_demo_seed: boolean;
    origin: string;
    specifications: Array<{
      attr_key: string;
      value_numeric: string | null;
      unit: string | null;
      value_text: string | null;
      is_verified: boolean;
    }>;
    price_state: string;
    freshness_tier: string;
    price_inr: string | null;
    price_notice: string | null;
    match_score?: number;
    match_reasons?: string[];
    tradeoffs?: string[];
  }>;
  source_status_summary: Array<Record<string, unknown>>;
}

export async function runUnifiedDiscovery(payload: {
  query?: string;
  category?: string;
  budget_min_inr?: string;
  budget_max_inr?: string;
  features?: string[];
  sort?: "relevance" | "price_asc" | "performance" | "portability";
  trigger_external?: boolean;
  live_search?: boolean;
}): Promise<Envelope<UnifiedDiscoveryResponse>> {
  return requestJson("/api/v1/discovery/search", {
    method: "POST",
    body: {
      query: payload.query ?? "",
      category: payload.category || null,
      budget_min_inr: payload.budget_min_inr || null,
      budget_max_inr: payload.budget_max_inr || null,
      features: payload.features ?? [],
      sort: payload.sort ?? "relevance",
      trigger_external: payload.trigger_external ?? true,
      live_search: payload.live_search ?? true,
      wait_seconds: 5.0,
    },
  });
}

export async function getProductDetail(slugOrId: string): Promise<Envelope<ProductDetail>> {
  return requestJson(`/api/v1/products/${encodeURIComponent(slugOrId)}`);
}

export async function listVariantOffers(
  variantId: string,
  includeStale = false,
  trustedIndianOnly = true,
): Promise<Envelope<OfferDTO[]>> {
  return requestJson(
    `/api/v1/variants/${encodeURIComponent(variantId)}/offers?condition=all&include_stale=${includeStale}&include_unavailable=false&trusted_indian_only=${trustedIndianOnly}`,
  );
}

export async function compareVariantOffers(
  variantId: string,
  params: { budgetCapInr?: string; includeStale?: boolean; trustedIndianOnly?: boolean } = {},
): Promise<Envelope<ComparisonResponse>> {
  const qs = new URLSearchParams();
  if (params.budgetCapInr?.trim()) qs.set("budget_cap_inr", params.budgetCapInr.trim());
  if (params.includeStale) qs.set("include_stale", "true");
  qs.set("trusted_indian_only", String(params.trustedIndianOnly ?? true));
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

// ---------------------------------------------------------------------------
// Phase 4D Completion: Spec Compare, Admin Providers, Data Quality & S5 Reviews
// ---------------------------------------------------------------------------

export interface CompareSpecValue {
  variant_id: string;
  display_value: string;
  is_verified: boolean;
  source_type: string | null;
}

export interface CompareSpecRow {
  attr_key: string;
  label: string;
  unit: string | null;
  values: CompareSpecValue[];
  all_equal: boolean;
}

export interface CompareSpecsVariantMeta {
  id: string;
  product_id: string;
  product_slug?: string;
  product_title: string;
  brand_name: string | null;
  variant_label: string;
  model_number: string | null;
  mpn_or_isbn: string | null;
  region_code: string;
  sku_fingerprint: string;
  is_demo_seed: boolean;
}

export interface CompareSpecsResponse {
  variants: CompareSpecsVariantMeta[];
  attribute_rows: CompareSpecRow[];
  unverified_warnings: string[];
}

export interface DiscoverySourceDTO {
  id?: string;
  source_key: string;
  display_name: string;
  source_category: string;
  permission_status: string;
  activation_status: string;
  allowed_hosts: string[];
  notes?: string | null;
}

export interface DiscoveryCoverageDTO {
  canonical_products_total: number;
  canonical_products_demo_seed: number;
  canonical_products_open_world: number;
  canonical_variants_total: number;
  canonical_variants_open_world: number;
  quarantined_candidates: number;
  sources_by_activation_status: Record<string, number>;
  open_world_brand_coverage: Record<string, number>;
  active_offer_price_tiers_inr: Record<string, number>;
  observability_metrics: Record<string, unknown>;
}

export interface ProviderConfigAdmin {
  id: string;
  provider_key: string;
  display_name: string;
  provider_tier: string;
  source_type: string;
  is_enabled: boolean;
  requires_paid_approval: boolean;
  credentials_env_prefix: string | null;
  credentials_configured: boolean;
  base_url: string | null;
  allowed_hosts: string[];
  rpm_limit: number | null;
  rpm_used: number;
  daily_quota_limit: number | null;
  daily_quota_cap: number | null;
  daily_quota_used: number;
  live_ttl_minutes: number;
  sync_interval_minutes: number | null;
  circuit_state: string;
  circuit_opened_at: string | null;
  last_success_at: string | null;
  last_error_at: string | null;
  last_error_code: string | null;
  updated_at: string;
}

export interface ProviderSyncRun {
  id: string;
  provider_key: string;
  trigger_type: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  requests_made: number;
  items_fetched: number;
  items_exact_matched: number;
  items_quarantined: number;
  items_rejected: number;
  offers_updated: number;
  conflicts_logged: number;
  error_summary: string | null;
}

export interface DataQualitySummary {
  measured_at: string;
  measurement_basis: string;
  products_total: number;
  products_demo_seed: number;
  products_open_world: number;
  variants_total: number;
  variants_demo_seed: number;
  variants_open_world: number;
  variants_with_model_number: number;
  variants_with_mpn_or_isbn: number;
  variants_with_gtin: number;
  specifications_total: number;
  specifications_verified: number;
  specifications_conflicted: number;
  mappings_by_status: Record<string, number>;
  conflicts_by_status: Record<string, number>;
  conflicts_pending_by_type: Record<string, number>;
  active_offers_total: number;
  active_offers_anomaly_flagged: number;
  active_offers_by_price_state: Record<string, number>;
  reviews_total: number;
  review_assessments_by_label: Record<string, number>;
  student_experiences_total: number;
}

export interface SellerProductMappingItem {
  id: string;
  provider_key: string;
  seller_name: string;
  external_item_id: string;
  match_status: string;
  match_confidence: string | null;
  raw_title: string;
  review_notes: string | null;
  last_seen_at: string;
}

export interface OfferConflictItem {
  id: string;
  variant_id: string;
  offer_id: string | null;
  conflict_type: string;
  delta_pct: string | null;
  resolution_rule: string;
  resolved_status: string;
  detected_at: string;
}

export interface AuthenticityDriver {
  feature: string;
  impact: "positive" | "negative" | "neutral";
  detail: string;
  shap_value?: number | null;
}

export interface ReviewAuthenticityAudit {
  label: "likely_genuine" | "suspicious" | "insufficient_evidence";
  confidence: string;
  suspicious_probability?: number | null;
  model_version: string;
  explanation_method?: "treeshap" | "heuristic";
  drivers: AuthenticityDriver[];
  unavailable_signals?: string[];
  disclaimer: string;
  assessed_at: string;
  is_commercialized?: boolean;
  commercialized_category?: string;
  commercialized_signals?: string[];
}

export interface StudentExperienceItem {
  id: string;
  variant_id: string;
  semester_used: number | null;
  months_owned: number;
  condition_now: string;
  failure_occurred: boolean;
  failure_component: string | null;
  endorsement_type: "recommended" | "conditional" | "avoid";
  pros: string | null;
  cons: string | null;
  created_at: string;
}

export interface ReviewItem {
  id: string;
  source_type: string;
  base_trust_weight: string;
  rating: number;
  title: string | null;
  body: string;
  verified_purchase: boolean;
  config_match_level?: "exact_configuration" | "family_level" | string;
  source_url?: string | null;
  reviewed_at: string;
  assessment_label: "likely_genuine" | "suspicious" | "insufficient_evidence" | null;
  assessment_confidence: string | null;
  assessment_disclaimer: string | null;
  shap_drivers?: Array<Record<string, unknown>>;
  is_commercialized?: boolean;
  commercialized_category?: string;
  commercialized_signals?: string[];
}

export interface ProfessionalReviewDTO {
  id: string;
  publication: string;
  author: string | null;
  headline: string;
  summary: string | null;
  review_url: string;
  score_value: string | null;
  score_scale: string | null;
  pros: string[];
  cons: string[];
  config_match_level: string;
  published_at: string | null;
}

export interface BenchmarkDTO {
  id: string;
  category: string;
  metric_name: string;
  value_numeric: string | null;
  value_text: string | null;
  unit: string | null;
  test_methodology: string | null;
  is_independently_measured: boolean;
  source_name: string;
  source_url: string;
  measured_at: string | null;
}

export interface TopicSentimentDTO {
  topic: string;
  positive_count: number;
  negative_count: number;
  mixed_count: number;
  recurring_praise: string[];
  recurring_complaints: string[];
  sample_excerpts: Array<{ text: string; polarity: string; source: string; url: string }>;
  config_match_level: string;
}

export interface VariantReviewsSummary {
  variant_id: string;
  research_status?: "researched" | "not_yet_researched";
  review_count: number;
  total_reviews_collected?: number;
  deduplicated_review_count?: number;
  exact_config_review_count?: number;
  family_level_review_count?: number;
  student_experience_count: number;
  endorsement_counts: Record<string, number>;
  authenticity_distribution?: Record<string, number>;
  source_coverage?: Record<string, number>;
  failure_reports_count: number;
  common_failure_components?: Record<string, number>;
  average_months_owned: string | null;
  reviews: ReviewItem[];
  professional_reviews?: ProfessionalReviewDTO[];
  benchmarks?: BenchmarkDTO[];
  topic_sentiments?: TopicSentimentDTO[];
  student_experiences: StudentExperienceItem[];
  brand_reliability: {
    brand_id: string;
    category_id: string;
    sample_size: number;
    reliability_band: string;
    failure_rate_ci: Record<string, unknown>;
    updated_at: string;
  } | null;
  trust_notice: string;
  genuine_only_enforced?: boolean;
  commercialized_filtered_count?: number;
  suspicious_filtered_count?: number;
  filtered_review_reasons?: string[];
}

export async function compareVariantSpecs(
  ids: string[],
  diffOnly = false,
): Promise<Envelope<CompareSpecsResponse>> {
  const qs = new URLSearchParams({ ids: ids.join(","), diff_only: String(diffOnly) });
  return requestJson(`/api/v1/variants/compare-specs?${qs.toString()}`);
}

export async function listDiscoverySources(params: {
  category?: string;
  activation_status?: string;
  permission_status?: string;
} = {}): Promise<Envelope<DiscoverySourceDTO[]>> {
  const qs = new URLSearchParams({ page_size: "100" });
  if (params.category) qs.set("category", params.category);
  if (params.activation_status) qs.set("activation_status", params.activation_status);
  if (params.permission_status) qs.set("permission_status", params.permission_status);
  return requestJson(`/api/v1/discovery/sources?${qs.toString()}`);
}

export async function getDiscoveryCoverage(): Promise<Envelope<DiscoveryCoverageDTO>> {
  return requestJson("/api/v1/discovery/coverage");
}

export async function adminListProviders(params: {
  provider_tier?: string;
  is_enabled?: boolean;
} = {}): Promise<Envelope<ProviderConfigAdmin[]>> {
  const qs = new URLSearchParams();
  if (params.provider_tier) qs.set("provider_tier", params.provider_tier);
  if (params.is_enabled !== undefined) qs.set("is_enabled", String(params.is_enabled));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson(`/api/v1/admin/providers${suffix}`, { auth: true });
}

export async function adminUpdateProvider(
  providerKey: string,
  payload: {
    is_enabled?: boolean;
    reset_circuit_breaker?: boolean;
  },
): Promise<Envelope<ProviderConfigAdmin>> {
  return requestJson(`/api/v1/admin/providers/${encodeURIComponent(providerKey)}`, {
    method: "PATCH",
    body: payload,
    auth: true,
  });
}

export async function adminListSyncRuns(
  providerKey?: string,
): Promise<Envelope<ProviderSyncRun[]>> {
  const qs = new URLSearchParams({ page_size: "25" });
  if (providerKey) qs.set("provider_key", providerKey);
  return requestJson(`/api/v1/admin/providers/sync-runs?${qs.toString()}`, { auth: true });
}

export async function adminGetDataQualitySummary(): Promise<Envelope<DataQualitySummary>> {
  return requestJson("/api/v1/admin/data-quality/summary", { auth: true });
}

export async function adminListQuarantine(params: {
  match_status?: string;
  provider_key?: string;
} = {}): Promise<Envelope<SellerProductMappingItem[]>> {
  const qs = new URLSearchParams({ page_size: "25" });
  if (params.match_status) qs.set("match_status", params.match_status);
  if (params.provider_key) qs.set("provider_key", params.provider_key);
  return requestJson(`/api/v1/admin/data-quality/quarantine?${qs.toString()}`, { auth: true });
}

export async function adminResolveQuarantine(
  mappingId: string,
  payload: { action: "reject"; review_notes?: string },
): Promise<Envelope<SellerProductMappingItem>> {
  return requestJson(`/api/v1/admin/data-quality/quarantine/${encodeURIComponent(mappingId)}/resolve`, {
    method: "POST",
    body: payload,
    auth: true,
  });
}

export async function adminListConflicts(params: {
  conflict_type?: string;
  resolved_status?: string;
} = {}): Promise<Envelope<OfferConflictItem[]>> {
  const qs = new URLSearchParams({ page_size: "25" });
  if (params.conflict_type) qs.set("conflict_type", params.conflict_type);
  if (params.resolved_status) qs.set("resolved_status", params.resolved_status);
  return requestJson(`/api/v1/admin/data-quality/conflicts?${qs.toString()}`, { auth: true });
}

export async function adminResolveConflict(
  conflictId: string,
  payload: { resolved_status: "confirmed" | "dismissed"; resolution_note?: string },
): Promise<Envelope<OfferConflictItem>> {
  return requestJson(`/api/v1/admin/data-quality/conflicts/${encodeURIComponent(conflictId)}/resolve`, {
    method: "POST",
    body: payload,
    auth: true,
  });
}

export async function getVariantReviews(
  variantId: string,
): Promise<Envelope<VariantReviewsSummary>> {
  return requestJson(`/api/v1/reviews/variants/${encodeURIComponent(variantId)}`);
}

export async function triggerVariantReviewResearch(
  variantId: string,
): Promise<Envelope<VariantReviewsSummary>> {
  return requestJson(`/api/v1/reviews/variants/${encodeURIComponent(variantId)}/research`, {
    method: "POST",
  });
}

export async function submitStudentExperience(
  variantId: string,
  payload: {
    months_owned: number;
    condition_now: string;
    failure_occurred: boolean;
    failure_component?: string | null;
    endorsement_type: "recommended" | "conditional" | "avoid";
    semester_used?: number | null;
    pros?: string | null;
    cons?: string | null;
  },
): Promise<Envelope<StudentExperienceItem>> {
  return requestJson(`/api/v1/reviews/variants/${encodeURIComponent(variantId)}/experiences`, {
    method: "POST",
    body: payload,
    auth: true,
  });
}

export async function auditReviewText(payload: {
  title?: string;
  body: string;
  rating?: number;
  verified_purchase?: boolean;
}): Promise<Envelope<ReviewAuthenticityAudit>> {
  return requestJson("/api/v1/reviews/audit-text", {
    method: "POST",
    body: payload,
  });
}

export interface CompareFullCell {
  variant_id: string;
  value: string;
  state: "verified" | "partially_verified" | "family_level" | "unverified" | "unavailable" | "conflicting";
}

export interface CompareFullRow {
  attr_key: string;
  label: string;
  has_difference: boolean;
  cells: CompareFullCell[];
}

export interface PriceProvenanceInfo {
  price_source_kind:
    | "official_brand_indian"
    | "verified_indian_live"
    | "cached_indian_retailer"
    | "converted_international_reference"
    | "community_verified"
    | "unavailable";
  price_label: string;
  source_trust_tier?:
    | "official_brand_store"
    | "trusted_indian_retailer"
    | "trusted_review_reference"
    | "community_verified"
    | "unavailable";
  source_tier_label?: string;
  is_official_brand?: boolean;
  is_trusted_source?: boolean;
  is_multi_source_verified?: boolean;
  verified_source_count?: number;
  corroborating_sources?: string[];
  price_range_inr?: string | null;
  price_verification_status?: string | null;
  is_reference_price: boolean;
  is_international_reference: boolean;
  is_family_level_price: boolean;
  match_level: "exact_configuration" | "family_level" | null;
  seller_name: string | null;
  seller_domain?: string | null;
  source_url: string | null;
  native_price: string | null;
  native_currency: string | null;
  fx_rate_to_inr: string | null;
  fx_source: string | null;
  fx_observed_at: string | null;
  last_verified_at?: string | null;
  note: string | null;
}

export interface BudgetStatusInfo {
  status:
    | "no_budget_limit"
    | "within_budget"
    | "at_budget"
    | "slightly_over_budget"
    | "substantially_over_budget"
    | "price_unavailable";
  budget_max_inr: string | null;
  price_inr: string | null;
  delta_inr: string | null;
  over_budget_amount_inr: string | null;
  over_budget_pct: number | null;
  is_reference_price: boolean;
  label: string;
  justification?: string;
}

export interface CompareFullHeader {
  variant_id: string;
  slug: string;
  product_title: string;
  variant_label: string;
  brand_name: string | null;
  generation_year: number | null;
  model_number: string | null;
  has_spec_conflict: boolean;
  match_score: number;
  evidence_confidence: "high" | "medium" | "low";
  spec_completeness_pct: number;
  critical_missing: string[];
  hard_constraints_status: string;
  price_inr: string | null;
  price_state: string;
  price_source_kind?: string;
  price_provenance?: PriceProvenanceInfo | null;
  secondary_price_reference?: (PriceProvenanceInfo & { price_inr: string; price_state: string }) | null;
  budget_status?: BudgetStatusInfo | null;
  seller_url: string | null;
  review_coverage_state: string | null;
  category_counts: Record<string, number> | null;
  recurring_strengths: string[];
  recurring_complaints: string[];
  conflicting_findings: Array<{ topic: string; positive_count: number; negative_count: number; note: string }>;
}

export interface CompareFullVerdict {
  status: "evidence_backed" | "insufficient_evidence";
  summary: string;
  recommended_variant_id: string | null;
  recommended_title: string | null;
  why_recommended: string[];
  other_strengths: Record<string, string[]>;
  uncertainties: string[];
  missing_fields_that_could_change_verdict: string[];
}

export interface CompareFullResponse {
  workload: string;
  budget_cap_inr: string | null;
  headers: CompareFullHeader[];
  sections: Array<{ section: string; rows: CompareFullRow[] }>;
  verdict: CompareFullVerdict;
  research_triggered: Record<string, unknown>;
}

export async function compareVariantsFull(payload: {
  variant_ids: string[];
  workload?: string;
  budget_cap_inr?: string | null;
  auto_research?: boolean;
  diff_only?: boolean;
}): Promise<Envelope<CompareFullResponse>> {
  return requestJson("/api/v1/variants/compare-full", {
    method: "POST",
    body: {
      variant_ids: payload.variant_ids,
      workload: payload.workload ?? "all_round",
      budget_cap_inr: payload.budget_cap_inr || null,
      auto_research: payload.auto_research ?? true,
      diff_only: payload.diff_only ?? false,
    },
  });
}

export async function enrichVariantSpecs(
  variantId: string,
  force = false,
): Promise<Envelope<{
  status: string;
  added_specs: number;
  benchmarks_added?: number;
  conflicts: number;
  before_completeness_pct?: number;
  after_completeness_pct?: number;
}>> {
  return requestJson(`/api/v1/specs/variants/${encodeURIComponent(variantId)}/enrich?force=${force}`, {
    method: "POST",
  });
}
