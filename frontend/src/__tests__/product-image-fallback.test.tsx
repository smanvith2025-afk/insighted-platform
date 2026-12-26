import { describe, expect, it } from "vitest";
import { pickLaptopFallbackUrl, resolveProductImage } from "@/lib/product-image";

describe("3-tier product image fallback", () => {
  it("uses verified primary image when available and not failed", () => {
    const res = resolveProductImage({
      primaryUrl: "https://cdn.example.com/exact.jpg",
      familyUrl: "https://cdn.example.com/family.jpg",
      seed: "p1:v1",
    });
    expect(res.tier).toBe("verified");
    expect(res.src).toBe("https://cdn.example.com/exact.jpg");
    expect(res.badgeLabel).toBeNull();
  });

  it("falls back to family image when primary is null or failed", () => {
    const resNull = resolveProductImage({
      primaryUrl: null,
      familyUrl: "https://cdn.example.com/family.jpg",
      seed: "p1:v2",
    });
    expect(resNull.tier).toBe("family_fallback");
    expect(resNull.badgeLabel).toBe("Family photo");

    const resFailed = resolveProductImage({
      primaryUrl: "https://cdn.example.com/broken.jpg",
      familyUrl: "https://cdn.example.com/family.jpg",
      seed: "p1:v2",
      failedUrls: ["https://cdn.example.com/broken.jpg"],
    });
    expect(resFailed.tier).toBe("family_fallback");
    expect(resFailed.src).toBe("https://cdn.example.com/family.jpg");
  });

  it("falls back to varied local representative SVG when both primary and family fail", () => {
    const res = resolveProductImage({
      primaryUrl: "https://cdn.example.com/broken1.jpg",
      familyUrl: "https://cdn.example.com/broken2.jpg",
      seed: "prod-123:var-456",
      failedUrls: ["https://cdn.example.com/broken1.jpg", "https://cdn.example.com/broken2.jpg"],
    });
    expect(res.tier).toBe("representative_fallback");
    expect(res.src).toMatch(/^\/images\/fallbacks\/laptop-0[1-6]\.svg$/);
    expect(res.badgeLabel).toBe("Representative image");

    const pool = new Set(Array.from({ length: 40 }, (_, i) => pickLaptopFallbackUrl(`laptop-seed-${i}`)));
    expect(pool.size).toBeGreaterThanOrEqual(4);
  });
});
