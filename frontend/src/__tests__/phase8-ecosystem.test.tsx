import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import GroupsPage from "@/app/groups/page";
import LabsPage from "@/app/labs/page";
import MarketplacePage from "@/app/marketplace/page";
import RentalsPage from "@/app/rentals/page";

vi.mock("@/lib/ecosystem-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/ecosystem-api")>();
  return {
    ...actual,
    searchMarketplaceListings: vi.fn().mockResolvedValue({
      data: [
        {
          id: "mkt-1",
          title: "Used Mitutoyo 150mm Caliper",
          description: "Lightly used",
          listing_type: "sale_used",
          condition_grade: "A",
          price_inr: "3800.00",
          price_source_label: "student_listed",
          brand_name: "Mitutoyo",
          model_number: "500-196-30",
          defects_notes: null,
          purchase_date: null,
          warranty_status: "expired",
          warranty_evidence_note: null,
          coarse_location: "Hostel Block A",
          image_urls: [],
          status: "available",
          moderation_status: "approved",
          suspicion_flags: [],
          college_id: "c1",
          college_name: "Sample College",
          category_id: "cat1",
          category_name: "Instruments",
          variant_id: null,
          product_slug: null,
          product_title: null,
          retail_price_inr: "5200.00",
          retail_price_state: "cached",
          seller_display_name: "Rohan S.",
          seller_verification_status: "email_verified",
          is_saved: false,
          is_owner: false,
          created_at: new Date().toISOString(),
          custodial_notice: "Non-custodial.",
        },
      ],
      meta: { total: 1 },
    }),
    searchRentals: vi.fn().mockResolvedValue({
      data: [
        {
          id: "rent-1",
          listing_id: "l-1",
          title: "Casio fx-991CW Rental",
          description: null,
          condition_grade: "A",
          brand_name: "Casio",
          model_number: "fx-991CW",
          coarse_location: "Main Gate",
          college_id: "c1",
          college_name: "Sample College",
          category_id: "cat1",
          category_name: "Calculators",
          variant_id: null,
          product_slug: null,
          retail_price_inr: null,
          retail_price_state: "unavailable",
          hourly_rate_inr: null,
          daily_rate_inr: "100.00",
          weekly_rate_inr: null,
          semester_rate_inr: null,
          deposit_inr: "300.00",
          available_from: "2026-12-25",
          available_until: "2027-01-25",
          terms_text: null,
          cancellation_hours_notice: 24,
          is_available: true,
          owner_display_name: "Priya K.",
          owner_verification_status: "email_verified",
          is_owner: false,
          custodial_notice: "Non-custodial.",
        },
      ],
      meta: { total: 1 },
    }),
    searchLabEquipment: vi.fn().mockResolvedValue({
      data: [
        {
          id: "lab-1",
          college_id: "c1",
          college_name: "Sample College",
          variant_id: null,
          product_slug: null,
          name: "Rigol DS1054Z Oscilloscope",
          category: "oscilloscope",
          asset_type: "bench_instrument",
          manufacturer: "Rigol",
          model_number: "DS1054Z",
          specifications_json: {},
          location: "ECE Lab 204",
          operating_condition: "operational",
          maintenance_status: "clear",
          usage_requirements: null,
          safety_prerequisites: ["Electrical briefing"],
          booking_restrictions: null,
          max_weekly_hours_per_student: 4,
          requires_approval: true,
          is_active: true,
        },
      ],
      meta: { total: 1 },
    }),
    searchGroupBuys: vi.fn().mockResolvedValue({
      data: [
        {
          id: "grp-1",
          title: "ESP32 IoT Batch Order",
          description: null,
          college_id: "c1",
          college_name: "Sample College",
          variant_id: null,
          product_slug: null,
          product_title: null,
          model_number: null,
          retail_price_inr: null,
          retail_price_state: "unavailable",
          bom_items: [],
          moq: 5,
          max_participants: 20,
          participant_count: 3,
          total_pledged_quantity: 3,
          progress_pct: 60,
          estimated_unit_price_inr: "450.00",
          confirmed_quote_price_inr: null,
          price_confirmed: false,
          quote_seller_name: null,
          quote_provenance_note: null,
          max_contribution_inr: null,
          invite_code: "GRP-ABCD1234",
          deadline_at: new Date().toISOString(),
          status: "recruiting",
          is_creator: false,
          is_member: false,
          my_pledge_quantity: null,
          custodial_notice: "Non-custodial.",
        },
      ],
      meta: { total: 1 },
    }),
  };
});

describe("Phase 8 Student Ecosystem UI", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders marketplace with honest student-listed vs retail price distinction", async () => {
    render(<MarketplacePage />);
    expect(await screen.findByText(/Used Mitutoyo 150mm Caliper/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Student-listed/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Non-custodial notice/i)).toBeInTheDocument();
  });

  it("renders rentals with non-custodial disclosure", async () => {
    render(<RentalsPage />);
    expect(await screen.findByText(/Casio fx-991CW Rental/i)).toBeInTheDocument();
    expect(screen.getByText(/does not hold deposits/i)).toBeInTheDocument();
  });

  it("renders lab equipment directory with safety prerequisite badge", async () => {
    render(<LabsPage />);
    expect(await screen.findByText(/Rigol DS1054Z Oscilloscope/i)).toBeInTheDocument();
    expect(screen.getByText(/Safety ack required/i)).toBeInTheDocument();
  });

  it("renders group purchases distinguishing unconfirmed estimates", async () => {
    render(<GroupsPage />);
    expect(await screen.findByText(/ESP32 IoT Batch Order/i)).toBeInTheDocument();
    expect(screen.getByText(/Estimated only/i)).toBeInTheDocument();
  });
});
