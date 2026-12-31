import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HomePage from "@/app/page";
import DiscoverPage from "@/app/discover/page";
import { AppShell } from "@/components/app-shell";
import { ThemeProvider } from "@/components/theme-provider";
import {
  QUICK_START_CHIPS,
  FEATURE_OPTIONS,
} from "@/components/discovery/discovery-controls";
import { UnifiedProductCard } from "@/components/discovery/unified-product-card";
import { BestRecommendationPanel } from "@/components/discovery/best-recommendation-panel";

const pushMock = vi.fn();
const replaceMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock, replace: replaceMock, prefetch: vi.fn() }),
  usePathname: () => "/",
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
          product_count: 14,
        },
      ],
      meta: {},
    }),
    searchProducts: vi.fn().mockResolvedValue({
      data: {
        items: [
          {
            id: "p1",
            slug: "asus-rog-zephyrus-g14",
            title: "ASUS ROG Zephyrus G14",
            description: "Compact gaming laptop",
            category_slug: "laptops-workstations",
            category_name: "Laptops & Workstations",
            brand_name: "ASUS",
            variant_count: 1,
            default_variant_id: "var-g14",
            is_demo_seed: true,
            relevance_score: 0.9,
          },
          {
            id: "p2",
            slug: "lenovo-thinkpad-e14",
            title: "Lenovo ThinkPad E14",
            description: "Coding laptop",
            category_slug: "laptops-workstations",
            category_name: "Laptops & Workstations",
            brand_name: "Lenovo",
            variant_count: 2,
            default_variant_id: "var-e14",
            is_demo_seed: true,
            relevance_score: 0.85,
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
      meta: { page: 1, page_size: 18, total: 2, total_pages: 1 },
    }),
  };
});

describe("Student-first unified discovery UI/UX", () => {
  beforeEach(() => {
    pushMock.mockClear();
    replaceMock.mockClear();
  });

  it("renders editorial homepage with optional budget, 13 quick chips, and 10 feature cards", () => {
    render(<HomePage />);
    expect(
      screen.getByText("Find the right tech for everything you're building."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Explore without a budget. Add one whenever you're ready."),
    ).toBeInTheDocument();
    expect(QUICK_START_CHIPS).toHaveLength(13);
    expect(FEATURE_OPTIONS).toHaveLength(10);

    // Budget stays blank by default — no hidden default injected into navigation
    fireEvent.change(screen.getByLabelText("Describe the product you are looking for"), {
      target: { value: "lightweight laptop" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(pushMock).toHaveBeenCalledWith("/discover?q=lightweight+laptop");
  });

  it("passes optional custom INR budget and selected features from homepage", () => {
    render(<HomePage />);
    fireEvent.change(screen.getByLabelText(/What's your budget/i), {
      target: { value: "1,45,000" },
    });
    expect(screen.getByText("Max ₹1,45,000")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Good for programming/i }));
    fireEvent.click(screen.getByRole("button", { name: /Explore with 1 priority/i }));

    expect(pushMock).toHaveBeenCalledWith(
      "/discover?features=programming&budgetMax=145000",
    );
  });

  it("renders unified product card with honest price state, reasons, trade-offs and compare toggle", () => {
    const onToggleCompare = vi.fn();
    render(
      <UnifiedProductCard
        item={{
          product_id: "p1",
          variant_id: "v1",
          slug: "lenovo-loq-gaming-cad-laptop",
          title: "Lenovo LOQ Gaming CAD Laptop",
          family_name: "Lenovo LOQ 15",
          brand: "Lenovo",
          variant_label: "Standard configuration",
          model_number: null,
          generation_year: 2026,
          evidence_confidence: "medium",
          review_summary: {
            pro_review_count: 1,
            pro_score_label: "Notebookcheck 90/100",
            owner_review_count: 3,
            topics: ["display", "battery"],
          },
          is_demo_seed: true,
          origin: "demo_seed",
          specifications: [],
          price_state: "unavailable",
          freshness_tier: "unavailable",
          price_inr: null,
          price_notice: null,
          match_reasons: ["Matches gaming & CAD query"],
          tradeoffs: ["Live retail price unavailable"],
        }}
        selectedForCompare={false}
        onToggleCompare={onToggleCompare}
      />,
    );

    expect(screen.getByText("Lenovo LOQ 15")).toBeInTheDocument();
    expect(screen.getByText("2026")).toBeInTheDocument();
    expect(screen.getByText("Medium evidence")).toBeInTheDocument();
    expect(screen.getByText(/Notebookcheck 90\/100/i)).toBeInTheDocument();
    expect(screen.getAllByText("Price unavailable").length).toBeGreaterThan(0);
    expect(screen.getByText("Matches gaming & CAD query")).toBeInTheDocument();
    expect(screen.getByText("Live retail price unavailable")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "+ Compare" }));
    expect(onToggleCompare).toHaveBeenCalledWith("v1");
  });

  it("shows sticky Compare bar on /discover when items are selected", async () => {
    render(<DiscoverPage />);
    await waitFor(() => {
      expect(screen.getByText("ASUS ROG Zephyrus G14")).toBeInTheDocument();
    });
    const compareButtons = screen.getAllByRole("button", { name: "+ Compare" });
    fireEvent.click(compareButtons[0]!);
    fireEvent.click(compareButtons[1]!);
    expect(screen.getByText("2 products selected for comparison")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Compare now/i })).toHaveAttribute(
      "href",
      "/compare?ids=var-g14%2Cvar-e14",
    );
  });

  it("renders simplified student navigation with dark/light theme toggle", () => {
    render(
      <ThemeProvider>
        <AppShell />
      </ThemeProvider>,
    );
    expect(screen.getByRole("link", { name: /InsightEd/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Discover" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Compare" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /AI Assistant/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Student Ecosystem/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Saved/i })).toBeInTheDocument();

    const toggle = screen.getByRole("button", { name: /Switch to light theme/i });
    fireEvent.click(toggle);
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(screen.getByRole("button", { name: /Switch to dark theme/i })).toBeInTheDocument();
  });

  it("renders BestRecommendationPanel with display/battery evidence, compromises, runner-up comparison, and alternatives", () => {
    render(
      <BestRecommendationPanel
        recommendation={{
          verdict_title: "Best overall choice",
          variant_id: "var-ideapad",
          slug: "lenovo-ideapad-pro-5",
          title: "Lenovo IdeaPad Pro 5",
          variant_label: "32GB · 1024GB",
          brand: "Lenovo",
          price_inr: "98108.80",
          price_source_kind: "converted_international_reference",
          budget_status: {
            status: "within_budget",
            budget_max_inr: "200000.00",
            price_inr: "98108.80",
            delta_inr: "-101891.20",
            over_budget_amount_inr: "0.00",
            over_budget_pct: 0,
            is_reference_price: true,
            label: "Within budget (intl. ref.)",
          },
          match_score: 84.3,
          ranking_score: 82.6,
          evidence_confidence: "high",
          evidence_readiness: "evidence_rich",
          why_it_wins: ["Standout OLED display and strong everyday headroom."],
          display_evidence: {
            summary: '14" · 2880 X 1800 · OLED · 120 Hz · 1100 nits measured/verified',
            measured: true,
            score: 87.1,
            missing: [],
          },
          battery_evidence: {
            summary: "84 Wh capacity (independent runtime not measured)",
            evidence_type: "capacity_supporting_only",
            methodology: "Battery capacity is supporting specification only, not a measured runtime test.",
            score: 78.0,
          },
          advantages: ["Strong display specs (OLED 2880 X 1800)"],
          compromises: [
            "Independent Wi-Fi battery runtime is not measured yet for this exact config (only 84 Wh capacity is verified).",
          ],
          evidence_summary: {
            confidence: "high",
            verified_spec_count: 14,
            total_spec_count: 15,
            review_scope: "exact_config",
            pro_score_label: "Notebookcheck 87/100",
            owner_review_count: 19,
            missing_critical: [],
          },
          runner_up_comparison: {
            variant_id: "var-gram",
            title: "LG Gram 16",
            variant_label: "16GB · 1024GB",
            price_inr: "128960.00",
            why_winner_beats_runner_up: ["Higher display score (87 vs 73)."],
            what_runner_up_does_better: ["Has an independently measured 18.1 h Wi-Fi battery test."],
          },
          priority_alternatives: [
            {
              priority: "Verified measured battery endurance",
              variant_id: "var-gram",
              title: "LG Gram 16",
              price_inr: "128960.00",
              reason: "Independently tested at 18.1 h Wi-Fi surfing (1.20 kg).",
            },
          ],
        }}
      />,
    );

    expect(screen.getByText("Best overall choice")).toBeInTheDocument();
    expect(screen.getByText("Lenovo IdeaPad Pro 5")).toBeInTheDocument();
    expect(screen.getByText("Within budget (intl. ref.)")).toBeInTheDocument();
    expect(screen.getByText("Capacity only (unmeasured)")).toBeInTheDocument();
    expect(screen.getByText(/84 Wh capacity \(independent runtime not measured\)/i)).toBeInTheDocument();
    expect(screen.getByText(/vs\. Runner-up: LG Gram 16/i)).toBeInTheDocument();
    expect(screen.getByText(/Verified measured battery endurance:/i)).toBeInTheDocument();
  });

  it("distinguishes Official Brand Store, Trusted Indian Retailer, and User / Community Ref. badges with dynamic weights", () => {
    const baseItem = {
      product_id: "p1",
      variant_id: "v1",
      slug: "test-laptop",
      title: "Test Laptop 14",
      brand: "ASUS",
      variant_label: "16GB · 1TB",
      model_number: "TEST-14",
      is_demo_seed: false,
      origin: "open_world_discovered",
      specifications: [],
      freshness_tier: "recent_24h",
      price_inr: "149990.00",
      price_notice: null,
      ranking_breakdown: {
        weights: { display: 0.45, battery: 0.35, performance: 0.2 },
        dimensions: { display: 90, battery: 82, performance: 78 },
        verified_attributes: ["display", "battery"],
        missing_attributes: [],
        review_scope: "exact_config" as const,
      },
    };

    const { rerender } = render(
      <UnifiedProductCard
        item={{
          ...baseItem,
          price_state: "live",
          price_source_kind: "official_brand_indian",
          price_provenance: {
            price_source_kind: "official_brand_indian",
            price_label: "Official Brand Store (ASUS India Official Store)",
            source_trust_tier: "official_brand_store",
            source_tier_label: "Official Brand Store",
            is_official_brand: true,
            is_trusted_source: true,
            is_reference_price: false,
            is_international_reference: false,
            is_family_level_price: false,
            match_level: "exact_configuration",
            seller_name: "ASUS India Official Store",
            source_url: "https://in.store.asus.com/test",
            native_price: "149990.00",
            native_currency: "INR",
            fx_rate_to_inr: null,
            fx_source: null,
            fx_observed_at: null,
            note: null,
          },
        }}
        selectedForCompare={false}
        onToggleCompare={() => {}}
      />,
    );
    expect(screen.getByText("Official Brand Store")).toBeInTheDocument();
    expect(screen.getByText(/Source: ASUS India Official Store/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Why it ranked here/i }));
    expect(screen.getByText("(45%)")).toBeInTheDocument();
    expect(screen.getByText("(35%)")).toBeInTheDocument();

    rerender(
      <UnifiedProductCard
        item={{
          ...baseItem,
          price_state: "live",
          price_source_kind: "verified_indian_live",
          price_provenance: {
            price_source_kind: "verified_indian_live",
            price_label: "Verified Indian offer (PrimeABGB India)",
            source_trust_tier: "trusted_indian_retailer",
            source_tier_label: "Trusted Indian Retailer",
            is_official_brand: false,
            is_trusted_source: true,
            is_reference_price: false,
            is_international_reference: false,
            is_family_level_price: false,
            match_level: "exact_configuration",
            seller_name: "PrimeABGB India",
            source_url: "https://www.primeabgb.com/test",
            native_price: "149990.00",
            native_currency: "INR",
            fx_rate_to_inr: null,
            fx_source: null,
            fx_observed_at: null,
            note: null,
          },
        }}
        selectedForCompare={false}
        onToggleCompare={() => {}}
      />,
    );
    expect(screen.getByText("Trusted Indian Retailer · Live")).toBeInTheDocument();

    rerender(
      <UnifiedProductCard
        item={{
          ...baseItem,
          price_state: "community_verified",
          price_source_kind: "community_verified",
          price_provenance: {
            price_source_kind: "community_verified",
            price_label: "Community-verified price",
            source_trust_tier: "community_verified",
            source_tier_label: "User / Community Reference",
            is_official_brand: false,
            is_trusted_source: false,
            is_reference_price: false,
            is_international_reference: false,
            is_family_level_price: false,
            match_level: "exact_configuration",
            seller_name: "Amazon India (User-Confirmed Reference)",
            source_url: "https://www.amazon.in/dp/B0CY2LDT1S",
            native_price: "170000.00",
            native_currency: "INR",
            fx_rate_to_inr: null,
            fx_source: null,
            fx_observed_at: null,
            note: "User-confirmed reference.",
          },
        }}
        selectedForCompare={false}
        onToggleCompare={() => {}}
      />,
    );
    expect(screen.getByText("User / Community Ref.")).toBeInTheDocument();
  });
});
