"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, RefreshCw, Search, X } from "lucide-react";
import { EmptyState } from "@/components/empty-state";
import { EASE_APPLE } from "@/components/motion/motion-primitives";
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
  const [collapsedSections, setCollapsedSections] = useState<Record<string, boolean>>({});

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

  const toggleSection = (name: string) => {
    setCollapsedSections((prev) => ({ ...prev, [name]: !prev[name] }));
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
    <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-5 py-8 pb-24">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-[-0.025em] text-[var(--text-primary)] sm:text-3xl">
            Side-by-Side Product Comparison
          </h1>
          <p className="max-w-2xl text-sm text-[var(--text-secondary)]">
            Evaluate 2 to 4 exact configurations symmetrically across verified specifications,
            independent benchmarks, reviews, and live seller pricing.
          </p>
        </div>
        {selectedIds.length >= 2 && (
          <button
            type="button"
            disabled={researching || loading}
            onClick={() => void runComparison(true)}
            className="ie-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${researching ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            {researching ? "Researching missing data…" : "Research missing specs & reviews"}
          </button>
        )}
      </div>

      {/* Selection & Controls */}
      <section className="ie-surface space-y-4 rounded-xl p-4">
        <form onSubmit={handleSearch} className="flex flex-col gap-2 sm:flex-row">
          <div className="relative flex flex-1 items-center">
            <Search
              className="pointer-events-none absolute left-3 h-4 w-4 text-[var(--text-muted)]"
              aria-hidden="true"
            />
            <input
              type="text"
              aria-label="Search products to compare"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search products to add (e.g., Lenovo LOQ, HP Victus, Dell XPS, MSI Katana)…"
              className="ie-input w-full rounded-lg py-2 pr-3 pl-9 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={searchLoading || selectedIds.length >= 4}
            className="ie-btn-primary rounded-lg px-5 py-2 text-xs disabled:opacity-50"
          >
            {searchLoading ? "Searching…" : "Find Variants"}
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--text-secondary)]">
          <span>
            Selected:{" "}
            <strong className="tabular-nums font-mono text-[var(--text-primary)]">
              {selectedIds.length}/4
            </strong>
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
              className="ie-input rounded-md px-2.5 py-1 text-xs"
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
            className="ie-input tabular-nums w-40 rounded-md px-2.5 py-1 text-xs"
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

        <AnimatePresence>
          {searchResults.length > 0 && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.22, ease: EASE_APPLE }}
              className="grid gap-2 overflow-hidden border-t border-[var(--border-subtle)] pt-3 sm:grid-cols-2 lg:grid-cols-4"
            >
              {searchResults.map((item) => {
                const vId = item.default_variant_id;
                const alreadyAdded = vId ? selectedIds.includes(vId) : false;
                return (
                  <div
                    key={item.id}
                    className="flex flex-col justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3 text-xs"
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
                      className="ie-btn-secondary rounded-md px-2.5 py-1 text-[11px] font-medium disabled:opacity-40"
                    >
                      {alreadyAdded ? "Added" : "+ Add to compare"}
                    </button>
                  </div>
                );
              })}
            </motion.div>
          )}
        </AnimatePresence>
      </section>

      {error && (
        <div
          role="alert"
          style={{
            backgroundColor: "var(--error-bg)",
            borderColor: "var(--error-border)",
            color: "var(--error-text)",
          }}
          className="rounded-xl border px-4 py-3 text-xs"
        >
          {error}
        </div>
      )}

      {selectedIds.length === 0 ? (
        <EmptyState
          title="Select 2 to 4 variants to compare"
          description="Search above or open any product on Discover and click Compare to build an aligned technical matrix."
          actionLabel="Browse Discover"
          actionHref="/discover"
        />
      ) : selectedIds.length === 1 ? (
        <div className="ie-surface rounded-xl p-5 text-xs text-[var(--text-secondary)]">
          One variant selected (
          <span className="font-mono text-[var(--text-primary)]">{selectedIds[0]}</span>). Add at
          least one more variant to align specifications, reviews, and prices symmetrically.
        </div>
      ) : loading ? (
        <div className="space-y-4">
          <div className="ie-skeleton h-32 rounded-xl" />
          <div className="ie-skeleton h-80 rounded-xl" />
        </div>
      ) : comparison ? (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.3, ease: EASE_APPLE }}
          className="space-y-5"
        >
          {/* Fair Comparison Verdict */}
          <section
            aria-label="Comparison verdict"
            className="ie-surface rounded-xl p-5 sm:p-6"
            style={
              comparison.verdict.status === "evidence_backed"
                ? { borderColor: "var(--ok-border)" }
                : undefined
            }
          >
            <div className="flex flex-wrap items-center gap-2.5">
              <StatusBadge
                label={
                  comparison.verdict.status === "evidence_backed"
                    ? "Evidence-backed verdict"
                    : "Insufficient evidence for a fair verdict"
                }
                tone={comparison.verdict.status === "evidence_backed" ? "ok" : "warn"}
              />
              <span className="text-xs text-[var(--text-muted)]">
                Workload:{" "}
                {WORKLOAD_OPTIONS.find((w) => w.key === comparison.workload)?.label ??
                  comparison.workload}
              </span>
            </div>
            <p className="mt-3 text-[15px] font-medium leading-relaxed text-[var(--text-primary)]">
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
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {Object.entries(comparison.verdict.other_strengths).map(([vid, strengths]) => {
                  const hdr = comparison.headers.find((h) => h.variant_id === vid);
                  if (!hdr || strengths.length === 0) return null;
                  return (
                    <div
                      key={vid}
                      className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 text-xs"
                    >
                      <div className="font-medium text-[var(--text-primary)]">
                        Where {hdr.product_title} is stronger
                      </div>
                      <ul className="mt-1.5 space-y-1 text-[var(--text-secondary)]">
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
              <div className="mt-4 border-t border-[var(--border-subtle)] pt-3 text-xs text-[var(--text-muted)]">
                <strong className="font-medium text-[var(--text-secondary)]">Uncertainties:</strong>{" "}
                {comparison.verdict.uncertainties.join(" · ")}
              </div>
            )}
            {comparison.verdict.missing_fields_that_could_change_verdict.length > 0 && (
              <div className="mt-1 text-[11px] text-[var(--text-muted)]">
                Missing fields that could change this verdict:{" "}
                {comparison.verdict.missing_fields_that_could_change_verdict
                  .join(", ")
                  .replace(/_/g, " ")}
              </div>
            )}
          </section>

          {/* Aligned Technical Matrix */}
          <div className="ie-surface overflow-x-auto rounded-xl">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]">
                <tr>
                  <th className="sticky left-0 z-10 w-52 min-w-[180px] border-r border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4 align-bottom text-[10px] font-semibold uppercase tracking-widest text-[var(--text-muted)]">
                    Configuration
                  </th>
                  {comparison.headers.map((h) => (
                    <th key={h.variant_id} className="min-w-[230px] p-4 align-top">
                      <div className="flex items-start justify-between gap-2">
                        <div className="space-y-1.5">
                          <Link
                            href={`/products/${encodeURIComponent(h.slug)}?variant=${encodeURIComponent(h.variant_id)}`}
                            className="text-sm font-semibold tracking-tight text-[var(--text-primary)] hover:text-[var(--accent)]"
                          >
                            {h.product_title}
                          </Link>
                          <div className="text-[11px] font-normal text-[var(--text-secondary)]">
                            {h.variant_label}
                          </div>
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            <span className="tabular-nums rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-[10px] font-medium text-[var(--text-primary)]">
                              Fit {Math.round(h.match_score)}/100
                            </span>
                            <StatusBadge
                              label={`${h.evidence_confidence} evidence`}
                              tone={
                                h.evidence_confidence === "high"
                                  ? "ok"
                                  : h.evidence_confidence === "medium"
                                    ? "warn"
                                    : "neutral"
                              }
                            />
                          </div>
                          {/* Spec completeness hairline meter */}
                          <div className="space-y-1 pt-1">
                            <div className="flex items-center justify-between text-[10px] font-normal text-[var(--text-muted)]">
                              <span>Spec coverage</span>
                              <span className="tabular-nums font-mono">{Math.round(h.spec_completeness_pct)}%</span>
                            </div>
                            <div className="h-1 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
                              <div
                                className="h-full rounded-full transition-all duration-500"
                                style={{
                                  width: `${Math.min(100, Math.max(0, h.spec_completeness_pct))}%`,
                                  backgroundColor: "var(--accent)",
                                }}
                              />
                            </div>
                          </div>
                          <div className="tabular-nums pt-1 font-mono text-sm font-semibold text-[var(--text-primary)]">
                            {h.price_inr !== null ? formatINR(Number(h.price_inr)) : "Price unavailable"}
                            <div className="mt-0.5 text-[10px] font-normal text-[var(--text-muted)]">
                              {h.price_source_kind === "converted_international_reference"
                                ? `Intl. ref.${
                                    h.price_provenance?.native_price && h.price_provenance?.native_currency
                                      ? ` (${Number(h.price_provenance.native_price).toLocaleString()} ${h.price_provenance.native_currency})`
                                      : ""
                                  }${h.price_provenance?.is_family_level_price ? " · family" : ""}`
                                : h.price_source_kind === "verified_indian_live"
                                  ? "Verified Indian retailer offer"
                                  : h.price_source_kind === "cached_indian_retailer"
                                    ? "Cached Indian retailer offer"
                                    : h.price_state === "unavailable"
                                      ? "No INR price available"
                                      : h.price_state}
                            </div>
                            {h.budget_status &&
                              h.budget_status.status !== "no_budget_limit" &&
                              h.budget_status.status !== "price_unavailable" && (
                                <div
                                  className="mt-1 inline-block rounded px-1.5 py-0.5 text-[10px] font-medium"
                                  style={
                                    h.budget_status.status === "within_budget" ||
                                    h.budget_status.status === "at_budget"
                                      ? { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)" }
                                      : h.budget_status.status === "slightly_over_budget"
                                        ? { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" }
                                        : { backgroundColor: "var(--error-bg)", color: "var(--error-text)" }
                                  }
                                >
                                  {h.budget_status.label}
                                </div>
                              )}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => removeVariant(h.variant_id)}
                          aria-label={`Remove ${h.product_title}`}
                          className="rounded p-1 text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--error-text)]"
                        >
                          <X className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>

              <tbody className="divide-y divide-[var(--border-subtle)]">
                {comparison.sections.map((sec) => {
                  const isCollapsed = Boolean(collapsedSections[sec.section]);
                  return (
                    <React.Fragment key={sec.section}>
                      <tr className="bg-[var(--bg-elevated)]/65">
                        <td colSpan={comparison.headers.length + 1} className="p-0">
                          <button
                            type="button"
                            aria-expanded={!isCollapsed}
                            onClick={() => toggleSection(sec.section)}
                            className="flex w-full items-center justify-between px-4 py-2.5 text-left text-[11px] font-semibold uppercase tracking-widest text-[var(--accent)] transition-colors hover:bg-[var(--bg-subtle)]/60"
                          >
                            <span>
                              {sec.section}{" "}
                              <span className="font-mono font-normal text-[var(--text-muted)]">
                                ({sec.rows.length})
                              </span>
                            </span>
                            <ChevronDown
                              className={`h-3.5 w-3.5 transition-transform duration-200 ${
                                isCollapsed ? "-rotate-90" : ""
                              }`}
                              aria-hidden="true"
                            />
                          </button>
                        </td>
                      </tr>
                      {!isCollapsed &&
                        sec.rows.map((row) => (
                          <tr
                            key={row.attr_key}
                            className={`transition-colors hover:bg-[var(--bg-elevated)]/40 ${
                              row.has_difference ? "bg-[var(--accent-soft)]/25" : ""
                            }`}
                          >
                            <td className="sticky left-0 z-10 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2.5 font-medium text-[var(--text-secondary)]">
                              <div className="flex items-center justify-between gap-2">
                                <span>{row.label}</span>
                                {row.has_difference && (
                                  <span className="rounded border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent)]">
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
                                        ? "italic text-[var(--text-muted)]"
                                        : "tabular-nums font-mono text-[11px]"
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
                  );
                })}

                {/* Review Evidence Summary */}
                <tr className="bg-[var(--bg-elevated)]/65">
                  <td
                    colSpan={comparison.headers.length + 1}
                    className="px-4 py-2.5 text-[11px] font-semibold uppercase tracking-widest text-[var(--accent)]"
                  >
                    Review Evidence &amp; Ownership Insights
                  </td>
                </tr>
                <tr>
                  <td className="sticky left-0 z-10 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 font-medium text-[var(--text-secondary)]">
                    Coverage
                  </td>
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
                  <td className="sticky left-0 z-10 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 font-medium text-[var(--text-secondary)]">
                    Recurring strengths
                  </td>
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
                  <td className="sticky left-0 z-10 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 font-medium text-[var(--text-secondary)]">
                    Recurring complaints
                  </td>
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
        </motion.div>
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
