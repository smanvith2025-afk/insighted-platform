"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { EmptyState } from "@/components/empty-state";
import { StatusBadge } from "@/components/status-badge";
import {
  adminGetDataQualitySummary,
  adminListConflicts,
  adminListQuarantine,
  adminResolveConflict,
  adminResolveQuarantine,
  getDiscoveryCoverage,
  type DataQualitySummary,
  type DiscoveryCoverageDTO,
  type OfferConflictItem,
  type SellerProductMappingItem,
} from "@/lib/discovery-pricing-api";

export default function AdminDataQualityPage() {
  const { user, loading: authLoading } = useAuth();
  const [summary, setSummary] = useState<DataQualitySummary | null>(null);
  const [coverage, setCoverage] = useState<DiscoveryCoverageDTO | null>(null);
  const [quarantine, setQuarantine] = useState<SellerProductMappingItem[]>([]);
  const [conflicts, setConflicts] = useState<OfferConflictItem[]>([]);
  const [conflictFilter, setConflictFilter] = useState("pending");
  const [loading, setLoading] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!user || user.role !== "platform_admin") return;
    setLoading(true);
    setError(null);
    try {
      const [sRes, covRes, qRes, cRes] = await Promise.all([
        adminGetDataQualitySummary(),
        getDiscoveryCoverage(),
        adminListQuarantine({ match_status: "quarantined" }),
        adminListConflicts({ resolved_status: conflictFilter || undefined }),
      ]);
      setSummary(sRes.data);
      setCoverage(covRes.data);
      setQuarantine(qRes.data);
      setConflicts(cRes.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load data-quality metrics.");
    } finally {
      setLoading(false);
    }
  }, [user, conflictFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (authLoading) {
    return (
      <main className="mx-auto max-w-6xl px-6 py-10 text-xs text-[var(--text-secondary)]">Checking session…</main>
    );
  }

  if (!user) {
    return (
      <main className="mx-auto max-w-4xl px-6 py-12">
        <EmptyState
          title="Platform Administrator sign-in required"
          description="Sign in with a platform_admin account to view measured data-quality telemetry."
          actionLabel="Sign in"
          actionHref="/login"
        />
      </main>
    );
  }

  if (user.role !== "platform_admin") {
    return (
      <main className="mx-auto max-w-4xl px-6 py-12">
        <EmptyState
          title="Access restricted"
          description="Data-quality administration is limited to platform_admin accounts."
          actionLabel="Back to Discover"
          actionHref="/discover"
        />
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold text-[var(--text-primary)]">
          Data Quality &amp; Discovery Coverage
        </h1>
        <p className="text-sm text-[var(--text-secondary)]">
          Directly measured PostgreSQL counts for canonical identity, specifications, pricing
          freshness, review evidence, quarantine backlog, and source coverage.
        </p>
      </div>

      {actionMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
          {actionMsg}
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {loading || !summary ? (
        <div className="h-40 animate-pulse rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]" />
      ) : (
        <>
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2.5 text-[11px] text-[var(--text-secondary)]">
            <strong className="text-[var(--text-primary)]">Measured (not estimated):</strong>{" "}
            {summary.measurement_basis} Last measured:{" "}
            <span className="font-mono text-[var(--text-primary)]">
              {new Date(summary.measured_at).toLocaleString()}
            </span>
          </div>

          <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                Canonical Products
              </div>
              <div className="mt-1 font-mono text-2xl font-semibold text-[var(--text-primary)]">
                {summary.products_total}
              </div>
              <div className="mt-1 text-[11px] text-[var(--text-secondary)]">
                Demo: {summary.products_demo_seed} · Open-World: {summary.products_open_world}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                Canonical Variants
              </div>
              <div className="mt-1 font-mono text-2xl font-semibold text-[var(--text-primary)]">
                {summary.variants_total}
              </div>
              <div className="mt-1 text-[11px] text-[var(--text-secondary)]">
                Exact model #: {summary.variants_with_model_number} · MPN/ISBN:{" "}
                {summary.variants_with_mpn_or_isbn} · GTIN: {summary.variants_with_gtin}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                Specifications
              </div>
              <div className="mt-1 font-mono text-2xl font-semibold text-[var(--text-primary)]">
                {summary.specifications_total}
              </div>
              <div className="mt-1 text-[11px] text-[var(--text-secondary)]">
                Verified: {summary.specifications_verified} · Conflicted:{" "}
                {summary.specifications_conflicted}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                Review Evidence
              </div>
              <div className="mt-1 font-mono text-2xl font-semibold text-[var(--text-primary)]">
                {summary.reviews_total + summary.student_experiences_total}
              </div>
              <div className="mt-1 text-[11px] text-[var(--text-secondary)]">
                Reviews: {summary.reviews_total} · Student exp.:{" "}
                {summary.student_experiences_total}
              </div>
            </div>
          </section>

          <section className="grid gap-4 md:grid-cols-2">
            <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-xs">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Active Offer Price-State Distribution ({summary.active_offers_total})
              </h2>
              <p className="text-[11px] text-[var(--text-secondary)]">
                Anomaly-flagged active offers: {summary.active_offers_anomaly_flagged}
              </p>
              <div className="flex flex-wrap gap-2 pt-1">
                {Object.entries(summary.active_offers_by_price_state).length === 0 ? (
                  <span className="text-[var(--text-secondary)]">No active offers currently stored.</span>
                ) : (
                  Object.entries(summary.active_offers_by_price_state).map(([state, count]) => (
                    <StatusBadge key={state} label={`${state}: ${count}`} tone="neutral" />
                  ))
                )}
              </div>
            </div>

            <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-xs">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Discovery Source Activation Coverage
              </h2>
              <div className="flex flex-wrap gap-2 pt-1">
                {coverage &&
                  Object.entries(coverage.sources_by_activation_status).map(([st, cnt]) => (
                    <StatusBadge
                      key={st}
                      label={`${st}: ${cnt}`}
                      tone={st === "enabled" ? "ok" : "neutral"}
                    />
                  ))}
              </div>
              <p className="text-[11px] text-[var(--text-secondary)]">
                Quarantined open-world candidates: {coverage?.quarantined_candidates ?? 0}
              </p>
            </div>
          </section>
        </>
      )}

      {/* Quarantine Queue */}
      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">
          Quarantined Seller Mappings ({quarantine.length})
        </h2>
        {quarantine.length === 0 ? (
          <p className="text-xs text-[var(--text-secondary)]">No ambiguous mappings awaiting review.</p>
        ) : (
          <div className="space-y-2">
            {quarantine.map((q) => (
              <div
                key={q.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-4 py-3 text-xs"
              >
                <div>
                  <div className="font-medium text-[var(--text-primary)]">{q.raw_title}</div>
                  <div className="font-mono text-[10px] text-[var(--text-secondary)]">
                    {q.provider_key} · {q.seller_name} · ID: {q.external_item_id}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    await adminResolveQuarantine(q.id, {
                      action: "reject",
                      review_notes: "Rejected from data-quality console.",
                    });
                    setActionMsg(`Rejected quarantined mapping ${q.external_item_id}.`);
                    void loadAll();
                  }}
                  className="rounded-md border border-rose-500/40 px-2.5 py-1 text-[11px] text-rose-300"
                >
                  Reject
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Conflicts */}
      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Conflicts &amp; Price Anomalies ({conflicts.length})
          </h2>
          <select
            aria-label="Conflict status filter"
            value={conflictFilter}
            onChange={(e) => setConflictFilter(e.target.value)}
            className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
          >
            <option value="pending">Pending</option>
            <option value="confirmed">Confirmed</option>
            <option value="dismissed">Dismissed</option>
            <option value="">All</option>
          </select>
        </div>

        {conflicts.length === 0 ? (
          <p className="text-xs text-[var(--text-secondary)]">No conflicts match the selected filter.</p>
        ) : (
          <div className="space-y-2">
            {conflicts.map((c) => (
              <div
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-4 py-3 text-xs"
              >
                <div>
                  <div className="font-medium text-[var(--text-primary)]">
                    {c.conflict_type} · Status: {c.resolved_status}
                  </div>
                  <div className="font-mono text-[10px] text-[var(--text-secondary)]">
                    Variant {c.variant_id.slice(0, 8)} · Delta: {c.delta_pct ?? "—"}% ·{" "}
                    {new Date(c.detected_at).toLocaleString()}
                  </div>
                </div>
                {c.resolved_status === "pending" && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={async () => {
                        await adminResolveConflict(c.id, { resolved_status: "confirmed" });
                        setActionMsg(`Conflict ${c.id.slice(0, 8)} confirmed.`);
                        void loadAll();
                      }}
                      className="rounded-md border border-emerald-500/40 px-2.5 py-1 text-[11px] text-emerald-300"
                    >
                      Confirm
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        await adminResolveConflict(c.id, { resolved_status: "dismissed" });
                        setActionMsg(`Conflict ${c.id.slice(0, 8)} dismissed.`);
                        void loadAll();
                      }}
                      className="rounded-md border border-[var(--border-subtle)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)]"
                    >
                      Dismiss
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
