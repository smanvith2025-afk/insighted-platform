import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ResearchProgressPanel } from "@/components/discovery/research-progress-panel";
import type { UnifiedDiscoveryResponse } from "@/lib/discovery-pricing-api";

describe("ResearchProgressPanel", () => {
  it("shows active genuine research stages while loading without fake percentages", () => {
    render(<ResearchProgressPanel loading={true} metaInfo={null} results={[]} />);
    expect(
      screen.getByText("Researching across catalogue and authorized live sources…"),
    ).toBeInTheDocument();
    expect(screen.getByText("Discovering products")).toBeInTheDocument();
    expect(screen.getByText("Evaluating evidence & ranking")).toBeInTheDocument();
    expect(screen.queryByText(/100%/)).not.toBeInTheDocument();
  });

  it("summarizes real backend telemetry and expands the source log", () => {
    const meta: UnifiedDiscoveryResponse = {
      job_id: "job-1",
      status: "partial",
      cache_hit: false,
      search_summary: "Showing 1 product.",
      applied_features: [],
      budget_resolution: {
        applied_max_inr: null,
        applied_min_inr: null,
        query_extracted_max_inr: null,
        source: "none",
        explanation: "",
      },
      query_intent: {},
      unified_results: [],
      source_status_summary: [
        { source_key: "notebookcheck_catalog", status: "succeeded", candidates_extracted: 4 },
        { source_key: "reddit_public_json", status: "restricted", candidates_extracted: 0 },
      ],
    };
    render(
      <ResearchProgressPanel
        loading={false}
        metaInfo={meta}
        results={[
          {
            product_id: "p1",
            variant_id: "v1",
            slug: "lenovo-loq-15",
            title: "Lenovo LOQ 15",
            brand: "Lenovo",
            variant_label: "RTX 4050",
            model_number: null,
            is_demo_seed: false,
            origin: "open_world_discovered",
            specifications: [
              { attr_key: "cpu", value_numeric: null, unit: null, value_text: "i5-13450HX", is_verified: true },
            ],
            price_state: "cached",
            freshness_tier: "recent",
            price_inr: "78990.00",
            price_notice: null,
            review_summary: {
              pro_review_count: 1,
              pro_score_label: "86/100",
              owner_review_count: 2,
              topics: [],
            },
          },
        ]}
      />,
    );
    expect(screen.getByText(/Research summary/i)).toBeInTheDocument();
    expect(screen.getByText(/1 responded/i)).toBeInTheDocument();
    expect(screen.getByText(/1 unavailable\/restricted/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Inspect sources/i }));
    expect(screen.getByText("Notebookcheck")).toBeInTheDocument();
    expect(screen.getByText("succeeded (4)")).toBeInTheDocument();
    expect(screen.getByText("restricted")).toBeInTheDocument();
  });
});
