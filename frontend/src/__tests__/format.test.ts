import { describe, expect, it } from "vitest";
import { describePriceState, formatINR } from "@/lib/format";

describe("formatINR", () => {
  it("formats Indian rupee amounts with en-IN grouping", () => {
    expect(formatINR(124999)).toBe("₹1,24,999");
    expect(formatINR(740.5)).toBe("₹740.50");
  });
});

describe("describePriceState", () => {
  it("keeps live, cached, community_verified, and unavailable distinct", () => {
    expect(describePriceState("live")).toBe("Live");
    expect(describePriceState("cached")).toBe("Cached");
    expect(describePriceState("community_verified")).toBe("Community Verified");
    expect(describePriceState("unavailable")).toBe("Unavailable");
  });
});
