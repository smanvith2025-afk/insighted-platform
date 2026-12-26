import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { UnifiedProductCard, type UnifiedDiscoveryCardData } from "@/components/discovery/unified-product-card";

vi.mock("next/link", () => ({
  default: ({ children, href, ...props }: { children: React.ReactNode; href: string }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));

const BASE_UNPRICED: UnifiedDiscoveryCardData = {
  product_id: "p1",
  variant_id: "v1",
  slug: "lenovo-test",
  title: "Lenovo TestBook 14",
  brand: "Lenovo",
  variant_label: "Ultra 7 · 32GB · 1TB",
  model_number: "TB14G1",
  is_demo_seed: false,
  origin: "open_world",
  specifications: [
    { attr_key: "cpu", value_numeric: null, unit: null, value_text: "Core Ultra 7", is_verified: true },
  ],
  price_state: "unavailable",
  freshness_tier: "unavailable",
  price_inr: null,
  price_notice: null,
  price_unavailable_reason: "Specifications and reviews were discovered, but no verified price was found.",
  budget_proximity: {
    outcome: "Likely within budget",
    label: "AI estimate — not a verified price",
    explanation: "Based on comparable configurations in this product family. Actual price unavailable.",
    evidence_count: 2,
  },
};

describe("Unpriced card AI budget proximity & unavailable reason", () => {
  it("renders unavailable reason and labelled AI budget proximity without inventing INR prices", () => {
    render(
      <UnifiedProductCard item={BASE_UNPRICED} selectedForCompare={false} onToggleCompare={() => {}} />,
    );
    expect(screen.getAllByText("Price unavailable").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Likely within budget")).toBeInTheDocument();
    expect(screen.getByText("AI estimate — not a verified price")).toBeInTheDocument();
    expect(
      screen.getByText("Specifications and reviews were discovered, but no verified price was found."),
    ).toBeInTheDocument();
  });
});
