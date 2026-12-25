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
});
