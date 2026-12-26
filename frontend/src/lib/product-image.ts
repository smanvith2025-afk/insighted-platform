/**
 * Resilient 3-tier product image fallback helper.
 *
 * 1. Exact verified configuration image (`primary_image_url` / `image_url`)
 * 2. Verified same-product / same-family image (`family_image_url`)
 * 3. Deterministic varied local studio fallback (never persisted to DB, clearly labelled)
 */

const LAPTOP_FALLBACK_POOL: readonly string[] = [
  "/images/fallbacks/laptop-01.svg",
  "/images/fallbacks/laptop-02.svg",
  "/images/fallbacks/laptop-03.svg",
  "/images/fallbacks/laptop-04.svg",
  "/images/fallbacks/laptop-05.svg",
  "/images/fallbacks/laptop-06.svg",
];

function hashSeed(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

export type ResolvedImageTier = "verified" | "family_fallback" | "representative_fallback";

export interface ResolvedProductImage {
  src: string;
  tier: ResolvedImageTier;
  badgeLabel: string | null;
  altSuffix: string;
}

export function pickLaptopFallbackUrl(seed: string): string {
  const idx = hashSeed(seed || "insighted") % LAPTOP_FALLBACK_POOL.length;
  return LAPTOP_FALLBACK_POOL[idx] ?? "/images/fallbacks/laptop-01.svg";
}

export function resolveProductImage({
  primaryUrl,
  familyUrl,
  seed,
  failedUrls = [],
}: {
  primaryUrl?: string | null;
  familyUrl?: string | null;
  seed: string;
  failedUrls?: readonly string[];
}): ResolvedProductImage {
  const failed = new Set(failedUrls.filter(Boolean));
  const cleanPrimary = (primaryUrl ?? "").trim();
  if (cleanPrimary && !failed.has(cleanPrimary)) {
    return {
      src: cleanPrimary,
      tier: "verified",
      badgeLabel: null,
      altSuffix: "",
    };
  }
  const cleanFamily = (familyUrl ?? "").trim();
  if (cleanFamily && !failed.has(cleanFamily)) {
    return {
      src: cleanFamily,
      tier: "family_fallback",
      badgeLabel: "Family photo",
      altSuffix: " (same product family photo)",
    };
  }
  return {
    src: pickLaptopFallbackUrl(seed),
    tier: "representative_fallback",
    badgeLabel: "Representative image",
    altSuffix: " (representative fallback image)",
  };
}
