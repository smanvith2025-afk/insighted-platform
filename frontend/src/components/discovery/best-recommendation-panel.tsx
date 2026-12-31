"use client";

import React from "react";
import Link from "next/link";
import { AlertCircle, ArrowUpRight, Award, BatteryCharging, Check, Monitor, Scale } from "lucide-react";
import { formatINR } from "@/lib/format";
import type { BestRecommendationSummary } from "@/lib/discovery-pricing-api";

export function BestRecommendationPanel({
  recommendation,
}: {
  recommendation: BestRecommendationSummary;
}) {
  const safeSlug = recommendation.slug || recommendation.variant_id;
  const detailHref = `/products/${encodeURIComponent(safeSlug)}?variant=${encodeURIComponent(recommendation.variant_id)}`;
  const compareHref = recommendation.runner_up_comparison?.variant_id
    ? `/compare?ids=${encodeURIComponent(
        `${recommendation.variant_id},${recommendation.runner_up_comparison.variant_id}`,
      )}`
    : null;

  const isIntlRef = recommendation.price_source_kind === "converted_international_reference";
  const batBadge =
    recommendation.battery_evidence.evidence_type === "measured_independent"
      ? { label: "Independent test", style: { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)" } }
      : recommendation.battery_evidence.evidence_type === "capacity_supporting_only"
        ? { label: "Capacity only (unmeasured)", style: { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" } }
        : { label: "Unverified", style: { backgroundColor: "var(--bg-subtle)", color: "var(--text-muted)" } };

  return (
    <section
      aria-labelledby="best-recommendation-heading"
      className="ie-surface space-y-5 rounded-2xl border border-[var(--border-strong)] p-5 sm:p-6"
    >
      {/* Top Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border-subtle)] pb-4">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-semibold"
              style={{ backgroundColor: "var(--accent-soft)", color: "var(--accent)" }}
            >
              <Award className="h-3.5 w-3.5" aria-hidden="true" />
              {recommendation.verdict_title}
            </span>
            {recommendation.brand && (
              <span className="font-mono text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
                {recommendation.brand}
              </span>
            )}
            <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-0.5 text-[11px] font-medium text-[var(--text-secondary)]">
              Confidence: {recommendation.evidence_confidence ?? "medium"} (
              {recommendation.evidence_summary.verified_spec_count}/
              {recommendation.evidence_summary.total_spec_count} verified specs)
            </span>
            {recommendation.evidence_summary.pro_score_label && (
              <span className="text-[11px] text-[var(--text-muted)]">
                ★ {recommendation.evidence_summary.pro_score_label}
              </span>
            )}
          </div>
          <h2
            id="best-recommendation-heading"
            className="text-xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-2xl"
          >
            <Link href={detailHref} className="hover:text-[var(--accent)]">
              {recommendation.title}
            </Link>
          </h2>
          <p className="text-xs text-[var(--text-secondary)]">{recommendation.variant_label}</p>
        </div>

        <div className="flex flex-col items-start gap-1.5 sm:items-end">
          <div className="tabular-nums font-mono text-xl font-semibold text-[var(--text-primary)]">
            {recommendation.price_inr !== null ? formatINR(Number(recommendation.price_inr)) : "Price unavailable"}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            {recommendation.price_provenance?.source_tier_label ? (
              <span
                className="rounded border px-2 py-0.5 font-medium"
                style={
                  recommendation.price_provenance.is_official_brand
                    ? { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)", borderColor: "var(--ok-border)" }
                    : recommendation.price_provenance.is_trusted_source
                      ? { backgroundColor: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--border-subtle)" }
                      : { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)", borderColor: "var(--warn-border)" }
                }
              >
                {recommendation.price_provenance.source_tier_label}
              </span>
            ) : isIntlRef ? (
              <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-0.5 text-[var(--text-muted)]">
                Converted intl. reference
              </span>
            ) : null}
            {recommendation.price_provenance?.seller_name && (
              recommendation.price_provenance.source_url?.startsWith("https://") ? (
                <a
                  href={recommendation.price_provenance.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-0.5 text-[var(--text-muted)] hover:text-[var(--accent)] hover:underline"
                >
                  {recommendation.price_provenance.seller_name}
                  <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                </a>
              ) : (
                <span className="text-[var(--text-muted)]">{recommendation.price_provenance.seller_name}</span>
              )
            )}
            {recommendation.budget_status &&
              recommendation.budget_status.status !== "no_budget_limit" && (
                <span
                  className="rounded px-2 py-0.5 font-medium"
                  style={
                    recommendation.budget_status.status === "within_budget" ||
                    recommendation.budget_status.status === "at_budget"
                      ? { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)" }
                      : { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" }
                  }
                >
                  {recommendation.budget_status.label}
                </span>
              )}
            {typeof recommendation.match_score === "number" && (
              <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-[var(--text-secondary)]">
                Suitability {Math.round(recommendation.match_score)}/100
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Primary Evidence: Display + Battery */}
      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 space-y-1.5">
          <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <span className="inline-flex items-center gap-1.5">
              <Monitor className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
              Display evidence
            </span>
            <span className="rounded bg-[var(--bg-canvas)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">
              {recommendation.display_evidence.measured ? "Measured/verified" : "Spec only"}
              {recommendation.display_evidence.score !== null
                ? ` · ${Math.round(recommendation.display_evidence.score)}/100`
                : ""}
            </span>
          </div>
          <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {recommendation.display_evidence.summary}
          </p>
        </div>

        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 space-y-1.5">
          <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <span className="inline-flex items-center gap-1.5">
              <BatteryCharging className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
              Battery evidence
            </span>
            <span style={batBadge.style} className="rounded px-2 py-0.5 text-[10px] font-medium">
              {batBadge.label}
            </span>
          </div>
          <p className="text-xs font-medium text-[var(--text-primary)]">
            {recommendation.battery_evidence.summary}
          </p>
          <p className="text-[11px] leading-snug text-[var(--text-muted)]">
            {recommendation.battery_evidence.methodology}
          </p>
        </div>
      </div>

      {/* Advantages & Compromises */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Why it wins &amp; key advantages
          </h3>
          <ul className="space-y-1.5 text-xs leading-relaxed text-[var(--text-secondary)]">
            {recommendation.advantages.map((adv, idx) => (
              <li key={idx} className="flex items-start gap-2">
                <Check className="mt-0.5 h-3.5 w-3.5 shrink-0" style={{ color: "var(--ok-text)" }} aria-hidden="true" />
                <span>{adv}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Compromises &amp; missing evidence
          </h3>
          <ul className="space-y-1.5 text-xs leading-relaxed text-[var(--text-secondary)]">
            {recommendation.compromises.length > 0 ? (
              recommendation.compromises.map((comp, idx) => (
                <li key={idx} className="flex items-start gap-2">
                  <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" style={{ color: "var(--warn-text)" }} aria-hidden="true" />
                  <span>{comp}</span>
                </li>
              ))
            ) : (
              <li className="text-[var(--text-muted)]">No major verified compromises noted for this query.</li>
            )}
          </ul>
        </div>
      </div>

      {/* Runner-up & Priority Alternatives */}
      {(recommendation.runner_up_comparison || recommendation.priority_alternatives.length > 0) && (
        <div className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
          {recommendation.runner_up_comparison && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                  <Scale className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                  vs. Runner-up: {recommendation.runner_up_comparison.title}
                </span>
                {recommendation.runner_up_comparison.price_inr !== null && (
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                    {formatINR(Number(recommendation.runner_up_comparison.price_inr))}
                  </span>
                )}
              </div>
              <div className="grid gap-3 sm:grid-cols-2 text-[11px] text-[var(--text-secondary)]">
                <div>
                  <span className="font-medium text-[var(--text-primary)]">Why {recommendation.title} wins: </span>
                  {recommendation.runner_up_comparison.why_winner_beats_runner_up.join(" ")}
                </div>
                <div>
                  <span className="font-medium text-[var(--text-primary)]">What runner-up does better: </span>
                  {recommendation.runner_up_comparison.what_runner_up_does_better.join(" ")}
                </div>
              </div>
            </div>
          )}

          {recommendation.priority_alternatives.length > 0 && (
            <div className="flex flex-wrap gap-2 text-[11px]">
              {recommendation.priority_alternatives.map((alt) => (
                <div
                  key={alt.variant_id}
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-1.5 text-[var(--text-secondary)]"
                >
                  <strong className="text-[var(--text-primary)]">{alt.priority}:</strong>{" "}
                  {alt.title}
                  {alt.price_inr !== null ? ` (${formatINR(Number(alt.price_inr))})` : ""} — {alt.reason}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Actions */}
      <div className="flex flex-wrap items-center gap-2.5 pt-1">
        <Link
          href={detailHref}
          className="ie-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs"
        >
          Inspect full specs &amp; offers
          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
        {compareHref && (
          <Link
            href={compareHref}
            className="ie-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs"
          >
            Compare head-to-head with runner-up
          </Link>
        )}
      </div>
    </section>
  );
}
