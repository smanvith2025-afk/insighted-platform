"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ChevronDown, Check, ArrowUpRight } from "lucide-react";
import { ExpandableSection } from "@/components/motion/motion-primitives";
import { formatINR } from "@/lib/format";
import { resolveProductImage } from "@/lib/product-image";
import type { BudgetProximityInfo, BudgetStatusInfo, PriceProvenanceInfo } from "@/lib/discovery-pricing-api";

export interface UnifiedDiscoveryCardData {
  product_id: string;
  variant_id: string;
  slug: string;
  title: string;
  family_slug?: string | null;
  family_name?: string | null;
  brand: string | null;
  variant_label: string;
  model_number: string | null;
  generation_year?: number | null;
  identity_status?: string;
  image_url?: string | null;
  family_image_url?: string | null;
  image_source?: "verified" | "family_fallback" | "none";
  is_demo_seed: boolean;
  origin: string;
  specifications: Array<{
    attr_key: string;
    value_numeric: string | null;
    unit: string | null;
    value_text: string | null;
    is_verified: boolean;
  }>;
  price_state: string;
  freshness_tier: string;
  price_inr: string | null;
  price_source_kind?: string;
  price_provenance?: PriceProvenanceInfo | null;
  secondary_price_reference?: (PriceProvenanceInfo & { price_inr: string; price_state: string }) | null;
  budget_status?: BudgetStatusInfo | null;
  price_unavailable_reason?: string | null;
  budget_proximity?: BudgetProximityInfo | null;
  price_notice: string | null;
  match_score?: number;
  ranking_score?: number;
  evidence_confidence?: "high" | "medium" | "low";
  evidence_score?: number;
  hard_constraints_status?: "satisfied" | "unverified" | "failed";
  sibling_config_count?: number;
  ranking_breakdown?: {
    weights: Record<string, number>;
    dimensions: Record<string, number | null>;
    verified_attributes: string[];
    missing_attributes: string[];
    review_scope: "exact_config" | "family_only" | "none";
    neutral_midpoint?: number;
    note?: string;
  };
  evidence_summary?: {
    verified_spec_count: number;
    total_spec_count: number;
    has_live_or_cached_price: boolean;
    pro_review_count: number;
    pro_review_exact_count?: number;
    pro_review_family_count?: number;
    owner_review_count: number;
    review_scope?: "exact_config" | "family_only" | "none";
  };
  review_summary?: {
    pro_review_count: number;
    pro_review_exact_count?: number;
    pro_review_family_count?: number;
    pro_score_label: string | null;
    pro_score_ratio?: number | null;
    owner_review_count: number;
    topics: string[];
  };
  satisfied_requirements?: string[];
  satisfied_preferences?: string[];
  failed_requirements?: string[];
  unverified_requirements?: string[];
  match_reasons?: string[];
  tradeoffs?: string[];
}

function getCategoryKind(title: string): "laptop" | "caliper" | "calculator" | "mcu" | "generic" {
  const low = title.toLowerCase();
  if (
    /macbook|laptop|thinkpad|zephyrus|loq|victus|inspiron|pavilion|probook|ideapad|vivobook|latitude|dell g15|xps|legion|stealth|katana|prestige|modern|gram|surface|galaxy book|alienware|omen|nitro|predator|swift|aspire|travelmate|zenbook|tuf/.test(
      low,
    )
  ) {
    return "laptop";
  }
  if (low.includes("caliper") || low.includes("micrometer")) return "caliper";
  if (low.includes("calculator") || low.includes("casio")) return "calculator";
  if (low.includes("arduino") || low.includes("esp32") || low.includes("raspberry") || low.includes("stm32")) {
    return "mcu";
  }
  return "generic";
}

function CategorySilhouette({ kind, brand }: { kind: ReturnType<typeof getCategoryKind>; brand: string | null }) {
  return (
    <div
      aria-hidden="true"
      className="flex h-full w-full flex-col items-center justify-center gap-2 text-[var(--text-muted)]"
    >
      {kind === "laptop" ? (
        <svg viewBox="0 0 120 76" className="h-14 w-24 opacity-45" fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="20" y="10" width="80" height="48" rx="4" />
          <path d="M10 60h100l-4 6H14l-4-6z" />
          <line x1="50" y1="58" x2="70" y2="58" strokeWidth="2.2" />
        </svg>
      ) : kind === "caliper" ? (
        <svg viewBox="0 0 120 60" className="h-12 w-24 opacity-45" fill="none" stroke="currentColor" strokeWidth="1.6">
          <path d="M12 24h96v10H12z" />
          <path d="M24 24V10h12v14M24 34v18h8l4-18M56 24V14h16v10" />
        </svg>
      ) : kind === "calculator" ? (
        <svg viewBox="0 0 64 80" className="h-14 w-12 opacity-45" fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="12" y="6" width="40" height="68" rx="5" />
          <rect x="19" y="14" width="26" height="14" rx="2" />
          <circle cx="23" cy="40" r="2.2" /><circle cx="32" cy="40" r="2.2" /><circle cx="41" cy="40" r="2.2" />
          <circle cx="23" cy="51" r="2.2" /><circle cx="32" cy="51" r="2.2" /><circle cx="41" cy="51" r="2.2" />
          <circle cx="23" cy="62" r="2.2" /><circle cx="32" cy="62" r="2.2" /><circle cx="41" cy="62" r="2.2" />
        </svg>
      ) : kind === "mcu" ? (
        <svg viewBox="0 0 96 64" className="h-12 w-20 opacity-45" fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="14" y="14" width="68" height="36" rx="3" />
          <rect x="34" y="22" width="28" height="20" rx="2" />
          <path d="M22 14V8M32 14V8M42 14V8M52 14V8M62 14V8M72 14V8M22 50v6M32 50v6M42 50v6M52 50v6M62 50v6M72 50v6" />
        </svg>
      ) : (
        <svg viewBox="0 0 80 64" className="h-12 w-16 opacity-45" fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="14" y="12" width="52" height="40" rx="4" />
          <path d="M26 32h28M40 20v24" />
        </svg>
      )}
      <span className="font-mono text-[10px] uppercase tracking-widest opacity-60">
        {brand ? `${brand} · Image pending` : "Image pending"}
      </span>
    </div>
  );
}

function priceBadge(
  state: string,
  sourceKind?: string,
  provenance?: PriceProvenanceInfo | null,
): { label: string; style: React.CSSProperties } {
  if (
    sourceKind === "official_brand_indian" ||
    provenance?.is_official_brand ||
    provenance?.source_trust_tier === "official_brand_store"
  ) {
    return {
      label: "Official Brand Store",
      style: { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)", borderColor: "var(--ok-border)" },
    };
  }
  if (sourceKind === "converted_international_reference") {
    return {
      label: "Trusted Lab Intl. Ref.",
      style: { backgroundColor: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--border-subtle)" },
    };
  }
  if (state === "live" || sourceKind === "verified_indian_live") {
    return {
      label: "Trusted Indian Retailer · Live",
      style: { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)", borderColor: "var(--ok-border)" },
    };
  }
  if (state === "community_verified" || sourceKind === "community_verified") {
    return {
      label: "User / Community Ref.",
      style: { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)", borderColor: "var(--warn-border)" },
    };
  }
  if (state === "cached" || sourceKind === "cached_indian_retailer") {
    return {
      label: "Trusted Indian Retailer",
      style: { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)", borderColor: "var(--warn-border)" },
    };
  }
  return {
    label: "Price unavailable",
    style: { backgroundColor: "var(--bg-subtle)", color: "var(--text-muted)", borderColor: "var(--border-subtle)" },
  };
}

function budgetPillStyle(status?: string): React.CSSProperties {
  if (status === "within_budget" || status === "at_budget") {
    return { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)" };
  }
  if (status === "slightly_over_budget") {
    return { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" };
  }
  if (status === "substantially_over_budget") {
    return { backgroundColor: "var(--error-bg)", color: "var(--error-text)" };
  }
  return { backgroundColor: "var(--bg-subtle)", color: "var(--text-muted)" };
}

function evidenceBadge(level?: string): { label: string; style: React.CSSProperties } {
  if (level === "high") {
    return {
      label: "High evidence",
      style: { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)" },
    };
  }
  if (level === "medium") {
    return {
      label: "Medium evidence",
      style: { backgroundColor: "var(--accent-soft)", color: "var(--accent)" },
    };
  }
  return {
    label: "Limited evidence",
    style: { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" },
  };
}

function formatSpecVal(s: UnifiedDiscoveryCardData["specifications"][number]): string {
  return s.value_text ?? `${s.value_numeric ?? ""} ${s.unit ?? ""}`.trim();
}

const PRIORITY_SPEC_KEYS = ["cpu", "gpu", "ram_gb", "storage_gb", "display_inches", "resolution", "refresh_hz", "weight_kg"];

export function UnifiedProductCard({
  item,
  selectedForCompare,
  onToggleCompare,
}: {
  item: UnifiedDiscoveryCardData;
  selectedForCompare: boolean;
  onToggleCompare: (variantId: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [showRanking, setShowRanking] = useState(false);
  const [failedUrls, setFailedUrls] = useState<string[]>([]);

  const kind = getCategoryKind(item.title);
  const prov = item.price_provenance;
  const pBadge = priceBadge(item.price_state, item.price_source_kind, prov);
  const eBadge = evidenceBadge(item.evidence_confidence);
  const verifiedSpecCount = item.specifications.filter((s) => s.is_verified).length;
  const bStat = item.budget_status;
  const showBudgetPill = bStat && bStat.status !== "no_budget_limit" && bStat.status !== "price_unavailable";

  // Order key hardware specs cleanly so CPU/GPU/RAM/Storage scan first
  const orderedSpecs = [...item.specifications].sort((a, b) => {
    const ia = PRIORITY_SPEC_KEYS.indexOf(a.attr_key.toLowerCase());
    const ib = PRIORITY_SPEC_KEYS.indexOf(b.attr_key.toLowerCase());
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });
  const primarySpecs = orderedSpecs.slice(0, 4);
  const extraSpecs = orderedSpecs.slice(4, 14);

  const safeSlug = item.slug && item.slug !== "undefined" ? item.slug : item.product_id;
  const detailHref = `/products/${encodeURIComponent(safeSlug)}?variant=${encodeURIComponent(item.variant_id)}`;
  const configsHref = `/products/${encodeURIComponent(safeSlug)}#configuration`;
  const resolvedImg = resolveProductImage({
    primaryUrl: item.image_url?.startsWith("https://") ? item.image_url : null,
    familyUrl: item.family_image_url?.startsWith("https://") ? item.family_image_url : null,
    seed: `${item.product_id}:${item.variant_id}`,
    failedUrls,
  });
  const isFallbackImg = resolvedImg.tier !== "verified";
  const siblingCount = item.sibling_config_count ?? 0;

  return (
    <article
      className={`group ie-surface flex h-full flex-col justify-between overflow-hidden rounded-xl transition-all duration-200 hover:border-[var(--border-strong)] ${
        selectedForCompare ? "ring-1 ring-[var(--accent)]" : ""
      }`}
    >
      <div>
        {/* Studio Product Image Frame */}
        <Link
          href={detailHref}
          className="relative block aspect-[16/9.5] w-full overflow-hidden border-b border-[var(--border-subtle)]"
          style={{ backgroundColor: resolvedImg.tier === "representative_fallback" ? "#0d1117" : "#ffffff" }}
        >
          {resolvedImg.tier === "representative_fallback" && kind !== "laptop" ? (
            <CategorySilhouette kind={kind} brand={item.brand} />
          ) : (
            <div className={`flex h-full w-full items-center justify-center ${resolvedImg.tier === "representative_fallback" ? "" : "p-4"}`}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={resolvedImg.src}
                alt={`${item.family_name || item.title}${resolvedImg.altSuffix}`}
                onError={() => setFailedUrls((prev) => (prev.includes(resolvedImg.src) ? prev : [...prev, resolvedImg.src]))}
                className={
                  resolvedImg.tier === "representative_fallback"
                    ? "h-full w-full object-cover opacity-95 transition-transform duration-500 ease-out group-hover:scale-[1.03]"
                    : "max-h-full max-w-full object-contain transition-transform duration-500 ease-out group-hover:scale-[1.035]"
                }
              />
            </div>
          )}

          {isFallbackImg && resolvedImg.badgeLabel && (
            <span className="pointer-events-none absolute right-2.5 bottom-2 rounded bg-black/70 px-1.5 py-0.5 font-mono text-[9px] text-white/85 backdrop-blur-sm">
              {resolvedImg.badgeLabel}
            </span>
          )}

          {/* Subtle top metadata badges */}
          <div className="pointer-events-none absolute top-2.5 right-2.5 left-2.5 flex items-center justify-between gap-2">
            {item.generation_year ? (
              <span className="rounded-md border border-black/10 bg-black/70 px-2 py-0.5 font-mono text-[10px] font-medium text-white backdrop-blur-sm">
                {item.generation_year}
              </span>
            ) : (
              <span />
            )}
            {typeof item.match_score === "number" && (
              <span
                title="Requirement fit score (brand-neutral, independent of evidence volume)"
                className="tabular-nums rounded-md border border-black/10 bg-black/75 px-2 py-0.5 font-mono text-[10px] font-semibold text-white backdrop-blur-sm"
              >
                Fit {Math.round(item.match_score)}/100
              </span>
            )}
          </div>
        </Link>

        <div className="space-y-3.5 p-4">
          {/* Brand, Origin & Title */}
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
              {item.brand && (
                <span className="font-semibold uppercase tracking-wider text-[var(--accent)]">
                  {item.brand}
                </span>
              )}
              <span className="text-[var(--border-strong)]">·</span>
              <span className="text-[var(--text-muted)]">
                {item.is_demo_seed ? "Starter catalogue" : "Discovered"}
              </span>
              {item.identity_status === "uncertain" && (
                <span
                  className="rounded px-1.5 py-0.5 font-medium"
                  style={{ backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" }}
                >
                  Uncertain ID
                </span>
              )}
              {siblingCount > 0 && (
                <Link
                  href={configsHref}
                  className="ml-auto font-medium text-[var(--accent)] hover:underline"
                >
                  +{siblingCount} config{siblingCount === 1 ? "" : "s"}
                </Link>
              )}
            </div>
            <h3 className="text-[15px] font-semibold leading-snug tracking-tight text-[var(--text-primary)]">
              <Link href={detailHref} className="transition-colors hover:text-[var(--accent)]">
                {item.family_name || item.title}
              </Link>
            </h3>
            <p className="line-clamp-1 text-xs text-[var(--text-secondary)]">
              {item.variant_label}
              {item.model_number && !item.variant_label.includes(item.model_number)
                ? ` · ${item.model_number}`
                : ""}
            </p>
          </div>

          {/* Price + Honest Evidence Row */}
          <div className="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div className="tabular-nums font-mono text-[16px] font-semibold tracking-tight text-[var(--text-primary)]">
                {item.price_inr !== null ? formatINR(Number(item.price_inr)) : "Price unavailable"}
              </div>
              <span
                style={pBadge.style}
                className="rounded-md border px-2 py-0.5 text-[10px] font-medium"
              >
                {pBadge.label}
              </span>
            </div>
            {prov?.seller_name && (
              <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10px] text-[var(--text-muted)]">
                {prov.source_url?.startsWith("https://") ? (
                  <a
                    href={prov.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-0.5 truncate hover:text-[var(--accent)] hover:underline"
                  >
                    Source: {prov.seller_name}
                    <ArrowUpRight className="h-2.5 w-2.5 shrink-0" aria-hidden="true" />
                  </a>
                ) : (
                  <span className="truncate">Source: {prov.seller_name}</span>
                )}
              </div>
            )}
            {item.secondary_price_reference && (
              <div className="text-[10px] text-[var(--text-muted)]">
                Also: {formatINR(Number(item.secondary_price_reference.price_inr))} (
                {item.secondary_price_reference.source_tier_label ?? "Intl. ref."})
              </div>
            )}
            {(prov?.is_international_reference && prov.native_price && prov.native_currency) || showBudgetPill ? (
              <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10px]">
                {prov?.is_international_reference && prov.native_price && prov.native_currency ? (
                  <span className="text-[var(--text-muted)]">
                    Ref: {Number(prov.native_price).toLocaleString()} {prov.native_currency}
                    {prov.is_family_level_price ? " · family" : ""}
                  </span>
                ) : (
                  <span />
                )}
                {showBudgetPill && (
                  <span
                    style={budgetPillStyle(bStat.status)}
                    className="rounded px-1.5 py-0.5 font-medium"
                  >
                    {bStat.label}
                  </span>
                )}
              </div>
            ) : null}
            {item.price_inr === null && (item.price_unavailable_reason || item.budget_proximity) && (
              <div className="space-y-1 border-t border-[var(--border-subtle)] pt-2 text-[10px] leading-snug">
                {item.price_unavailable_reason && (
                  <p className="text-[var(--text-muted)]">{item.price_unavailable_reason}</p>
                )}
                {item.budget_proximity && (
                  <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-1">
                      <span className="font-semibold text-[var(--text-primary)]">
                        {item.budget_proximity.outcome}
                      </span>
                      <span className="text-[9px] font-medium text-[var(--text-muted)]">
                        {item.budget_proximity.label}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[10px] text-[var(--text-muted)]">
                      {item.budget_proximity.explanation}
                    </p>
                  </div>
                )}
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2 text-[11px] text-[var(--text-muted)]">
              <span className="truncate">
                {item.review_summary?.pro_score_label
                  ? `★ ${item.review_summary.pro_score_label}`
                  : item.review_summary && item.review_summary.pro_review_count > 0
                    ? `${item.review_summary.pro_review_count} pro review(s)`
                    : "Pro reviews: not yet researched"}
                {item.review_summary && item.review_summary.owner_review_count > 0
                  ? ` · ${item.review_summary.owner_review_count} owner`
                  : ""}
              </span>
              <span
                style={eBadge.style}
                className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium"
              >
                {eBadge.label}
              </span>
            </div>
          </div>

          {/* Key Specs Grid */}
          <div className="space-y-1.5 text-xs">
            <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
              <span className="tabular-nums">
                {verifiedSpecCount} verified / {item.specifications.length} specs
              </span>
              {extraSpecs.length > 0 && (
                <button
                  type="button"
                  onClick={() => setExpanded((v) => !v)}
                  className="inline-flex items-center gap-0.5 font-medium text-[var(--accent)] hover:underline"
                >
                  {expanded ? "Less" : "More specs"}
                  <ChevronDown
                    className={`h-3 w-3 transition-transform duration-200 ${expanded ? "rotate-180" : ""}`}
                    aria-hidden="true"
                  />
                </button>
              )}
            </div>

            {primarySpecs.length > 0 && (
              <div className="grid grid-cols-2 gap-1.5">
                {primarySpecs.map((s) => (
                  <div
                    key={s.attr_key}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-1.5"
                  >
                    <div className="text-[10px] capitalize text-[var(--text-muted)]">
                      {s.attr_key.replace(/_/g, " ")}
                    </div>
                    <div className="truncate text-[11px] font-medium text-[var(--text-primary)]">
                      {formatSpecVal(s)}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <ExpandableSection isOpen={expanded && extraSpecs.length > 0}>
              <div className="flex flex-wrap gap-1.5 pt-1.5">
                {extraSpecs.map((s) => (
                  <span
                    key={s.attr_key}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[10px] text-[var(--text-secondary)]"
                  >
                    {s.attr_key.replace(/_/g, " ")}:{" "}
                    <strong className="font-medium text-[var(--text-primary)]">
                      {formatSpecVal(s)}
                    </strong>
                  </span>
                ))}
              </div>
            </ExpandableSection>
          </div>

          {/* Why it matches & Trade-offs */}
          {(item.match_reasons?.length || item.tradeoffs?.length) ? (
            <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
              {item.match_reasons && item.match_reasons.length > 0 && (
                <ul className="space-y-1 text-[11px] leading-snug text-[var(--text-secondary)]">
                  {item.match_reasons.slice(0, 2).map((r, i) => (
                    <li key={i} className="flex items-start gap-1.5">
                      <Check
                        className="mt-0.5 h-3 w-3 shrink-0"
                        style={{ color: "var(--ok-text)" }}
                        aria-hidden="true"
                      />
                      <span>{r}</span>
                    </li>
                  ))}
                </ul>
              )}
              {item.tradeoffs && item.tradeoffs.length > 0 && (
                <ul className="space-y-1 text-[11px] leading-snug text-[var(--text-muted)]">
                  {item.tradeoffs.slice(0, 2).map((t, i) => (
                    <li key={i} className="flex items-start gap-1.5">
                      <span
                        aria-hidden="true"
                        className="mt-1.5 h-1 w-1 shrink-0 rounded-full"
                        style={{ backgroundColor: "var(--warn-text)" }}
                      />
                      <span>{t}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}

          {/* Transparent Ranking Breakdown */}
          {item.ranking_breakdown && (
            <div className="border-t border-[var(--border-subtle)] pt-2.5">
              <button
                type="button"
                aria-expanded={showRanking}
                onClick={() => setShowRanking((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--accent)]"
              >
                {showRanking ? "Hide ranking breakdown" : "Why it ranked here"}
                <ChevronDown
                  className={`h-3 w-3 transition-transform duration-200 ${showRanking ? "rotate-180" : ""}`}
                  aria-hidden="true"
                />
              </button>
              <ExpandableSection isOpen={showRanking}>
                <div className="mt-2 space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 text-[11px] text-[var(--text-secondary)]">
                  <div className="grid grid-cols-2 gap-x-3 gap-y-1">
                    {Object.entries(item.ranking_breakdown.dimensions).map(([dim, val]) => {
                      const wt = item.ranking_breakdown?.weights?.[dim];
                      const wtPct = typeof wt === "number" && wt > 0 ? Math.round(wt * 100) : null;
                      return (
                        <div key={dim} className="flex items-center justify-between gap-2">
                          <span className="capitalize text-[var(--text-muted)]">
                            {dim.replace(/_/g, " ")}
                            {wtPct !== null ? (
                              <span className="ml-1 font-mono text-[9px] opacity-75">({wtPct}%)</span>
                            ) : null}
                          </span>
                          <span className="tabular-nums font-mono text-[var(--text-primary)]">
                            {val === null ? "Unknown" : `${Math.round(val)}/100`}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                  {item.failed_requirements && item.failed_requirements.length > 0 && (
                    <div style={{ color: "var(--warn-text)" }}>
                      Failed: {item.failed_requirements.join(" · ")}
                    </div>
                  )}
                  {item.unverified_requirements && item.unverified_requirements.length > 0 && (
                    <div className="text-[var(--text-muted)]">
                      Unverified: {item.unverified_requirements.join(" · ")}
                    </div>
                  )}
                  <div className="text-[10px] leading-relaxed text-[var(--text-muted)]">
                    Review scope:{" "}
                    {item.ranking_breakdown.review_scope === "exact_config"
                      ? "Exact configuration"
                      : item.ranking_breakdown.review_scope === "family_only"
                        ? "Family-level only"
                        : "None yet"}
                    . Missing attributes stay neutral (50/100).
                  </div>
                </div>
              </ExpandableSection>
            </div>
          )}
        </div>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-2 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3">
        <button
          type="button"
          onClick={() => onToggleCompare(item.variant_id)}
          aria-pressed={selectedForCompare}
          className={`flex-1 rounded-lg border px-3 py-2 text-xs font-medium transition-colors ${
            selectedForCompare
              ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
              : "border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
          }`}
        >
          {selectedForCompare ? "✓ Selected to compare" : "+ Compare"}
        </button>
        <Link
          href={detailHref}
          className="ie-btn-primary inline-flex flex-1 items-center justify-center gap-1 rounded-lg px-3 py-2 text-xs"
        >
          View details
          <ArrowUpRight className="h-3 w-3 opacity-75" aria-hidden="true" />
        </Link>
      </div>
    </article>
  );
}
