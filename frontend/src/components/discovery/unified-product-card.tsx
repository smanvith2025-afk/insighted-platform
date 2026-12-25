"use client";

import React, { useState } from "react";
import Link from "next/link";
import { formatINR } from "@/lib/format";

export interface UnifiedDiscoveryCardData {
  product_id: string;
  variant_id: string;
  slug: string;
  title: string;
  brand: string | null;
  variant_label: string;
  model_number: string | null;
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
  match_reasons?: string[];
  tradeoffs?: string[];
}

function getCategoryVisual(title: string): { icon: string; tone: string } {
  const low = title.toLowerCase();
  if (low.includes("macbook") || low.includes("laptop") || low.includes("thinkpad") || low.includes("zephyrus") || low.includes("loq") || low.includes("victus") || low.includes("inspiron") || low.includes("pavilion") || low.includes("probook") || low.includes("ideapad") || low.includes("vivobook") || low.includes("latitude") || low.includes("dell g15")) {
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
  const visual = getCategoryVisual(item.title);
  const pBadge = priceBadge(item.price_state);
  const verifiedSpecCount = item.specifications.filter((s) => s.is_verified).length;
  const specPreview = item.specifications.slice(0, expanded ? 10 : 3);

  return (
    <article className="ie-surface flex flex-col justify-between rounded-2xl p-5 transition-all hover:border-[var(--border-strong)]">
      <div className="space-y-4">
        {/* Top visual + badges */}
        <div className="flex items-start gap-4">
          <div
            aria-hidden="true"
            className={`flex h-16 w-16 shrink-0 flex-col items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-gradient-to-br ${visual.tone}`}
          >
            <span className="font-mono text-sm font-bold tracking-wider">{visual.icon}</span>
            <span className="text-[9px] uppercase opacity-75">
              {item.brand ? item.brand.slice(0, 6) : "GEAR"}
            </span>
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              {item.brand && (
                <span className="text-[11px] font-semibold uppercase tracking-wide text-[var(--accent)]">
                  {item.brand}
                </span>
              )}
              <span className="rounded-md bg-[var(--bg-elevated)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-muted)]">
                {item.is_demo_seed ? "Starter catalogue" : "External verified"}
              </span>
            </div>
            <h3 className="text-base font-semibold leading-snug text-[var(--text-primary)]">
              <Link href={`/products/${encodeURIComponent(item.slug)}`} className="hover:text-[var(--accent)]">
                {item.title}
              </Link>
            </h3>
            <p className="text-xs text-[var(--text-secondary)]">
              {item.variant_label}
              {item.model_number ? ` · Model ${item.model_number}` : ""}
            </p>
          </div>
        </div>

        {/* Price row */}
        <div className="flex flex-wrap items-baseline justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2.5">
          <div className="font-mono text-lg font-semibold text-[var(--text-primary)]">
            {item.price_inr !== null ? formatINR(Number(item.price_inr)) : "Price unavailable"}
          </div>
          <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${pBadge.style}`}>
            {pBadge.label}
          </span>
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

        {/* Trade-offs */}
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

        {/* Evidence / Progressive specs */}
        <div className="space-y-1.5 text-xs">
          <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
            <span>
              Evidence: {verifiedSpecCount} verified / {item.specifications.length} spec(s)
            </span>
            {item.specifications.length > 3 && (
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
        <Link
          href={`/products/${encodeURIComponent(item.slug)}`}
          className="ie-btn-primary flex-1 rounded-xl px-3 py-2 text-center text-xs"
        >
          View details
        </Link>
      </div>
    </article>
  );
}
