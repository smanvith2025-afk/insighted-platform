import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PriceFreshnessBadge } from "@/components/pricing/price-freshness-badge";
import { PriceHistoryChart } from "@/components/pricing/price-history-chart";
import BudgetPage from "@/app/budget/page";
import DiscoverPage from "@/app/discover/page";
import type { PriceHistoryResponse } from "@/lib/discovery-pricing-api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/discover",
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({ user: null, loading: false, logout: vi.fn() }),
}));

vi.mock("@/lib/discovery-pricing-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/discovery-pricing-api")>();
  return {
    ...actual,
    listProductCategories: vi.fn().mockResolvedValue({
      data: [
        {
          id: "cat-1",
          parent_id: null,
          slug: "laptops-workstations",
          name: "Laptops & Workstations",
          spec_schema_json: {},
          product_count: 12,
        },
      ],
      meta: {},
    }),
    searchProducts: vi.fn().mockResolvedValue({
      data: {
        items: [
          {
            id: "prod-1",
            slug: "hp-probook-450-g10",
            title: "HP ProBook 450 G10 <script>alert(1)</script>",
            description: "Engineering laptop",
            category_slug: "laptops-workstations",
            category_name: "Laptops & Workstations",
            brand_name: "HP",
            variant_count: 2,
            default_variant_id: "var-1",
            is_demo_seed: true,
            relevance_score: 0.9,
          },
        ],
        parsed_filters: {
          raw_query: "",
          search_text: "",
          category_hint: null,
          min_price_hint_inr: null,
          max_price_hint_inr: null,
          exam_allowed_hint: null,
          notes: [],
        },
        facets: {},
        data_notices: [],
      },
      meta: { page: 1, page_size: 18, total: 1, total_pages: 1 },
    }),
    runUnifiedDiscovery: vi.fn().mockResolvedValue({
      data: {
        job_id: "job-12345678-aaaa",
        status: "succeeded",
        cache_hit: false,
        coverage_assessment: { needs_external_discovery: true },
        local_matches: [],
        initial_verified_discoveries: [
          {
            product_id: "owd-p1",
            variant_id: "owd-v1",
            slug: "asus-rog-zephyrus-g16",
            title: "ASUS ROG Zephyrus G16",
            brand: "ASUS",
            model_number: "GU605MI",
            is_demo_seed: false,
            price_inr: null,
            price_state: "unavailable",
            price_notice: "Verified product specs; live price pending.",
          },
        ],
        unified_results: [
          {
            product_id: "owd-p1",
            variant_id: "owd-v1",
            slug: "asus-rog-zephyrus-g16",
            title: "ASUS ROG Zephyrus G16",
            brand: "ASUS",
            variant_label: "Standard configuration",
            model_number: "GU605MI",
            is_demo_seed: false,
            origin: "open_world_discovered",
            specifications: [],
            price_inr: null,
            price_state: "unavailable",
            freshness_tier: "unavailable",
            price_notice: "Verified product specs; live price pending.",
            match_reasons: ["Matches gaming graphics priority"],
            tradeoffs: ["Live retail price unavailable"],
          },
        ],
        search_summary: "Showing 1 matching option.",
        applied_features: ["gaming_graphics"],
        budget_resolution: {
          source: "none",
          effective_max_inr: null,
          effective_min_inr: null,
          conflict: false,
          explanation: "No budget limit applied.",
        },
        source_status_summary: [],
      },
      meta: {},
    }),
    calculateEmi: vi.fn().mockResolvedValue({
      data: {
        emi_mode: "standard_reducing_balance",
        item_price_inr: "65000.00",
        down_payment_inr: "5000.00",
        financed_principal_inr: "60000.00",
        annual_rate_pct: "14.00",
        tenure_months: 12,
        monthly_emi_inr: "5387.23",
        total_interest_inr: "4646.76",
        processing_fee_inr: "499.00",
        fee_gst_pct: "18.00",
        fee_gst_inr: "89.82",
        total_fees_with_gst_inr: "588.82",
        total_payable_inr: "70235.58",
        effective_cost_vs_cash_inr: "5235.58",
        effective_annualized_cost_pct: "15.80",
        schedule_preview: [],
        disclaimer: "Illustrative estimate only.",
      },
      meta: {},
    }),
  };
});

describe("Phase 4D pricing & discovery UI", () => {
  it("renders explicit price freshness states", () => {
    render(<PriceFreshnessBadge priceState="unavailable" freshnessTier="expired" />);
    expect(screen.getByText("Price Unavailable")).toBeInTheDocument();
    expect(screen.getByText("expired")).toBeInTheDocument();
  });

  it("renders honest sparse-data state when price history is insufficient", () => {
    const sparse: PriceHistoryResponse = {
      variant_id: "var-1",
      range: "90d",
      condition: "new",
      series: [],
      summary: {
        observation_count: 1,
        distinct_days: 1,
        first_observed_at: null,
        last_observed_at: null,
        min_observed_inr: null,
        max_observed_inr: null,
        median_observed_inr: null,
        trend_direction: null,
        price_percentile: null,
        insufficient_data_reason: "Only one observation recorded.",
      },
      has_sufficient_data: false,
      downsampled: false,
      gap_notice: null,
      notices: [],
    };
    render(<PriceHistoryChart history={sparse} />);
    expect(screen.getByText("Insufficient verified price history")).toBeInTheDocument();
    expect(screen.getByText("Only one observation recorded.")).toBeInTheDocument();
  });

  it("splits SVG polylines across gap_after markers", () => {
    const gapped: PriceHistoryResponse = {
      variant_id: "var-1",
      range: "90d",
      condition: "new",
      has_sufficient_data: true,
      downsampled: false,
      gap_notice: "Gap detected between observations.",
      notices: [],
      summary: {
        observation_count: 4,
        distinct_days: 4,
        first_observed_at: "2026-10-01T00:00:00Z",
        last_observed_at: "2026-12-01T00:00:00Z",
        min_observed_inr: "1000.00",
        max_observed_inr: "1500.00",
        median_observed_inr: "1200.00",
        trend_direction: "rising",
        price_percentile: 70,
        insufficient_data_reason: null,
      },
      series: [
        {
          id: "p1",
          observed_at: "2026-10-01T00:00:00Z",
          record_kind: "observation",
          effective_status: "active",
          amount_inr: "1000.00",
          shipping_charge_inr: "0.00",
          other_charges_inr: "0.00",
          tax_status: "included",
          availability: "in_stock",
          price_state: "cached",
          freshness_tier: "recent",
          source_type: "api",
          gap_after: false,
        },
        {
          id: "p2",
          observed_at: "2026-10-05T00:00:00Z",
          record_kind: "observation",
          effective_status: "active",
          amount_inr: "1200.00",
          shipping_charge_inr: "0.00",
          other_charges_inr: "0.00",
          tax_status: "included",
          availability: "in_stock",
          price_state: "cached",
          freshness_tier: "recent",
          source_type: "api",
          gap_after: true,
        },
        {
          id: "p3",
          observed_at: "2026-11-25T00:00:00Z",
          record_kind: "observation",
          effective_status: "active",
          amount_inr: "1400.00",
          shipping_charge_inr: "0.00",
          other_charges_inr: "0.00",
          tax_status: "included",
          availability: "in_stock",
          price_state: "cached",
          freshness_tier: "recent",
          source_type: "api",
          gap_after: false,
        },
        {
          id: "p4",
          observed_at: "2026-12-01T00:00:00Z",
          record_kind: "observation",
          effective_status: "active",
          amount_inr: "1500.00",
          shipping_charge_inr: "0.00",
          other_charges_inr: "0.00",
          tax_status: "included",
          availability: "in_stock",
          price_state: "cached",
          freshness_tier: "recent",
          source_type: "api",
          gap_after: false,
        },
      ],
    };
    const { container } = render(<PriceHistoryChart history={gapped} />);
    expect(container.querySelectorAll("polyline")).toHaveLength(2);
    expect(screen.getByText("Gap detected between observations.")).toBeInTheDocument();
  });

  it("renders unified Discover results safely without separate Open-World buttons", async () => {
    render(<DiscoverPage />);
    await waitFor(() => {
      expect(
        screen.getByText("HP ProBook 450 G10 <script>alert(1)</script>"),
      ).toBeInTheDocument();
    });
    expect(document.querySelector("script")).toBeNull();
    expect(screen.queryByRole("button", { name: /open-world discover/i })).toBeNull();

    fireEvent.change(screen.getByLabelText("Search products"), {
      target: { value: "ASUS ROG Zephyrus G16" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => {
      expect(screen.getByText("ASUS ROG Zephyrus G16")).toBeInTheDocument();
      expect(screen.getAllByText("Price unavailable").length).toBeGreaterThan(0);
      expect(screen.getByText("Matches gaming graphics priority")).toBeInTheDocument();
    });
  });

  it("calculates and renders EMI estimate on /budget", async () => {
    render(<BudgetPage />);
    fireEvent.click(screen.getByRole("button", { name: "Calculate EMI" }));
    await waitFor(() => {
      expect(screen.getByText("Monthly EMI")).toBeInTheDocument();
      expect(screen.getByText("Illustrative estimate only.")).toBeInTheDocument();
    });
  });
});
