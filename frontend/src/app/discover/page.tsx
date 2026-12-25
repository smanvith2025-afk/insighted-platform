"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  FEATURE_OPTIONS,
  FeaturePreferencePicker,
  OptionalBudgetInput,
  QUICK_START_CHIPS,
} from "@/components/discovery/discovery-controls";
import {
  type UnifiedDiscoveryCardData,
  UnifiedProductCard,
} from "@/components/discovery/unified-product-card";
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
          // Browsing mode with no query yet: show representative engineering gear cleanly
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
            variant_label: it.variant_count > 1 ? `${it.variant_count} configurations` : "Standard configuration",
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

  // Run initial search when URL loads
  useEffect(() => {
    void executeSearch({ q: query, category, budgetMax, budgetMin, features, sort });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Re-run cleanly whenever user applies controls via explicit helper
  const applyAndSearch = (patch: Partial<{
    q: string;
    category: string;
    budgetMax: string;
    budgetMin: string;
    features: string[];
    sort: SortMode;
  }>) => {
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

  const featureLabel = (key: string) => FEATURE_OPTIONS.find((f) => f.key === key)?.label ?? key.replace(/_/g, " ");
  const hasFilters = Boolean(query.trim() || category || budgetMax || budgetMin || features.length > 0);
  const externalFailures =
    metaInfo?.source_status_summary.filter(
      (s) => s.status && !["succeeded", "no_product_exists", "skipped_disabled"].includes(String(s.status)),
    ) ?? [];

  return (
    <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-5 py-8 pb-24">
      {/* Header & Unified Search Bar */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-3xl">
              Discover engineering tech
            </h1>
            <p className="text-sm text-[var(--text-secondary)]">
              One unified search combining our curated catalogue and authorized external discovery.
            </p>
          </div>
          {hasFilters && (
            <button
              type="button"
              onClick={clearAll}
              className="text-xs font-medium text-[var(--accent)] hover:underline"
            >
              Clear all filters
            </button>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            applyAndSearch({ q: query });
          }}
          className="ie-surface space-y-4 rounded-2xl p-4"
        >
          <div className="flex flex-col gap-2.5 sm:flex-row">
            <input
              type="text"
              aria-label="Search products"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Describe what you're looking for... e.g. lightweight gaming laptop for coding"
              className="ie-input flex-1 rounded-xl px-4 py-2.5 text-sm"
            />
            <button type="submit" className="ie-btn-primary rounded-xl px-6 py-2.5 text-sm whitespace-nowrap">
              Search
            </button>
            <button
              type="button"
              aria-expanded={showFilters}
              onClick={() => setShowFilters((v) => !v)}
              className="ie-btn-secondary rounded-xl px-4 py-2.5 text-xs font-medium whitespace-nowrap"
            >
              {showFilters ? "Hide budget & filters" : "Budget & filters"}
            </button>
          </div>

          {/* Quick chips */}
          <div className="flex flex-wrap gap-1.5">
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
                className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-1 text-xs text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)]"
              >
                {chip.label}
              </button>
            ))}
          </div>

          {/* Expandable budget & feature controls */}
          {showFilters && (
            <div className="space-y-4 border-t border-[var(--border-subtle)] pt-4">
              <OptionalBudgetInput
                compact
                budgetMax={budgetMax}
                onChangeMax={(val) => setBudgetMax(val)}
                budgetMin={budgetMin}
                onChangeMin={(val) => setBudgetMin(val)}
              />
              <div className="space-y-2">
                <div className="text-xs font-medium text-[var(--text-secondary)]">Prioritize features</div>
                <FeaturePreferencePicker compact selected={features} onToggle={toggleFeature} />
              </div>
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => applyAndSearch({ budgetMax, budgetMin })}
                  className="ie-btn-primary rounded-xl px-4 py-2 text-xs"
                >
                  Apply budget &amp; filters
                </button>
              </div>
            </div>
          )}
        </form>
      </div>

      {/* Controls Bar: Category, Sort, Summary, Budget Explanation */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm text-[var(--text-secondary)]">
            {loading
              ? "Searching matching options…"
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

        {/* Budget resolution explanation banner */}
        {metaInfo?.budget_resolution && metaInfo.budget_resolution.source !== "none" && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-4 py-2.5 text-xs text-[var(--text-primary)]">
            <span>{metaInfo.budget_resolution.explanation}</span>
            <button
              type="button"
              onClick={() => applyAndSearch({ budgetMax: "", budgetMin: "", q: query.replace(/\b(under|below|within)\s*(?:₹|rs\.?|inr)?\s*\d[\d,]*(?:\.\d+)?\s*(?:lakh|lakhs|lac|lacs|l|k)?\b/gi, "").trim() })}
              className="font-semibold text-[var(--accent)] hover:underline"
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
                className="rounded-full bg-[var(--accent-soft)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent)]"
              >
                {featureLabel(f)} ✕
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Error */}
      {error && (
        <div role="alert" className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      {/* Results Grid */}
      {loading ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} className="ie-surface h-64 animate-pulse rounded-2xl opacity-60" />
          ))}
        </div>
      ) : results.length === 0 ? (
        <div className="ie-surface space-y-3 rounded-2xl p-10 text-center">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            No matching candidates found
          </h2>
          <p className="mx-auto max-w-lg text-sm text-[var(--text-secondary)]">
            We could not find products matching those exact constraints.
            {externalFailures.length > 0
              ? ` Note: ${externalFailures.length} external source(s) were unavailable or require credentials.`
              : " Try removing a budget cap, broadening keywords, or exploring via quick chips."}
          </p>
          <button type="button" onClick={clearAll} className="ie-btn-primary rounded-xl px-4 py-2 text-xs">
            Reset search
          </button>
        </div>
      ) : (
        <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {results.map((item) => (
            <UnifiedProductCard
              key={item.variant_id}
              item={item}
              selectedForCompare={compareIds.includes(item.variant_id)}
              onToggleCompare={toggleCompare}
            />
          ))}
        </div>
      )}

      {/* Sticky Compare Bar */}
      {compareIds.length > 0 && (
        <div className="fixed right-4 bottom-4 left-4 z-30 mx-auto flex max-w-2xl items-center justify-between gap-4 rounded-2xl border border-[var(--accent)] bg-[var(--bg-surface)] px-5 py-3 shadow-2xl">
          <div className="text-sm font-medium text-[var(--text-primary)]">
            {compareIds.length} product{compareIds.length === 1 ? "" : "s"} selected for comparison
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setCompareIds([])}
              className="text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            >
              Clear
            </button>
            <Link
              href={`/compare?ids=${encodeURIComponent(compareIds.join(","))}`}
              className="ie-btn-primary rounded-xl px-4 py-2 text-xs"
            >
              Compare now →
            </Link>
          </div>
        </div>
      )}
    </main>
  );
}

export default function DiscoverPage() {
  return (
    <Suspense fallback={<main className="mx-auto max-w-7xl px-5 py-12 text-sm text-[var(--text-muted)]">Loading discovery…</main>}>
      <DiscoverExperience />
    </Suspense>
  );
}
