"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Search, SlidersHorizontal, X } from "lucide-react";
import {
  FEATURE_OPTIONS,
  FeaturePreferencePicker,
  OptionalBudgetInput,
  QUICK_START_CHIPS,
} from "@/components/discovery/discovery-controls";
import { ResearchProgressPanel } from "@/components/discovery/research-progress-panel";
import { BestRecommendationPanel } from "@/components/discovery/best-recommendation-panel";
import {
  type UnifiedDiscoveryCardData,
  UnifiedProductCard,
} from "@/components/discovery/unified-product-card";
import {
  EASE_APPLE,
  ExpandableSection,
  StaggerItem,
  StaggerList,
} from "@/components/motion/motion-primitives";
import {
  listProductCategories,
  runUnifiedDiscovery,
  searchProducts,
  type ProductCategory,
  type UnifiedDiscoveryResponse,
} from "@/lib/discovery-pricing-api";

type SortMode = "relevance" | "price_asc" | "performance" | "portability";

function DiscoverExperience() {
  const router = useRouter();
  const sp = useSearchParams();

  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [query, setQuery] = useState(sp.get("q") ?? "");
  const [category, setCategory] = useState(sp.get("category") ?? "");
  const [budgetMax, setBudgetMax] = useState(sp.get("budgetMax") ?? "");
  const [budgetMin, setBudgetMin] = useState(sp.get("budgetMin") ?? "");
  const [features, setFeatures] = useState<string[]>(
    (sp.get("features") ?? "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
  );
  const [sort, setSort] = useState<SortMode>(
    (["relevance", "price_asc", "performance", "portability"].includes(sp.get("sort") ?? "")
      ? (sp.get("sort") as SortMode)
      : "relevance"),
  );
  const [showFilters, setShowFilters] = useState(false);
  const [compareIds, setCompareIds] = useState<string[]>([]);

  const [results, setResults] = useState<UnifiedDiscoveryCardData[]>([]);
  const [metaInfo, setMetaInfo] = useState<UnifiedDiscoveryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listProductCategories()
      .then((res) => setCategories(res.data))
      .catch(() => {});
  }, []);

  const syncUrl = useCallback(
    (next: {
      q: string;
      category: string;
      budgetMax: string;
      budgetMin: string;
      features: string[];
      sort: SortMode;
    }) => {
      const params = new URLSearchParams();
      if (next.q.trim()) params.set("q", next.q.trim());
      if (next.category) params.set("category", next.category);
      if (next.budgetMax.replace(/[₹,\s]/g, "")) params.set("budgetMax", next.budgetMax.replace(/[₹,\s]/g, ""));
      if (next.budgetMin.replace(/[₹,\s]/g, "")) params.set("budgetMin", next.budgetMin.replace(/[₹,\s]/g, ""));
      if (next.features.length > 0) params.set("features", next.features.join(","));
      if (next.sort !== "relevance") params.set("sort", next.sort);
      const qs = params.toString();
      router.replace(`/discover${qs ? `?${qs}` : ""}`, { scroll: false });
    },
    [router],
  );

  const executeSearch = useCallback(
    async (opts: {
      q: string;
      category: string;
      budgetMax: string;
      budgetMin: string;
      features: string[];
      sort: SortMode;
    }) => {
      setLoading(true);
      setError(null);
      const cleanMax = opts.budgetMax.replace(/[₹,\s]/g, "");
      const cleanMin = opts.budgetMin.replace(/[₹,\s]/g, "");
      try {
        if (!opts.q.trim() && !opts.category && opts.features.length === 0) {
          const browse = await searchProducts({
            q: "",
            sort: "relevance",
            include_demo: true,
            page: 1,
            page_size: 18,
          });
          const mapped: UnifiedDiscoveryCardData[] = browse.data.items.map((it) => ({
            product_id: it.id,
            variant_id: it.default_variant_id ?? it.id,
            slug: it.slug,
            title: it.title,
            brand: it.brand_name,
            variant_label:
              it.variant_count > 1 ? `${it.variant_count} configurations` : "Standard configuration",
            model_number: null,
            is_demo_seed: it.is_demo_seed,
            origin: it.is_demo_seed ? "demo_seed" : "open_world_discovered",
            specifications: [],
            price_state: "unavailable",
            freshness_tier: "unavailable",
            price_inr: null,
            price_notice: "Open product details for full specs and seller pricing.",
            match_reasons: [`Category: ${it.category_name}`],
            tradeoffs: ["Live retail price currently unavailable — open product to check offers"],
          }));
          setResults(mapped);
          setMetaInfo(null);
        } else {
          const res = await runUnifiedDiscovery({
            query: opts.q.trim(),
            category: opts.category || undefined,
            budget_max_inr: cleanMax || undefined,
            budget_min_inr: cleanMin || undefined,
            features: opts.features,
            sort: opts.sort,
            trigger_external: true,
            live_search: true,
          });
          setMetaInfo(res.data);
          setResults(res.data.unified_results ?? []);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load discovery results.");
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    void executeSearch({ q: query, category, budgetMax, budgetMin, features, sort });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const applyAndSearch = (
    patch: Partial<{
      q: string;
      category: string;
      budgetMax: string;
      budgetMin: string;
      features: string[];
      sort: SortMode;
    }>,
  ) => {
    const next = {
      q: patch.q ?? query,
      category: patch.category ?? category,
      budgetMax: patch.budgetMax ?? budgetMax,
      budgetMin: patch.budgetMin ?? budgetMin,
      features: patch.features ?? features,
      sort: patch.sort ?? sort,
    };
    setQuery(next.q);
    setCategory(next.category);
    setBudgetMax(next.budgetMax);
    setBudgetMin(next.budgetMin);
    setFeatures(next.features);
    setSort(next.sort);
    syncUrl(next);
    void executeSearch(next);
  };

  const toggleFeature = (key: string) => {
    const nextFeats = features.includes(key)
      ? features.filter((k) => k !== key)
      : [...features, key];
    applyAndSearch({ features: nextFeats });
  };

  const toggleCompare = (variantId: string) => {
    setCompareIds((prev) =>
      prev.includes(variantId) ? prev.filter((id) => id !== variantId) : [...prev, variantId].slice(0, 4),
    );
  };

  const clearAll = () => {
    applyAndSearch({ q: "", category: "", budgetMax: "", budgetMin: "", features: [], sort: "relevance" });
  };

  const featureLabel = (key: string) =>
    FEATURE_OPTIONS.find((f) => f.key === key)?.label ?? key.replace(/_/g, " ");
  const hasFilters = Boolean(query.trim() || category || budgetMax || budgetMin || features.length > 0);
  const externalFailures =
    metaInfo?.source_status_summary.filter(
      (s) => s.status && !["succeeded", "no_product_exists", "skipped_disabled"].includes(String(s.status)),
    ) ?? [];

  return (
    <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-5 py-8 pb-28">
      {/* Header & Command Search Bar */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-1">
            <h1 className="text-2xl font-semibold tracking-[-0.025em] text-[var(--text-primary)] sm:text-3xl">
              Discover engineering tech
            </h1>
            <p className="text-sm text-[var(--text-secondary)]">
              Unified open-world discovery across verified specs, benchmarks, reviews, and Indian seller pricing.
            </p>
          </div>
          {hasFilters && (
            <div className="flex items-center gap-3">
              <button
                type="button"
                disabled={loading}
                onClick={() => void executeSearch({ q: query, category, budgetMax, budgetMin, features, sort })}
                className="ie-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
              >
                {loading ? "Refreshing…" : "Live refresh"}
              </button>
              <button
                type="button"
                onClick={clearAll}
                className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--accent)] hover:underline"
              >
                Reset filters
              </button>
            </div>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            applyAndSearch({ q: query });
          }}
          className="ie-surface space-y-3 rounded-xl p-3 sm:p-3.5"
        >
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative flex flex-1 items-center">
              <Search
                className="pointer-events-none absolute left-3 h-4 w-4 text-[var(--text-muted)]"
                aria-hidden="true"
              />
              <input
                type="text"
                aria-label="Search products"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Describe what you're looking for... e.g. lightweight gaming laptop for coding"
                className="ie-input w-full rounded-lg py-2.5 pr-3 pl-9 text-sm"
              />
            </div>
            <div className="flex gap-2">
              <button
                type="submit"
                className="ie-btn-primary rounded-lg px-5 py-2.5 text-sm whitespace-nowrap"
              >
                Search
              </button>
              <button
                type="button"
                aria-expanded={showFilters}
                onClick={() => setShowFilters((v) => !v)}
                className="ie-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2.5 text-xs font-medium whitespace-nowrap"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                {showFilters ? "Hide filters" : "Budget & filters"}
              </button>
            </div>
          </div>

          {/* Quick-start chips */}
          <div className="flex flex-wrap gap-1.5 pt-0.5">
            {QUICK_START_CHIPS.slice(0, 9).map((chip) => (
              <button
                key={chip.label}
                type="button"
                onClick={() =>
                  applyAndSearch({
                    q: chip.query,
                    category: chip.category ?? "",
                    features: chip.features ?? [],
                  })
                }
                className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              >
                {chip.label}
              </button>
            ))}
          </div>

          <ExpandableSection isOpen={showFilters}>
            <div className="space-y-4 border-t border-[var(--border-subtle)] pt-4">
              <OptionalBudgetInput
                compact
                budgetMax={budgetMax}
                onChangeMax={(val) => setBudgetMax(val)}
                budgetMin={budgetMin}
                onChangeMin={(val) => setBudgetMin(val)}
              />
              <div className="space-y-2">
                <div className="text-xs font-medium text-[var(--text-secondary)]">
                  Prioritize features
                </div>
                <FeaturePreferencePicker compact selected={features} onToggle={toggleFeature} />
              </div>
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => applyAndSearch({ budgetMax, budgetMin })}
                  className="ie-btn-primary rounded-lg px-4 py-2 text-xs"
                >
                  Apply budget &amp; filters
                </button>
              </div>
            </div>
          </ExpandableSection>
        </form>
      </div>

      {/* Genuine Backend Research Progress / Evidence Summary */}
      <ResearchProgressPanel loading={loading} metaInfo={metaInfo} results={results} />

      {/* Controls Bar */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs text-[var(--text-secondary)] sm:text-sm">
            {loading
              ? "Evaluating matching configurations…"
              : metaInfo?.search_summary ?? `Showing ${results.length} product(s).`}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter by category"
              value={category}
              onChange={(e) => applyAndSearch({ category: e.target.value })}
              className="ie-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="">All categories</option>
              {categories.map((c) => (
                <option key={c.id} value={c.slug}>
                  {c.name} ({c.product_count})
                </option>
              ))}
            </select>

            <select
              aria-label="Sort results"
              value={sort}
              onChange={(e) => applyAndSearch({ sort: e.target.value as SortMode })}
              className="ie-input rounded-lg px-3 py-1.5 text-xs"
            >
              <option value="relevance">Sort: Best match</option>
              <option value="price_asc">Sort: Price low to high</option>
              <option value="performance">Sort: Performance</option>
              <option value="portability">Sort: Portability</option>
            </select>
          </div>
        </div>

        {/* Budget resolution notice */}
        {metaInfo?.budget_resolution && metaInfo.budget_resolution.source !== "none" && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-3.5 py-2 text-xs text-[var(--text-primary)]">
            <span>{metaInfo.budget_resolution.explanation}</span>
            <button
              type="button"
              onClick={() =>
                applyAndSearch({
                  budgetMax: "",
                  budgetMin: "",
                  q: query
                    .replace(
                      /\b(under|below|within)\s*(?:₹|rs\.?|inr)?\s*\d[\d,]*(?:\.\d+)?\s*(?:lakh|lakhs|lac|lacs|l|k)?\b/gi,
                      "",
                    )
                    .trim(),
                })
              }
              className="font-medium text-[var(--accent)] hover:underline"
            >
              Remove budget limit
            </button>
          </div>
        )}

        {/* Applied feature chips */}
        {metaInfo?.applied_features && metaInfo.applied_features.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[var(--text-muted)]">Ranked for:</span>
            {metaInfo.applied_features.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => toggleFeature(f)}
                className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent)]"
              >
                {featureLabel(f)}
                <X className="h-2.5 w-2.5" aria-hidden="true" />
              </button>
            ))}
          </div>
        )}

        {/* Dynamic feature importance weights derived purely from this query */}
        {metaInfo?.dynamic_weights && Object.keys(metaInfo.dynamic_weights).length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-[var(--text-muted)]">Feature weights for this query:</span>
            {Object.entries(metaInfo.dynamic_weights)
              .filter(([, w]) => typeof w === "number" && w >= 0.05)
              .sort((a, b) => b[1] - a[1])
              .map(([dim, w]) => (
                <span
                  key={dim}
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]"
                >
                  <span className="font-sans capitalize">{dim.replace(/_/g, " ")}</span>
                  <strong className="text-[var(--text-primary)]">{Math.round(w * 100)}%</strong>
                </span>
              ))}
          </div>
        )}
      </div>

      {/* Error */}
      {error && (
        <div
          role="alert"
          style={{
            backgroundColor: "var(--error-bg)",
            borderColor: "var(--error-border)",
            color: "var(--error-text)",
          }}
          className="rounded-xl border px-4 py-3 text-sm"
        >
          {error}
        </div>
      )}

      {/* Results Grid */}
      {loading ? (
        <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div
              key={i}
              className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
            >
              <div className="ie-skeleton aspect-[16/9.5] w-full" />
              <div className="space-y-3 p-4">
                <div className="ie-skeleton h-3 w-20 rounded" />
                <div className="ie-skeleton h-4 w-3/4 rounded" />
                <div className="ie-skeleton h-12 w-full rounded-lg" />
                <div className="grid grid-cols-2 gap-1.5">
                  <div className="ie-skeleton h-9 rounded-md" />
                  <div className="ie-skeleton h-9 rounded-md" />
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : results.length === 0 ? (
        <div className="ie-surface space-y-3 rounded-xl p-12 text-center">
          <h2 className="text-base font-medium text-[var(--text-primary)]">
            No matching candidates found
          </h2>
          <p className="mx-auto max-w-lg text-sm leading-relaxed text-[var(--text-secondary)]">
            We could not find products matching those exact constraints.
            {externalFailures.length > 0
              ? ` Note: ${externalFailures.length} external source(s) were unavailable or require credentials.`
              : " Try removing a budget cap, broadening keywords, or exploring via quick chips."}
          </p>
          <button
            type="button"
            onClick={clearAll}
            className="ie-btn-primary rounded-lg px-4 py-2 text-xs"
          >
            Reset search
          </button>
        </div>
      ) : (
        (() => {
          const priced =
            (metaInfo?.priced_results as UnifiedDiscoveryCardData[] | undefined) ??
            results.filter((r) => r.price_inr !== null);
          const unpriced =
            (metaInfo?.unpriced_results as UnifiedDiscoveryCardData[] | undefined) ??
            results.filter((r) => r.price_inr === null);
          return (
            <div className="space-y-10">
              {metaInfo?.best_recommendation && (
                <BestRecommendationPanel recommendation={metaInfo.best_recommendation} />
              )}

              {/* Section A: Products with Price Available */}
              <section aria-labelledby="priced-results-heading" className="space-y-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
                  <div>
                    <h2
                      id="priced-results-heading"
                      className="text-base font-semibold tracking-tight text-[var(--text-primary)]"
                    >
                      Products with Price Available ({priced.length})
                    </h2>
                    <p className="text-xs text-[var(--text-muted)]">
                      Official brand store and trusted Indian retailer prices in INR — ranked dynamically for your query requirements.
                    </p>
                  </div>
                </div>
                {priced.length === 0 ? (
                  <div className="ie-surface rounded-xl p-6 text-center text-xs text-[var(--text-muted)]">
                    No matching products currently have a verified Indian or converted international price.
                  </div>
                ) : (
                  <StaggerList className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
                    {priced.map((item) => (
                      <StaggerItem key={item.variant_id}>
                        <UnifiedProductCard
                          item={item}
                          selectedForCompare={compareIds.includes(item.variant_id)}
                          onToggleCompare={toggleCompare}
                        />
                      </StaggerItem>
                    ))}
                  </StaggerList>
                )}
              </section>

              {/* Section B: Products with Price Unavailable */}
              <section aria-labelledby="unpriced-results-heading" className="space-y-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
                  <div>
                    <h2
                      id="unpriced-results-heading"
                      className="text-base font-semibold tracking-tight text-[var(--text-primary)]"
                    >
                      Products with Price Unavailable ({unpriced.length})
                    </h2>
                    <p className="text-xs text-[var(--text-muted)]">
                      Relevant matches retained with verified specifications; unverified prices are never assumed affordable.
                    </p>
                  </div>
                </div>
                {unpriced.length === 0 ? (
                  <div className="ie-surface rounded-xl p-6 text-center text-xs text-[var(--text-muted)]">
                    Every matching product above has a sourced price available.
                  </div>
                ) : (
                  <StaggerList className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
                    {unpriced.map((item) => (
                      <StaggerItem key={item.variant_id}>
                        <UnifiedProductCard
                          item={item}
                          selectedForCompare={compareIds.includes(item.variant_id)}
                          onToggleCompare={toggleCompare}
                        />
                      </StaggerItem>
                    ))}
                  </StaggerList>
                )}
              </section>
            </div>
          );
        })()
      )}

      {/* Floating Compare Dock */}
      <AnimatePresence>
        {compareIds.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 16, scale: 0.97 }}
            transition={{ duration: 0.24, ease: EASE_APPLE }}
            style={{ boxShadow: "var(--shadow-float)" }}
            className="fixed right-4 bottom-5 left-4 z-30 mx-auto flex max-w-xl items-center justify-between gap-4 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)]/95 px-5 py-3 backdrop-blur-xl"
          >
            <div className="tabular-nums text-[13px] font-medium text-[var(--text-primary)]">
              {compareIds.length} product{compareIds.length === 1 ? "" : "s"} selected for comparison
            </div>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setCompareIds([])}
                className="text-xs font-medium text-[var(--text-muted)] transition-colors hover:text-[var(--text-primary)]"
              >
                Clear
              </button>
              <Link
                href={`/compare?ids=${encodeURIComponent(compareIds.join(","))}`}
                className="ie-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs"
              >
                Compare now
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </main>
  );
}

export default function DiscoverPage() {
  return (
    <Suspense
      fallback={
        <main className="mx-auto max-w-7xl px-5 py-12 text-sm text-[var(--text-muted)]">
          Loading discovery…
        </main>
      }
    >
      <DiscoverExperience />
    </Suspense>
  );
}
