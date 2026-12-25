"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { EmptyState } from "@/components/empty-state";
import { StatusBadge } from "@/components/status-badge";
import {
  compareVariantsFull,
  searchProducts,
  type CompareFullResponse,
  type ProductSearchCard,
} from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

const WORKLOAD_OPTIONS: Array<{ key: string; label: string }> = [
  { key: "all_round", label: "All-round CSE" },
  { key: "programming", label: "Programming" },
  { key: "ai_ml", label: "AI / ML" },
  { key: "gaming", label: "Gaming" },
  { key: "video_editing", label: "Video Editing" },
  { key: "lightweight_display", label: "Lightweight & Display" },
  { key: "simulations", label: "Simulations / CAD" },
];

function stateTone(state: string): "ok" | "warn" | "neutral" {
  if (state === "verified") return "ok";
  if (state === "conflicting" || state === "partially_verified" || state === "family_level") return "warn";
  return "neutral";
}

function stateLabel(state: string): string {
  if (state === "verified") return "Verified";
  if (state === "partially_verified") return "Claimed";
  if (state === "family_level") return "Family-level";
  if (state === "conflicting") return "Conflicting";
  if (state === "unverified") return "Unverified";
  return "Unavailable";
}

function CompareInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialIds = (searchParams.get("ids") ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 4);

  const [selectedIds, setSelectedIds] = useState<string[]>(initialIds);
  const [workload, setWorkload] = useState<string>(searchParams.get("workload") ?? "all_round");
  const [diffOnly, setDiffOnly] = useState(false);
  const [budgetCapInr, setBudgetCapInr] = useState("");

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<ProductSearchCard[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);

  const [comparison, setComparison] = useState<CompareFullResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [researching, setResearching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const syncUrl = useCallback(
    (ids: string[], nextWorkload: string) => {
      const sp = new URLSearchParams();
      if (ids.length > 0) sp.set("ids", ids.join(","));
      if (nextWorkload !== "all_round") sp.set("workload", nextWorkload);
      const qs = sp.toString();
      router.replace(qs ? `/compare?${qs}` : "/compare", { scroll: false });
    },
    [router],
  );

  const addVariant = (variantId: string) => {
    if (!variantId || selectedIds.includes(variantId) || selectedIds.length >= 4) return;
    const next = [...selectedIds, variantId];
    setSelectedIds(next);
    syncUrl(next, workload);
  };

  const removeVariant = (variantId: string) => {
    const next = selectedIds.filter((id) => id !== variantId);
    setSelectedIds(next);
    syncUrl(next, workload);
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setSearchLoading(true);
    try {
      const res = await searchProducts({ q: searchQuery, page: 1, page_size: 8 });
      setSearchResults(res.data.items);
    } catch {
      setSearchResults([]);
    } finally {
      setSearchLoading(false);
    }
  };

  const runComparison = useCallback(
    async (autoResearch: boolean) => {
      if (selectedIds.length < 2) {
        setComparison(null);
        return;
      }
      if (autoResearch) setResearching(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await compareVariantsFull({
          variant_ids: selectedIds,
          workload,
          budget_cap_inr: budgetCapInr.trim() || null,
          auto_research: autoResearch,
          diff_only: diffOnly,
        });
        setComparison(res.data);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load product comparison.");
      } finally {
        setLoading(false);
        setResearching(false);
      }
    },
    [selectedIds, workload, budgetCapInr, diffOnly],
  );

  useEffect(() => {
    void runComparison(false);
  }, [runComparison]);

  return (
    <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-5 py-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
            Side-by-Side Product Comparison
          </h1>
          <p className="text-sm text-[var(--text-secondary)]">
            Compare 2 to 4 exact configurations across verified specs, benchmarks, reviews, and real
            seller pricing. Missing fields stay explicitly unavailable — never treated as inferior.
          </p>
        </div>
        {selectedIds.length >= 2 && (
          <button
            type="button"
            disabled={researching || loading}
            onClick={() => void runComparison(true)}
            className="ie-btn-secondary rounded-xl px-4 py-2 text-xs font-medium disabled:opacity-50"
          >
            {researching ? "Researching missing data…" : "Research missing specs & reviews"}
          </button>
        )}
      </div>

      {/* Selection & Controls */}
      <section className="ie-surface space-y-4 rounded-2xl p-4">
        <form onSubmit={handleSearch} className="flex flex-col gap-2.5 sm:flex-row">
          <input
            type="text"
            aria-label="Search products to compare"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search products to add (e.g., Lenovo LOQ, HP Victus, Dell XPS, MSI Katana)…"
            className="ie-input flex-1 rounded-xl px-3.5 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={searchLoading || selectedIds.length >= 4}
            className="ie-btn-primary rounded-xl px-5 py-2 text-xs font-semibold disabled:opacity-50"
          >
            {searchLoading ? "Searching…" : "Find Variants"}
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--text-secondary)]">
          <span>
            Selected: <strong className="font-mono text-[var(--text-primary)]">{selectedIds.length}/4</strong>
          </span>
          <label className="inline-flex items-center gap-2">
            <span>Workload</span>
            <select
              aria-label="Comparison workload"
              value={workload}
              onChange={(e) => {
                setWorkload(e.target.value);
                syncUrl(selectedIds, e.target.value);
              }}
              className="ie-input rounded-lg px-2.5 py-1 text-xs"
            >
              {WORKLOAD_OPTIONS.map((opt) => (
                <option key={opt.key} value={opt.key}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <input
            type="number"
            min="1"
            aria-label="Budget cap INR"
            value={budgetCapInr}
            onChange={(e) => setBudgetCapInr(e.target.value)}
            placeholder="Budget cap (INR)"
            className="ie-input w-40 rounded-lg px-2.5 py-1 text-xs"
          />
          <label className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={diffOnly}
              onChange={(e) => setDiffOnly(e.target.checked)}
            />
            Show differences only
          </label>
          {selectedIds.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setSelectedIds([]);
                syncUrl([], workload);
              }}
              className="text-xs font-medium text-[var(--accent)] hover:underline"
            >
              Clear all
            </button>
          )}
        </div>

        {searchResults.length > 0 && (
          <div className="grid gap-2 border-t border-[var(--border-subtle)] pt-3 sm:grid-cols-2 lg:grid-cols-4">
            {searchResults.map((item) => {
              const vId = item.default_variant_id;
              const alreadyAdded = vId ? selectedIds.includes(vId) : false;
              return (
                <div
                  key={item.id}
                  className="flex flex-col justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3 text-xs"
                >
                  <div>
                    <div className="font-medium text-[var(--text-primary)]">{item.title}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      {item.brand_name ?? "Generic"} · {item.category_name}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={!vId || alreadyAdded || selectedIds.length >= 4}
                    onClick={() => vId && addVariant(vId)}
                    className="ie-btn-secondary rounded-lg px-2.5 py-1 text-[11px] font-medium disabled:opacity-40"
                  >
                    {alreadyAdded ? "Added" : "+ Add to compare"}
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {selectedIds.length === 0 ? (
        <EmptyState
          title="Select 2 to 4 variants to compare"
          description="Search above or open any product on Discover and click Compare."
          actionLabel="Browse Discover"
          actionHref="/discover"
        />
      ) : selectedIds.length === 1 ? (
        <div className="ie-surface rounded-2xl p-5 text-xs text-[var(--text-secondary)]">
          One variant selected (<span className="font-mono text-[var(--text-primary)]">{selectedIds[0]}</span>).
          Add at least one more variant to align specifications, reviews, and prices symmetrically.
        </div>
      ) : loading ? (
        <div className="ie-surface h-64 animate-pulse rounded-2xl opacity-60" />
      ) : comparison ? (
        <div className="space-y-5">
          {/* Fair Comparison Verdict */}
          <section
            aria-label="Comparison verdict"
            className={`rounded-2xl border p-5 ${
              comparison.verdict.status === "evidence_backed"
                ? "border-[var(--accent)]/40 bg-[var(--accent-soft)]"
                : "border-[var(--border-strong)] bg-[var(--bg-surface)]"
            }`}
          >
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge
                label={
                  comparison.verdict.status === "evidence_backed"
                    ? "Evidence-backed verdict"
                    : "Insufficient evidence for a fair verdict"
                }
                tone={comparison.verdict.status === "evidence_backed" ? "ok" : "warn"}
              />
              <span className="text-xs text-[var(--text-muted)]">
                Workload: {WORKLOAD_OPTIONS.find((w) => w.key === comparison.workload)?.label ?? comparison.workload}
              </span>
            </div>
            <p className="mt-2 text-sm font-medium text-[var(--text-primary)]">
              {comparison.verdict.summary}
            </p>
            {comparison.verdict.why_recommended.length > 0 && (
              <ul className="mt-3 space-y-1 text-xs text-[var(--text-secondary)]">
                {comparison.verdict.why_recommended.map((w, i) => (
                  <li key={i}>• {w}</li>
                ))}
              </ul>
            )}
            {Object.entries(comparison.verdict.other_strengths).length > 0 && (
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {Object.entries(comparison.verdict.other_strengths).map(([vid, strengths]) => {
                  const hdr = comparison.headers.find((h) => h.variant_id === vid);
                  if (!hdr || strengths.length === 0) return null;
                  return (
                    <div
                      key={vid}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-xs"
                    >
                      <div className="font-semibold text-[var(--text-primary)]">
                        Where {hdr.product_title} is stronger
                      </div>
                      <ul className="mt-1 space-y-0.5 text-[var(--text-secondary)]">
                        {strengths.map((s, idx) => (
                          <li key={idx}>• {s}</li>
                        ))}
                      </ul>
                    </div>
                  );
                })}
              </div>
            )}
            {comparison.verdict.uncertainties.length > 0 && (
              <div className="mt-3 text-xs text-[var(--text-muted)]">
                Uncertainties: {comparison.verdict.uncertainties.join(" · ")}
              </div>
            )}
            {comparison.verdict.missing_fields_that_could_change_verdict.length > 0 && (
              <div className="mt-1 text-[11px] text-[var(--text-muted)]">
                Missing fields that could change this verdict:{" "}
                {comparison.verdict.missing_fields_that_could_change_verdict.join(", ").replace(/_/g, " ")}
              </div>
            )}
          </section>

          {/* Header Summary Matrix */}
          <div className="ie-surface overflow-x-auto rounded-2xl">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]">
                <tr>
                  <th className="w-48 p-4 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    Configuration
                  </th>
                  {comparison.headers.map((h) => (
                    <th key={h.variant_id} className="min-w-[210px] p-4 align-top">
                      <div className="flex items-start justify-between gap-2">
                        <div className="space-y-1">
                          <Link
                            href={`/products/${encodeURIComponent(h.slug)}?variant=${encodeURIComponent(h.variant_id)}`}
                            className="text-sm font-semibold text-[var(--text-primary)] hover:text-[var(--accent)]"
                          >
                            {h.product_title}
                          </Link>
                          <div className="text-[11px] font-normal text-[var(--text-secondary)]">
                            {h.variant_label}
                          </div>
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-primary)]">
                              Fit {Math.round(h.match_score)}/100
                            </span>
                            <StatusBadge
                              label={`${h.evidence_confidence} evidence`}
                              tone={h.evidence_confidence === "high" ? "ok" : h.evidence_confidence === "medium" ? "warn" : "neutral"}
                            />
                            <span className="rounded-md bg-[var(--bg-canvas)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-muted)]">
                              Specs {Math.round(h.spec_completeness_pct)}%
                            </span>
                          </div>
                          <div className="pt-1 font-mono text-sm font-semibold text-[var(--text-primary)]">
                            {h.price_inr !== null ? formatINR(Number(h.price_inr)) : "Price unavailable"}
                            <span className="ml-1.5 text-[10px] font-normal text-[var(--text-muted)]">
                              ({h.price_state})
                            </span>
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => removeVariant(h.variant_id)}
                          aria-label={`Remove ${h.product_title}`}
                          className="text-xs text-[var(--text-muted)] hover:text-rose-400"
                        >
                          ✕
                        </button>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>

              {/* Grouped Specifications & Benchmarks */}
              <tbody className="divide-y divide-[var(--border-subtle)]/70">
                {comparison.sections.map((sec) => (
                  <React.Fragment key={sec.section}>
                    <tr className="bg-[var(--bg-elevated)]/60">
                      <td
                        colSpan={comparison.headers.length + 1}
                        className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wider text-[var(--accent)]"
                      >
                        {sec.section}
                      </td>
                    </tr>
                    {sec.rows.map((row) => (
                      <tr key={row.attr_key} className="hover:bg-[var(--bg-elevated)]/30">
                        <td className="px-4 py-2.5 font-medium text-[var(--text-secondary)]">
                          <div className="flex items-center gap-2">
                            <span>{row.label}</span>
                            {row.has_difference && (
                              <span className="rounded border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent)]">
                                Differs
                              </span>
                            )}
                          </div>
                        </td>
                        {row.cells.map((cell) => (
                          <td key={cell.variant_id} className="px-4 py-2.5 text-[var(--text-primary)]">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={
                                  cell.state === "unavailable"
                                    ? "text-[var(--text-muted)] italic"
                                    : "font-mono text-[11px]"
                                }
                              >
                                {cell.value}
                              </span>
                              {cell.state !== "verified" && (
                                <StatusBadge label={stateLabel(cell.state)} tone={stateTone(cell.state)} />
                              )}
                            </div>
                          </td>
                        ))}
                      </tr>
                    ))}
                  </React.Fragment>
                ))}

                {/* Review Evidence Summary Row */}
                <tr className="bg-[var(--bg-elevated)]/60">
                  <td
                    colSpan={comparison.headers.length + 1}
                    className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wider text-[var(--accent)]"
                  >
                    Review Evidence &amp; Ownership Insights
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-[var(--text-secondary)]">Coverage</td>
                  {comparison.headers.map((h) => {
                    const cc = h.category_counts ?? {};
                    return (
                      <td key={h.variant_id} className="space-y-1 px-4 py-3 text-[11px] text-[var(--text-secondary)]">
                        <div>
                          Pro: <strong className="text-[var(--text-primary)]">{cc.professional ?? 0}</strong> · Community:{" "}
                          <strong className="text-[var(--text-primary)]">{cc.community ?? 0}</strong> · Retailer:{" "}
                          <strong className="text-[var(--text-primary)]">{cc.retailer ?? 0}</strong> · Verified student:{" "}
                          <strong className="text-[var(--text-primary)]">{cc.owner_verified ?? 0}</strong>
                        </div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          State: {(h.review_coverage_state ?? "no_reviews_found").replace(/_/g, " ")}
                        </div>
                      </td>
                    );
                  })}
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-[var(--text-secondary)]">Recurring strengths</td>
                  {comparison.headers.map((h) => (
                    <td key={h.variant_id} className="px-4 py-3 text-[11px] text-[var(--text-secondary)]">
                      {h.recurring_strengths.length > 0 ? (
                        <ul className="space-y-1">
                          {h.recurring_strengths.map((s, i) => (
                            <li key={i}>• {s}</li>
                          ))}
                        </ul>
                      ) : (
                        <span className="italic text-[var(--text-muted)]">No extracted strengths yet</span>
                      )}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-[var(--text-secondary)]">Recurring complaints</td>
                  {comparison.headers.map((h) => (
                    <td key={h.variant_id} className="px-4 py-3 text-[11px] text-[var(--text-secondary)]">
                      {h.recurring_complaints.length > 0 ? (
                        <ul className="space-y-1">
                          {h.recurring_complaints.map((c, i) => (
                            <li key={i}>• {c}</li>
                          ))}
                        </ul>
                      ) : (
                        <span className="italic text-[var(--text-muted)]">No extracted complaints yet</span>
                      )}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </main>
  );
}

export default function ComparePage() {
  return (
    <Suspense
      fallback={
        <main className="mx-auto max-w-7xl px-5 py-10 text-sm text-[var(--text-muted)]">
          Loading comparison…
        </main>
      }
    >
      <CompareInner />
    </Suspense>
  );
}
