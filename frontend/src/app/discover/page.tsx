"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import { PaginationControls } from "@/components/pagination-controls";
import {
  PriceFreshnessBadge,
  PricingDisclosureNote,
} from "@/components/pricing/price-freshness-badge";
import { StatusBadge } from "@/components/status-badge";
import {
  listProductCategories,
  runOpenWorldDiscovery,
  searchProducts,
  type OpenWorldSearchResult,
  type ProductCategory,
  type ProductSearchCard,
} from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

export default function DiscoverPage() {
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [query, setQuery] = useState("");
  const [categorySlug, setCategorySlug] = useState("");
  const [sort, setSort] = useState<"relevance" | "title_asc" | "title_desc" | "newest">("relevance");
  const [includeDemo, setIncludeDemo] = useState(true);
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<ProductSearchCard[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [parsedNotes, setParsedNotes] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [owdLoading, setOwdLoading] = useState(false);
  const [owdResult, setOwdResult] = useState<OpenWorldSearchResult | null>(null);
  const [owdError, setOwdError] = useState<string | null>(null);

  useEffect(() => {
    listProductCategories()
      .then((res) => setCategories(res.data))
      .catch(() => {
        /* non-fatal filter preload */
      });
  }, []);

  const loadCatalog = useCallback(
    async (targetPage: number) => {
      setLoading(true);
      setError(null);
      try {
        const res = await searchProducts({
          q: query,
          category_slug: categorySlug || undefined,
          include_demo: includeDemo,
          sort,
          page: targetPage,
          page_size: 18,
        });
        setItems(res.data.items);
        setParsedNotes(res.data.parsed_filters.notes ?? []);
        setTotal(res.meta.total ?? res.data.items.length);
        setTotalPages(res.meta.total_pages ?? 1);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to search product catalogue.");
      } finally {
        setLoading(false);
      }
    },
    [query, categorySlug, includeDemo, sort],
  );

  useEffect(() => {
    void loadCatalog(page);
  }, [loadCatalog, page]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    void loadCatalog(1);
  };

  const handleOpenWorldSearch = async () => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setOwdError("Enter at least 2 characters (e.g., laptop model, RTX 4060, oscilloscope) to run open-world discovery.");
      return;
    }
    setOwdLoading(true);
    setOwdError(null);
    try {
      const res = await runOpenWorldDiscovery({
        query: trimmed,
        category: categorySlug || undefined,
        trigger_external: true,
      });
      setOwdResult(res.data);
    } catch (err) {
      setOwdError(err instanceof Error ? err.message : "Open-world discovery failed.");
    } finally {
      setOwdLoading(false);
    }
  };

  const hasDemoItems = items.some((i) => i.is_demo_seed);

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-[#e6ecf5]">
          Product Discovery
        </h1>
        <p className="text-sm text-[#98a4b8]">
          Search verified engineering hardware, textbooks, instruments, and laptops—or trigger
          real-time open-world discovery for models not yet in the catalogue.
        </p>
      </div>

      <PricingDisclosureNote demo={hasDemoItems} />

      <form
        onSubmit={handleSearchSubmit}
        className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-4"
      >
        <div className="flex flex-col gap-3 sm:flex-row">
          <input
            type="text"
            aria-label="Search products"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g., HP ProBook 450 G10, Casio fx-991CW, Fluke multimeter, RTX 4070 laptop…"
            className="flex-1 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3.5 py-2 text-sm text-[#e6ecf5] placeholder-[#98a4b8]/60 focus:border-[#38bdf8] focus:outline-none"
          />
          <button
            type="submit"
            className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14] transition-opacity hover:opacity-90"
          >
            Search Catalogue
          </button>
          <button
            type="button"
            disabled={owdLoading}
            onClick={handleOpenWorldSearch}
            className="rounded-lg border border-[#38bdf8]/50 bg-[#171d2a] px-4 py-2 text-xs font-semibold text-[#38bdf8] transition-colors hover:border-[#38bdf8] disabled:opacity-50"
          >
            {owdLoading ? "Discovering…" : "Open-World Discover"}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs text-[#98a4b8]">
          <select
            aria-label="Category filter"
            value={categorySlug}
            onChange={(e) => {
              setCategorySlug(e.target.value);
              setPage(1);
            }}
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          >
            <option value="">All categories</option>
            {categories.map((cat) => (
              <option key={cat.id} value={cat.slug}>
                {cat.name} ({cat.product_count})
              </option>
            ))}
          </select>

          <select
            aria-label="Sort order"
            value={sort}
            onChange={(e) => {
              setSort(e.target.value as typeof sort);
              setPage(1);
            }}
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          >
            <option value="relevance">Sort: Relevance</option>
            <option value="title_asc">Sort: Title A–Z</option>
            <option value="title_desc">Sort: Title Z–A</option>
            <option value="newest">Sort: Newest</option>
          </select>

          <label className="inline-flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={includeDemo}
              onChange={(e) => {
                setIncludeDemo(e.target.checked);
                setPage(1);
              }}
              className="rounded border-[#232b3b] bg-[#0b0e14]"
            />
            Include starter demo items
          </label>
        </div>

        {parsedNotes.length > 0 && (
          <div className="flex flex-wrap gap-2 pt-1">
            {parsedNotes.map((note, idx) => (
              <span
                key={idx}
                className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2 py-0.5 font-mono text-[10px] text-[#98a4b8]"
              >
                {note}
              </span>
            ))}
          </div>
        )}
      </form>

      {owdError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200"
        >
          {owdError}
        </div>
      )}

      {owdResult && (
        <section
          aria-label="Open-world discovery results"
          className="space-y-3 rounded-xl border border-[#38bdf8]/40 bg-[#121721] p-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[#e6ecf5]">
                Real-Time Open-World Discovery
              </h2>
              <p className="text-xs text-[#98a4b8]">
                Job <span className="font-mono">{owdResult.job_id.slice(0, 8)}</span> · Status:{" "}
                <span className="font-mono text-[#e6ecf5]">{owdResult.status}</span>
                {owdResult.cache_hit ? " · Cache hit" : ""}
              </p>
            </div>
            <StatusBadge
              label={`${owdResult.initial_verified_discoveries.length} new verified`}
              tone={owdResult.initial_verified_discoveries.length > 0 ? "ok" : "neutral"}
            />
          </div>

          {owdResult.initial_verified_discoveries.length === 0 ? (
            <p className="text-xs text-[#98a4b8]">
              No new verified out-of-catalogue products were returned for this query across
              enabled authorized sources. Ambiguous candidates remain quarantined and excluded.
            </p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {owdResult.initial_verified_discoveries.map((card) => (
                <div
                  key={card.variant_id}
                  className="flex flex-col justify-between gap-3 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-4"
                >
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge label={card.brand ?? "Unknown Brand"} tone="neutral" />
                      {card.is_demo_seed && <DemoDataBanner compact />}
                    </div>
                    <h3 className="text-sm font-medium text-[#e6ecf5]">{card.title}</h3>
                    {card.model_number && (
                      <p className="font-mono text-[11px] text-[#98a4b8]">
                        Model: {card.model_number}
                      </p>
                    )}
                  </div>
                  <div className="space-y-2 border-t border-[#232b3b] pt-2.5">
                    <PriceFreshnessBadge priceState={card.price_state} />
                    <div className="font-mono text-sm font-semibold text-[#e6ecf5]">
                      {card.price_inr ? formatINR(Number(card.price_inr)) : "Price not yet available"}
                    </div>
                    {card.price_notice && (
                      <p className="text-[11px] text-[#98a4b8]">{card.price_notice}</p>
                    )}
                    <Link
                      href={`/products/${encodeURIComponent(card.slug || card.product_id)}`}
                      className="inline-block text-xs font-medium text-[#38bdf8] hover:underline"
                    >
                      View details &amp; specs →
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {hasDemoItems && (
        <DemoDataBanner label="Sample / Demo Product Catalogue — Starter Dataset" />
      )}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div
              key={idx}
              className="h-36 animate-pulse rounded-xl border border-[#232b3b] bg-[#121721]"
            />
          ))}
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          title="No matching products in catalogue"
          description="Try broadening your search terms, clearing category filters, or clicking Open-World Discover to search authorized external sources."
        />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {items.map((item) => (
              <Link
                key={item.id}
                href={`/products/${encodeURIComponent(item.slug)}`}
                className="group flex flex-col justify-between rounded-xl border border-[#232b3b] bg-[#121721] p-4 transition-colors hover:border-[#38bdf8]/60"
              >
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[10px] uppercase tracking-wider text-[#38bdf8]">
                      {item.category_name}
                    </span>
                    {item.is_demo_seed && <DemoDataBanner compact />}
                  </div>
                  <h2 className="text-sm font-semibold text-[#e6ecf5] group-hover:text-[#38bdf8]">
                    {item.title}
                  </h2>
                  {item.description && (
                    <p className="line-clamp-2 text-xs text-[#98a4b8]">{item.description}</p>
                  )}
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-[#232b3b] pt-2.5 text-[11px] text-[#98a4b8]">
                  <span>{item.brand_name ?? "Unbranded / Generic"}</span>
                  <span className="font-mono">
                    {item.variant_count} variant{item.variant_count === 1 ? "" : "s"}
                  </span>
                </div>
              </Link>
            ))}
          </div>
          <PaginationControls
            page={page}
            totalPages={totalPages}
            total={total}
            onPageChange={(next) => setPage(next)}
          />
        </>
      )}
    </main>
  );
}
