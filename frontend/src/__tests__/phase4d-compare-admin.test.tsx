import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import AdminDataQualityPage from "@/app/admin/data-quality/page";
import AdminProvidersPage from "@/app/admin/providers/page";
import ComparePage from "@/app/compare/page";

let mockUser: { id: string; role: string; verification_status: string } | null = null;

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams("ids=var-1,var-2"),
}));

vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({ user: mockUser, loading: false, logout: vi.fn() }),
}));

vi.mock("@/lib/discovery-pricing-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/discovery-pricing-api")>();
  return {
    ...actual,
    compareVariantsFull: vi.fn().mockResolvedValue({
      data: {
        workload: "all_round",
        budget_cap_inr: null,
        headers: [
          {
            variant_id: "var-1",
            slug: "mitutoyo-150mm-caliper",
            product_title: "Mitutoyo 150mm Caliper",
            variant_label: "150mm Digital",
            brand_name: "Mitutoyo",
            generation_year: null,
            model_number: "500-196-30",
            has_spec_conflict: false,
            match_score: 78.5,
            evidence_confidence: "high",
            spec_completeness_pct: 70.0,
            critical_missing: [],
            hard_constraints_status: "satisfied",
            price_inr: null,
            price_state: "unavailable",
            seller_url: null,
            review_coverage_state: "no_reviews_found",
            category_counts: { professional: 0, community: 0, retailer: 0, owner_verified: 0 },
            recurring_strengths: [],
            recurring_complaints: [],
            conflicting_findings: [],
          },
          {
            variant_id: "var-2",
            slug: "mitutoyo-200mm-caliper",
            product_title: "Mitutoyo 200mm Caliper",
            variant_label: "200mm Digital",
            brand_name: "Mitutoyo",
            generation_year: null,
            model_number: null,
            has_spec_conflict: false,
            match_score: 74.0,
            evidence_confidence: "medium",
            spec_completeness_pct: 60.0,
            critical_missing: ["battery_wh"],
            hard_constraints_status: "satisfied",
            price_inr: null,
            price_state: "unavailable",
            seller_url: null,
            review_coverage_state: "no_reviews_found",
            category_counts: { professional: 0, community: 0, retailer: 0, owner_verified: 0 },
            recurring_strengths: [],
            recurring_complaints: [],
            conflicting_findings: [],
          },
        ],
        sections: [
          {
            section: "Dimensions",
            rows: [
              {
                attr_key: "range_mm",
                label: "Measuring Range",
                has_difference: true,
                cells: [
                  { variant_id: "var-1", value: "150 mm", state: "verified" },
                  { variant_id: "var-2", value: "200 mm", state: "verified" },
                ],
              },
            ],
          },
        ],
        verdict: {
          status: "evidence_backed",
          summary: "For all round, Mitutoyo 150mm Caliper (150mm Digital) leads with Fit 78.5/100.",
          recommended_variant_id: "var-1",
          recommended_title: "Mitutoyo 150mm Caliper (150mm Digital)",
          why_recommended: ["Exact specification match"],
          other_strengths: { "var-2": ["Larger measuring range"] },
          uncertainties: ["Live INR price unavailable."],
          missing_fields_that_could_change_verdict: ["battery_wh"],
        },
        research_triggered: {},
      },
      meta: {},
    }),
    compareVariantSpecs: vi.fn().mockResolvedValue({
      data: {
        variants: [
          {
            id: "var-1",
            product_id: "p1",
            product_title: "Mitutoyo 150mm Caliper",
            brand_name: "Mitutoyo",
            variant_label: "150mm Digital",
            model_number: "500-196-30",
            mpn_or_isbn: "500-196-30",
            region_code: "IN",
            sku_fingerprint: "abc123",
            is_demo_seed: true,
          },
          {
            id: "var-2",
            product_id: "p2",
            product_title: "Mitutoyo 200mm Caliper",
            brand_name: "Mitutoyo",
            variant_label: "200mm Digital",
            model_number: null,
            mpn_or_isbn: null,
            region_code: "IN",
            sku_fingerprint: "def456",
            is_demo_seed: true,
          },
        ],
        attribute_rows: [
          {
            attr_key: "range_mm",
            label: "Measuring Range",
            unit: "mm",
            all_equal: false,
            values: [
              { variant_id: "var-1", display_value: "150 mm", is_verified: true, source_type: "admin_curated" },
              { variant_id: "var-2", display_value: "200 mm", is_verified: true, source_type: "admin_curated" },
            ],
          },
        ],
        unverified_warnings: [],
      },
      meta: {},
    }),
    compareVariantOffers: vi.fn().mockResolvedValue({
      data: {
        variant_id: "var-1",
        winners: { cheapest: null, best_value: null, most_reliable: null, within_budget: null },
        lowest_base_price_unconfirmed_shipping: null,
        ineligible_reasons: {},
        active_new_offers: [],
        refurbished_and_used: [],
        stale_offers: [],
        excluded_anomaly_offers: [],
        weights_used: {},
        notices: [],
      },
      meta: {},
    }),
    getVariantReviews: vi.fn().mockResolvedValue({
      data: {
        variant_id: "var-1",
        review_count: 0,
        student_experience_count: 0,
        endorsement_counts: { recommended: 0, conditional: 0, avoid: 0 },
        failure_reports_count: 0,
        average_months_owned: null,
        reviews: [],
        student_experiences: [],
        brand_reliability: null,
        trust_notice: "Zero fabricated reviews.",
      },
      meta: {},
    }),
    adminListProviders: vi.fn().mockResolvedValue({
      data: [
        {
          id: "prov-1",
          provider_key: "digikey_v4",
          display_name: "Digi-Key v4",
          provider_tier: "tier1_free",
          source_type: "official_api",
          is_enabled: false,
          requires_paid_approval: false,
          credentials_env_prefix: "DIGIKEY_",
          credentials_configured: false,
          base_url: "https://api.digikey.com",
          allowed_hosts: ["api.digikey.com"],
          rpm_limit: 60,
          rpm_used: 0,
          daily_quota_limit: 1000,
          daily_quota_cap: 950,
          daily_quota_used: 0,
          live_ttl_minutes: 15,
          sync_interval_minutes: null,
          circuit_state: "closed",
          circuit_opened_at: null,
          last_success_at: null,
          last_error_at: null,
          last_error_code: null,
          updated_at: "2026-12-25T00:00:00Z",
        },
      ],
      meta: {},
    }),
    listDiscoverySources: vi.fn().mockResolvedValue({
      data: [
        {
          source_key: "open_icecat",
          display_name: "Open Icecat",
          source_category: "open_catalog",
          permission_status: "permitted",
          activation_status: "enabled",
          allowed_hosts: ["live.icecat.biz"],
        },
      ],
      meta: {},
    }),
    adminListSyncRuns: vi.fn().mockResolvedValue({ data: [], meta: {} }),
    adminGetDataQualitySummary: vi.fn().mockResolvedValue({
      data: {
        measured_at: "2026-12-25T17:00:00Z",
        measurement_basis: "Direct PostgreSQL aggregate counts.",
        products_total: 168,
        products_demo_seed: 168,
        products_open_world: 0,
        variants_total: 178,
        variants_demo_seed: 178,
        variants_open_world: 0,
        variants_with_model_number: 20,
        variants_with_mpn_or_isbn: 0,
        variants_with_gtin: 0,
        specifications_total: 300,
        specifications_verified: 300,
        specifications_conflicted: 0,
        mappings_by_status: {},
        conflicts_by_status: {},
        conflicts_pending_by_type: {},
        active_offers_total: 0,
        active_offers_anomaly_flagged: 0,
        active_offers_by_price_state: {},
        reviews_total: 0,
        review_assessments_by_label: {},
        student_experiences_total: 0,
      },
      meta: {},
    }),
    getDiscoveryCoverage: vi.fn().mockResolvedValue({
      data: {
        canonical_products_total: 168,
        canonical_products_demo_seed: 168,
        canonical_products_open_world: 0,
        canonical_variants_total: 178,
        canonical_variants_open_world: 0,
        quarantined_candidates: 0,
        sources_by_activation_status: { enabled: 4, disabled: 23 },
        open_world_brand_coverage: {},
        active_offer_price_tiers_inr: {},
        observability_metrics: {},
      },
      meta: {},
    }),
    adminListQuarantine: vi.fn().mockResolvedValue({ data: [], meta: {} }),
    adminListConflicts: vi.fn().mockResolvedValue({ data: [], meta: {} }),
  };
});

describe("Phase 4D compare & admin screens", () => {
  it("renders aligned side-by-side comparison with differences highlighted", async () => {
    mockUser = null;
    render(<ComparePage />);
    await waitFor(() => {
      expect(screen.getByText("Mitutoyo 150mm Caliper")).toBeInTheDocument();
      expect(screen.getByText("Measuring Range")).toBeInTheDocument();
      expect(screen.getByText("Differs")).toBeInTheDocument();
      expect(screen.getByText("150 mm")).toBeInTheDocument();
      expect(screen.getByText("200 mm")).toBeInTheDocument();
    });
    // Verify expandable comparison category header collapses and re-expands
    const toggleBtn = screen.getByRole("button", { name: /Dimensions/i });
    fireEvent.click(toggleBtn);
    expect(toggleBtn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggleBtn);
    expect(toggleBtn).toHaveAttribute("aria-expanded", "true");
  });

  it("blocks non-admin access on /admin/providers", () => {
    mockUser = { id: "u1", role: "student", verification_status: "email_verified" };
    render(<AdminProvidersPage />);
    expect(screen.getByText("Access restricted")).toBeInTheDocument();
  });

  it("renders provider table without secrets for platform_admin", async () => {
    mockUser = { id: "a1", role: "platform_admin", verification_status: "email_verified" };
    render(<AdminProvidersPage />);
    await waitFor(() => {
      expect(screen.getByText("Digi-Key v4")).toBeInTheDocument();
      expect(screen.getByText("Open Icecat")).toBeInTheDocument();
      expect(screen.getByText(/Creds: Not set/)).toBeInTheDocument();
    });
  });

  it("renders directly measured metrics on /admin/data-quality", async () => {
    mockUser = { id: "a1", role: "platform_admin", verification_status: "email_verified" };
    render(<AdminDataQualityPage />);
    await waitFor(() => {
      expect(screen.getByText("168")).toBeInTheDocument();
      expect(screen.getByText("178")).toBeInTheDocument();
      expect(screen.getByText(/Direct PostgreSQL aggregate counts/)).toBeInTheDocument();
    });
  });
});
