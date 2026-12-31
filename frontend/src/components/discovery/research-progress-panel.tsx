"use client";

import React, { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Check, ChevronDown, Loader2, Radio, ShieldCheck } from "lucide-react";
import { EASE_APPLE, ExpandableSection } from "@/components/motion/motion-primitives";
import type { UnifiedDiscoveryCardData } from "@/components/discovery/unified-product-card";
import type { UnifiedDiscoveryResponse } from "@/lib/discovery-pricing-api";

const ACTIVE_PIPELINE_STAGES = [
  "Discovering products",
  "Identifying exact configurations",
  "Enriching specifications",
  "Extracting reviews & prices",
  "Evaluating evidence & ranking",
];

function formatSourceName(key: string): string {
  return key
    .replace(/_catalog$/i, "")
    .replace(/_in$/i, " India")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function ResearchProgressPanel({
  loading,
  metaInfo,
  results,
}: {
  loading: boolean;
  metaInfo: UnifiedDiscoveryResponse | null;
  results: UnifiedDiscoveryCardData[];
}) {
  const [expandedSources, setExpandedSources] = useState(false);

  const sources = metaInfo?.source_status_summary ?? [];
  const succeeded = sources.filter((s) => s.status === "succeeded").length;
  const unavailable = sources.filter(
    (s) => s.status && !["succeeded", "no_product_exists", "skipped_disabled"].includes(String(s.status)),
  ).length;
  const withVerifiedSpecs = results.filter((r) => r.specifications.some((s) => s.is_verified)).length;
  const withActivePrice = results.filter((r) => r.price_inr !== null).length;
  const withReviews = results.filter(
    (r) =>
      (r.review_summary?.pro_review_count ?? 0) > 0 ||
      (r.review_summary?.owner_review_count ?? 0) > 0,
  ).length;

  return (
    <AnimatePresence mode="wait">
      {loading ? (
        <motion.section
          key="research-active"
          role="status"
          aria-live="polite"
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -4 }}
          transition={{ duration: 0.24, ease: EASE_APPLE }}
          className="ie-surface overflow-hidden rounded-xl"
        >
          <div className="relative h-0.5 w-full overflow-hidden bg-[var(--bg-subtle)]">
            <div
              className="ie-progress-sweep absolute inset-y-0 w-1/3"
              style={{
                background:
                  "linear-gradient(90deg, transparent, var(--accent), transparent)",
              }}
            />
          </div>
          <div className="flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-2.5">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent)]" aria-hidden="true" />
              <span className="text-xs font-medium text-[var(--text-primary)]">
                Researching across catalogue and authorized live sources…
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--text-muted)]">
              {ACTIVE_PIPELINE_STAGES.map((stage) => (
                <span key={stage} className="inline-flex items-center gap-1.5 whitespace-nowrap">
                  <span className="h-1 w-1 rounded-full bg-[var(--accent)]/60" aria-hidden="true" />
                  {stage}
                </span>
              ))}
            </div>
          </div>
        </motion.section>
      ) : metaInfo ? (
        <motion.section
          key="research-complete"
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.28, ease: EASE_APPLE }}
          className="ie-surface rounded-xl px-4 py-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
              <span className="inline-flex items-center gap-1.5 font-medium text-[var(--text-primary)]">
                <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                Research summary
              </span>
              {metaInfo.live_search_executed || !metaInfo.cache_hit ? (
                <span
                  className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[10px]"
                  style={{
                    backgroundColor: "var(--ok-bg)",
                    color: "var(--ok-text)",
                    borderColor: "var(--ok-border)",
                  }}
                >
                  Live search
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">
                  Cached snapshot
                </span>
              )}
              <span className="tabular-nums text-[var(--text-secondary)]">
                <strong className="font-medium text-[var(--text-primary)]">{withVerifiedSpecs}</strong>/{results.length} with verified specs
              </span>
              <span className="tabular-nums text-[var(--text-secondary)]">
                <strong className="font-medium text-[var(--text-primary)]">{withActivePrice}</strong> priced in INR
              </span>
              <span className="tabular-nums text-[var(--text-secondary)]">
                <strong className="font-medium text-[var(--text-primary)]">{withReviews}</strong> with reviews
              </span>
              {sources.length > 0 && (
                <span className="tabular-nums text-[var(--text-muted)]">
                  Sources: {succeeded} responded
                  {unavailable > 0 ? ` · ${unavailable} unavailable/restricted` : ""}
                </span>
              )}
            </div>

            {sources.length > 0 && (
              <button
                type="button"
                aria-expanded={expandedSources}
                onClick={() => setExpandedSources((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent)] hover:underline"
              >
                {expandedSources ? "Hide source log" : "Inspect sources"}
                <ChevronDown
                  className={`h-3 w-3 transition-transform duration-200 ${expandedSources ? "rotate-180" : ""}`}
                  aria-hidden="true"
                />
              </button>
            )}
          </div>

          <ExpandableSection isOpen={expandedSources}>
            <div className="mt-3 grid gap-2 border-t border-[var(--border-subtle)] pt-3 sm:grid-cols-2 lg:grid-cols-3">
              {sources.map((src, idx) => {
                const key = String(src.source_key ?? `source-${idx}`);
                const st = String(src.status ?? "unknown");
                const tierLabel = src.trust_tier_label ? String(src.trust_tier_label) : null;
                const count =
                  typeof src.candidates_extracted === "number" ? src.candidates_extracted : null;
                const isOk = st === "succeeded";
                const isNeutral = st === "no_product_exists" || st === "skipped_disabled";
                return (
                  <div
                    key={`${key}-${idx}`}
                    className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 text-[11px]"
                  >
                    <span className="flex min-w-0 flex-col gap-0.5">
                      <span className="flex min-w-0 items-center gap-1.5 truncate text-[var(--text-primary)]">
                        {isOk ? (
                          <Check className="h-3 w-3 shrink-0 text-[var(--ok-text)]" aria-hidden="true" />
                        ) : (
                          <Radio className="h-3 w-3 shrink-0 text-[var(--text-muted)]" aria-hidden="true" />
                        )}
                        <span className="truncate">{formatSourceName(key)}</span>
                      </span>
                      {tierLabel && (
                        <span className="truncate pl-4 text-[9px] text-[var(--text-muted)]">
                          {tierLabel}
                        </span>
                      )}
                    </span>
                    <span
                      className="shrink-0 font-mono text-[10px]"
                      style={{
                        color: isOk
                          ? "var(--ok-text)"
                          : isNeutral
                            ? "var(--text-muted)"
                            : "var(--warn-text)",
                      }}
                    >
                      {st.replace(/_/g, " ")}
                      {count !== null && count > 0 ? ` (${count})` : ""}
                    </span>
                  </div>
                );
              })}
            </div>
          </ExpandableSection>
        </motion.section>
      ) : null}
    </AnimatePresence>
  );
}
