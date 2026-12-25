"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import {
  PriceFreshnessBadge,
  PricingDisclosureNote,
} from "@/components/pricing/price-freshness-badge";
import { StatusBadge } from "@/components/status-badge";
import {
  compareVariantOffers,
  compareVariantSpecs,
  getVariantReviews,
  searchProducts,
  type CompareSpecsResponse,
  type ComparisonResponse,
  type ProductSearchCard,
  type VariantReviewsSummary,
} from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

function CompareInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialIds = (searchParams.get("ids") ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 4);

  const [selectedIds, setSelectedIds] = useState<string[]>(initialIds);
  const [diffOnly, setDiffOnly] = useState(false);
  const [budgetCapInr, setBudgetCapInr] = useState("");

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<ProductSearchCard[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);

  const [specComparison, setSpecComparison] = useState<CompareSpecsResponse | null>(null);
  const [offerMap, setOfferMap] = useState<Record<string, ComparisonResponse>>({});
  const [reviewMap, setReviewMap] = useState<Record<string, VariantReviewsSummary>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const syncUrl = useCallback(
    (ids: string[]) => {
      const url = ids.length > 0 ? `/compare?ids=${encodeURIComponent(ids.join(","))}` : "/compare";
      router.replace(url, { scroll: false });
    },
    [router],
  );

  const addVariant = (variantId: string) => {
    if (!variantId || selectedIds.includes(variantId) || selectedIds.length >= 4) return;
    const next = [...selectedIds, variantId];
    setSelectedIds(next);
    syncUrl(next);
  };

  const removeVariant = (variantId: string) => {
    const next = selectedIds.filter((id) => id !== variantId);
    setSelectedIds(next);
    syncUrl(next);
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

  useEffect(() => {
    if (selectedIds.length === 0) {
      setSpecComparison(null);
      setOfferMap({});
      setReviewMap({});
      setError(null);
      return;
    }

    let cancelled = false;
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        if (selectedIds.length >= 2) {
          const specRes = await compareVariantSpecs(selectedIds, diffOnly);
          if (!cancelled) setSpecComparison(specRes.data);
        } else {
          if (!cancelled) setSpecComparison(null);
        }

        const offerEntries = await Promise.allSettled(
          selectedIds.map(async (id) => {
            const res = await compareVariantOffers(id, {
              budgetCapInr: budgetCapInr.trim() || undefined,
            });
            return [id, res.data] as const;
          }),
        );
        const reviewEntries = await Promise.allSettled(
          selectedIds.map(async (id) => {
            const res = await getVariantReviews(id);
            return [id, res.data] as const;
          }),
        );

        if (!cancelled) {
          const nextOffers: Record<string, ComparisonResponse> = {};
          for (const e of offerEntries) {
            if (e.status === "fulfilled") nextOffers[e.value[0]] = e.value[1];
          }
          const nextReviews: Record<string, VariantReviewsSummary> = {};
          for (const e of reviewEntries) {
            if (e.status === "fulfilled") nextReviews[e.value[0]] = e.value[1];
          }
          setOfferMap(nextOffers);
          setReviewMap(nextReviews);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load product comparison.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [selectedIds, diffOnly, budgetCapInr]);

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-[#e6ecf5]">
          Side-by-Side Product Comparison
        </h1>
        <p className="text-sm text-[#98a4b8]">
          Compare 2 to 4 exact product variants across verified specifications, seller pricing,
          freshness, ranking rationale, and student durability evidence. Missing fields stay blank.
        </p>
      </div>

      <PricingDisclosureNote demo />

      <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-4">
        <form onSubmit={handleSearch} className="flex flex-col gap-3 sm:flex-row">
          <input
            type="text"
            aria-label="Search products to compare"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search products to add (e.g., Casio, Fluke, Mitutoyo, laptop)…"
            className="flex-1 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-sm text-[#e6ecf5] placeholder-[#98a4b8]/60 focus:border-[#38bdf8] focus:outline-none"
          />
          <button
            type="submit"
            disabled={searchLoading || selectedIds.length >= 4}
            className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14] disabled:opacity-50"
          >
            {searchLoading ? "Searching…" : "Find Variants"}
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-4 text-xs text-[#98a4b8]">
          <span>
            Selected: <strong className="font-mono text-[#e6ecf5]">{selectedIds.length}/4</strong>
          </span>
          <label className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={diffOnly}
              onChange={(e) => setDiffOnly(e.target.checked)}
            />
            Show differences only
          </label>
          <input
            type="number"
            min="1"
            aria-label="Budget cap INR"
            value={budgetCapInr}
            onChange={(e) => setBudgetCapInr(e.target.value)}
            placeholder="Budget cap (INR)"
            className="w-40 rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1 text-xs text-[#e6ecf5]"
          />
          {selectedIds.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setSelectedIds([]);
                syncUrl([]);
              }}
              className="text-xs text-rose-300 hover:underline"
            >
              Clear all
            </button>
          )}
        </div>

        {searchResults.length > 0 && (
          <div className="grid gap-2 border-t border-[#232b3b] pt-3 sm:grid-cols-2 lg:grid-cols-4">
            {searchResults.map((item) => {
              const vId = item.default_variant_id;
              const alreadyAdded = vId ? selectedIds.includes(vId) : false;
              return (
                <div
                  key={item.id}
                  className="flex flex-col justify-between gap-2 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs"
                >
                  <div>
                    <div className="font-medium text-[#e6ecf5]">{item.title}</div>
                    <div className="text-[11px] text-[#98a4b8]">
                      {item.brand_name ?? "Generic"} · {item.category_name}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={!vId || alreadyAdded || selectedIds.length >= 4}
                    onClick={() => vId && addVariant(vId)}
                    className="rounded-md border border-[#38bdf8]/50 bg-[#171d2a] px-2.5 py-1 text-[11px] font-medium text-[#38bdf8] disabled:opacity-40"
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
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {selectedIds.length === 0 ? (
        <EmptyState
          title="Select 2 to 4 variants to compare"
          description="Search above or open any product detail page and click Compare variant."
          actionLabel="Browse Discover"
          actionHref="/discover"
        />
      ) : selectedIds.length === 1 ? (
        <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-5 text-xs text-[#98a4b8]">
          One variant selected (<span className="font-mono text-[#e6ecf5]">{selectedIds[0]}</span>).
          Add at least one more variant to align specification rows and pricing side by side.
        </div>
      ) : loading ? (
        <div className="h-64 animate-pulse rounded-xl border border-[#232b3b] bg-[#121721]" />
      ) : specComparison ? (
        <div className="space-y-4">
          {specComparison.unverified_warnings.length > 0 && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
              {specComparison.unverified_warnings.join(" · ")}
            </div>
          )}

          {/* Desktop Comparison Matrix */}
          <div className="overflow-x-auto rounded-xl border border-[#232b3b] bg-[#121721]">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#232b3b] bg-[#0b0e14]">
                <tr>
                  <th className="w-44 p-3 text-[10px] font-semibold uppercase tracking-wider text-[#98a4b8]">
                    Dimension
                  </th>
                  {specComparison.variants.map((v) => (
                    <th key={v.id} className="min-w-[200px] p-3 align-top">
                      <div className="flex items-start justify-between gap-2">
                        <div className="space-y-1">
                          <div className="font-semibold text-[#e6ecf5]">{v.product_title}</div>
                          <div className="font-normal text-[#98a4b8]">{v.variant_label}</div>
                          <div className="font-mono text-[10px] text-[#98a4b8]">
                            Model: {v.model_number ?? "Unspecified"} · {v.region_code}
                          </div>
                          {v.is_demo_seed && <DemoDataBanner compact />}
                        </div>
                        <button
                          type="button"
                          onClick={() => removeVariant(v.id)}
                          aria-label={`Remove ${v.product_title}`}
                          className="rounded border border-[#232b3b] px-1.5 py-0.5 text-[10px] text-rose-300 hover:border-rose-500/60"
                        >
                          Remove
                        </button>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232b3b]/60">
                <tr>
                  <td className="p-3 font-medium text-[#98a4b8]">Best Offer &amp; Freshness</td>
                  {specComparison.variants.map((v) => {
                    const cmp = offerMap[v.id];
                    const best = cmp?.winners.best_value ?? cmp?.winners.cheapest ?? null;
                    return (
                      <td key={v.id} className="space-y-1 p-3 align-top">
                        {best ? (
                          <>
                            <div className="font-mono text-sm font-semibold text-emerald-300">
                              {formatINR(
                                Number(best.offer.comparable_total_inr ?? best.offer.base_known_cost_inr),
                              )}
                            </div>
                            <PriceFreshnessBadge
                              priceState={best.offer.price_state}
                              freshnessTier={best.offer.freshness_tier}
                            />
                            <div className="text-[11px] text-[#98a4b8]">
                              {best.offer.seller.name}
                              {best.offer.shipping_unknown ? " · Shipping unknown" : ""}
                            </div>
                            <p className="text-[10px] text-[#98a4b8]">
                              {best.explanation.summary}
                            </p>
                          </>
                        ) : (
                          <>
                            <PriceFreshnessBadge priceState="unavailable" />
                            <div className="text-[11px] text-[#98a4b8]">
                              No active verified offer
                            </div>
                          </>
                        )}
                      </td>
                    );
                  })}
                </tr>

                <tr>
                  <td className="p-3 font-medium text-[#98a4b8]">Review &amp; Trust Evidence</td>
                  {specComparison.variants.map((v) => {
                    const rv = reviewMap[v.id];
                    return (
                      <td key={v.id} className="space-y-1 p-3 align-top text-[11px] text-[#98a4b8]">
                        {rv ? (
                          <>
                            <div>
                              <strong className="text-[#e6ecf5]">{rv.review_count}</strong> reviews ·{" "}
                              <strong className="text-[#e6ecf5]">
                                {rv.student_experience_count}
                              </strong>{" "}
                              student reports
                            </div>
                            {rv.student_experience_count > 0 && (
                              <div>
                                Recommended: {rv.endorsement_counts.recommended ?? 0} · Failures:{" "}
                                {rv.failure_reports_count}
                              </div>
                            )}
                            {rv.brand_reliability && (
                              <StatusBadge
                                label={`Brand: ${rv.brand_reliability.reliability_band}`}
                                tone="neutral"
                              />
                            )}
                          </>
                        ) : (
                          <span>—</span>
                        )}
                      </td>
                    );
                  })}
                </tr>

                {specComparison.attribute_rows.map((row) => (
                  <tr
                    key={row.attr_key}
                    className={!row.all_equal ? "bg-[#171d2a]/50" : undefined}
                  >
                    <td className="p-3 align-top">
                      <div className="font-medium text-[#e6ecf5]">{row.label}</div>
                      {!row.all_equal && (
                        <span className="font-mono text-[10px] text-[#38bdf8]">Differs</span>
                      )}
                    </td>
                    {row.values.map((val) => (
                      <td key={val.variant_id} className="p-3 align-top">
                        <div className="text-[#e6ecf5]">
                          {val.display_value === "Not verified" ? "—" : val.display_value}
                        </div>
                        {val.display_value !== "Not verified" && (
                          <div className="mt-0.5 font-mono text-[10px] text-[#98a4b8]">
                            {val.is_verified ? "Verified" : "Unverified"}
                            {val.source_type ? ` · ${val.source_type}` : ""}
                          </div>
                        )}
                      </td>
                    ))}
                  </tr>
                ))}

                <tr>
                  <td className="p-3 font-medium text-[#98a4b8]">Details</td>
                  {specComparison.variants.map((v) => (
                    <td key={v.id} className="p-3">
                      <Link
                        href={`/products/${encodeURIComponent(v.product_slug || v.product_id)}`}
                        className="text-[#38bdf8] hover:underline"
                      >
                        Open product page →
                      </Link>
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
        <main className="mx-auto max-w-6xl px-6 py-10 text-xs text-[#98a4b8]">
          Loading comparison…
        </main>
      }
    >
      <CompareInner />
    </Suspense>
  );
}
