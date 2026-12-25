"use client";

import React, { useState } from "react";
import Link from "next/link";
import { formatINR } from "@/lib/format";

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
  price_notice: string | null;
  match_score?: number;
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

function getCategoryVisual(title: string): { icon: string; tone: string } {
  const low = title.toLowerCase();
  if (
    low.includes("macbook") ||
    low.includes("laptop") ||
    low.includes("thinkpad") ||
    low.includes("zephyrus") ||
    low.includes("loq") ||
    low.includes("victus") ||
    low.includes("inspiron") ||
    low.includes("pavilion") ||
    low.includes("probook") ||
    low.includes("ideapad") ||
    low.includes("vivobook") ||
    low.includes("latitude") ||
    low.includes("dell g15") ||
    low.includes("xps") ||
    low.includes("legion")
  ) {
    return { icon: "LT", tone: "from-sky-500/20 to-indigo-500/10 text-sky-400" };
  }
  if (low.includes("caliper") || low.includes("micrometer")) return { icon: "TM", tone: "from-emerald-500/20 to-teal-500/10 text-emerald-400" };
  if (low.includes("calculator") || low.includes("casio")) return { icon: "SC", tone: "from-violet-500/20 to-fuchsia-500/10 text-violet-400" };
  if (low.includes("arduino") || low.includes("esp32") || low.includes("raspberry") || low.includes("stm32")) return { icon: "MC", tone: "from-amber-500/20 to-orange-500/10 text-amber-400" };
  return { icon: "IE", tone: "from-slate-500/20 to-sky-500/10 text-[var(--accent)]" };
}

function priceBadge(state: string): { label: string; style: string } {
  if (state === "live") return { label: "Verified live", style: "bg-[var(--ok-bg)] text-[var(--ok-text)]" };
  if (state === "cached") return { label: "Cached price", style: "bg-[var(--warn-bg)] text-[var(--warn-text)]" };
  if (state === "community_verified") return { label: "Community verified", style: "bg-[var(--accent-soft)] text-[var(--accent)]" };
  return { label: "Price unavailable", style: "bg-[var(--bg-elevated)] text-[var(--text-muted)]" };
}

function evidenceBadge(level?: string): { label: string; style: string } {
  if (level === "high") return { label: "High evidence", style: "bg-[var(--ok-bg)] text-[var(--ok-text)]" };
  if (level === "medium") return { label: "Medium evidence", style: "bg-[var(--accent-soft)] text-[var(--accent)]" };
  return { label: "Limited evidence", style: "bg-[var(--warn-bg)] text-[var(--warn-text)]" };
}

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
  const [imgFailed, setImgFailed] = useState(false);
  const visual = getCategoryVisual(item.title);
  const pBadge = priceBadge(item.price_state);
  const eBadge = evidenceBadge(item.evidence_confidence);
  const verifiedSpecCount = item.specifications.filter((s) => s.is_verified).length;
  const specPreview = item.specifications.slice(0, expanded ? 12 : 4);
  const safeSlug = item.slug && item.slug !== "undefined" ? item.slug : item.product_id;
  const detailHref = `/products/${encodeURIComponent(safeSlug)}?variant=${encodeURIComponent(item.variant_id)}`;
  const configsHref = `/products/${encodeURIComponent(safeSlug)}#configuration`;
  const showImage = Boolean(item.image_url && item.image_url.startsWith("https://") && !imgFailed);
  const siblingCount = item.sibling_config_count ?? 0;

  return (
    <article className="ie-surface flex flex-col justify-between rounded-2xl p-5 transition-all hover:border-[var(--border-strong)]">
      <div className="space-y-4">
        {/* Top visual + badges */}
        <div className="flex items-start gap-4">
          {showImage ? (
            <div className="flex h-20 w-20 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-white p-1">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={item.image_url!}
                alt={item.family_name || item.title}
                onError={() => setImgFailed(true)}
                className="max-h-full max-w-full object-contain"
              />
            </div>
          ) : (
            <div
              aria-hidden="true"
              className={`flex h-16 w-16 shrink-0 flex-col items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-gradient-to-br ${visual.tone}`}
            >
              <span className="font-mono text-sm font-bold tracking-wider">{visual.icon}</span>
              <span className="text-[9px] uppercase opacity-75">
                {item.brand ? item.brand.slice(0, 6) : "GEAR"}
              </span>
            </div>
          )}

          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              {item.brand && (
                <span className="text-[11px] font-semibold uppercase tracking-wide text-[var(--accent)]">
                  {item.brand}
                </span>
              )}
              {item.generation_year && (
                <span className="rounded-md bg-[var(--accent-soft)] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--accent)]">
                  {item.generation_year}
                </span>
              )}
              <span className="rounded-md bg-[var(--bg-elevated)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-muted)]">
                {item.is_demo_seed ? "Starter catalogue" : "Discovered"}
              </span>
              {item.identity_status === "uncertain" && (
                <span className="rounded-md bg-[var(--warn-bg)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--warn-text)]">
                  Uncertain ID
                </span>
              )}
              {siblingCount > 0 && (
                <Link
                  href={configsHref}
                  className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent)] hover:underline"
                >
                  +{siblingCount} more config{siblingCount === 1 ? "" : "s"}
                </Link>
              )}
            </div>
            <h3 className="text-base font-semibold leading-snug text-[var(--text-primary)]">
              <Link href={detailHref} className="hover:text-[var(--accent)]">
                {item.family_name || item.title}
              </Link>
            </h3>
            <p className="text-xs text-[var(--text-secondary)]">
              {item.variant_label}
              {item.model_number && !item.variant_label.includes(item.model_number)
                ? ` · Model ${item.model_number}`
                : ""}
            </p>
          </div>
        </div>

        {/* Price + Review Summary Row */}
        <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2.5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div className="font-mono text-lg font-semibold text-[var(--text-primary)]">
              {item.price_inr !== null ? formatINR(Number(item.price_inr)) : "Price unavailable"}
            </div>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${pBadge.style}`}>
              {pBadge.label}
            </span>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)]/60 pt-2 text-[11px] text-[var(--text-muted)]">
            <span>
              {item.review_summary?.pro_score_label
                ? `★ ${item.review_summary.pro_score_label}`
                : item.review_summary && item.review_summary.pro_review_count > 0
                  ? `${item.review_summary.pro_review_count} pro review(s)`
                  : "Pro reviews: not yet researched"}
              {item.review_summary && item.review_summary.owner_review_count > 0
                ? ` · ${item.review_summary.owner_review_count} owner report(s)`
                : ""}
            </span>
            <div className="flex items-center gap-1.5">
              {typeof item.match_score === "number" && (
                <span
                  title="Requirement fit score (brand-neutral, independent of evidence volume)"
                  className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--text-primary)]"
                >
                  Fit {Math.round(item.match_score)}/100
                </span>
              )}
              <span className={`rounded-md px-2 py-0.5 text-[10px] font-medium ${eBadge.style}`}>
                {eBadge.label}
              </span>
            </div>
          </div>
        </div>

        {/* Key Specs */}
        <div className="space-y-1.5 text-xs">
          <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
            <span>
              Specs: {verifiedSpecCount} verified / {item.specifications.length} captured
            </span>
            {item.specifications.length > 4 && (
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                className="font-medium text-[var(--accent)] hover:underline"
              >
                {expanded ? "Show less" : "More specs"}
              </button>
            )}
          </div>
          {specPreview.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {specPreview.map((s) => (
                <span
                  key={s.attr_key}
                  className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]"
                >
                  {s.attr_key.replace(/_/g, " ")}:{" "}
                  <strong className="font-medium text-[var(--text-primary)]">
                    {s.value_text ?? `${s.value_numeric ?? ""} ${s.unit ?? ""}`.trim()}
                  </strong>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Why it matches */}
        {item.match_reasons && item.match_reasons.length > 0 && (
          <div className="space-y-1">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Why it matches
            </div>
            <ul className="space-y-1 text-xs text-[var(--text-secondary)]">
              {item.match_reasons.slice(0, 3).map((r, i) => (
                <li key={i} className="flex items-start gap-1.5">
                  <span aria-hidden="true" className="text-[var(--ok-text)]">
                    ✓
                  </span>
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Trade-offs / Compromises */}
        {item.tradeoffs && item.tradeoffs.length > 0 && (
          <div className="space-y-1">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Trade-offs to note
            </div>
            <ul className="space-y-1 text-xs text-[var(--text-muted)]">
              {item.tradeoffs.slice(0, 2).map((t, i) => (
                <li key={i} className="flex items-start gap-1.5">
                  <span aria-hidden="true" className="text-[var(--warn-text)]">
                    •
                  </span>
                  <span>{t}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Transparent Ranking Breakdown (Progressive Disclosure) */}
        {item.ranking_breakdown && (
          <div className="border-t border-[var(--border-subtle)]/60 pt-2">
            <button
              type="button"
              aria-expanded={showRanking}
              onClick={() => setShowRanking((v) => !v)}
              className="text-[11px] font-medium text-[var(--accent)] hover:underline"
            >
              {showRanking ? "Hide ranking breakdown" : "Why it ranked here"}
            </button>
            {showRanking && (
              <div className="mt-2 space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 text-[11px] text-[var(--text-secondary)]">
                <div className="grid grid-cols-2 gap-x-3 gap-y-1">
                  {Object.entries(item.ranking_breakdown.dimensions).map(([dim, val]) => (
                    <div key={dim} className="flex items-center justify-between gap-2">
                      <span className="capitalize text-[var(--text-muted)]">
                        {dim.replace(/_/g, " ")}
                      </span>
                      <span className="font-mono text-[var(--text-primary)]">
                        {val === null ? "Unknown" : `${Math.round(val)}/100`}
                      </span>
                    </div>
                  ))}
                </div>
                {item.failed_requirements && item.failed_requirements.length > 0 && (
                  <div className="text-[var(--warn-text)]">
                    Failed: {item.failed_requirements.join(" · ")}
                  </div>
                )}
                {item.unverified_requirements && item.unverified_requirements.length > 0 && (
                  <div className="text-[var(--text-muted)]">
                    Unverified: {item.unverified_requirements.join(" · ")}
                  </div>
                )}
                <div className="text-[10px] text-[var(--text-muted)]">
                  Review scope:{" "}
                  {item.ranking_breakdown.review_scope === "exact_config"
                    ? "Exact configuration"
                    : item.ranking_breakdown.review_scope === "family_only"
                      ? "Family-level only"
                      : "None yet"}
                  . Missing attributes stay neutral (50/100) — never treated as poor performance.
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Actions */}
      <div className="mt-5 flex items-center gap-2 border-t border-[var(--border-subtle)] pt-4">
        <button
          type="button"
          onClick={() => onToggleCompare(item.variant_id)}
          aria-pressed={selectedForCompare}
          className={`flex-1 rounded-xl border px-3 py-2 text-xs font-medium transition-colors ${
            selectedForCompare
              ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
              : "border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
          }`}
        >
          {selectedForCompare ? "✓ Selected to compare" : "+ Compare"}
        </button>
        <Link href={detailHref} className="ie-btn-primary flex-1 rounded-xl px-3 py-2 text-center text-xs">
          View details
        </Link>
      </div>
    </article>
  );
}
