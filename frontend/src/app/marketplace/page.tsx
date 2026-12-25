"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { StatusBadge } from "@/components/status-badge";
import { formatINR } from "@/lib/format";
import { type MarketplaceListing, searchMarketplaceListings } from "@/lib/ecosystem-api";

export default function MarketplacePage() {
  const [items, setItems] = useState<MarketplaceListing[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [condition, setCondition] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [location, setLocation] = useState("");
  const [sort, setSort] = useState("newest");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await searchMarketplaceListings({
        q: q || undefined,
        condition_grade: condition || undefined,
        max_price: maxPrice || undefined,
        coarse_location: location || undefined,
        sort,
      });
      setItems(res.data);
      setTotal(res.meta.total ?? res.data.length);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load marketplace listings.");
    } finally {
      setLoading(false);
    }
  }, [q, condition, maxPrice, location, sort]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold text-[#e6ecf5]">Student Marketplace</h1>
          <p className="text-sm text-[#98a4b8]">
            Non-custodial peer exchange for used engineering gear. Student-listed prices are always
            distinguished from verified retail offers.
          </p>
        </div>
        <div className="flex gap-2">
          <Link
            href="/marketplace/my-listings"
            className="rounded-lg border border-[#232b3b] bg-[#121721] px-3 py-2 text-xs text-[#e6ecf5] hover:border-[#38bdf8]/50"
          >
            My Listings &amp; Saved
          </Link>
          <Link
            href="/marketplace/create"
            className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14]"
          >
            + Post Listing
          </Link>
        </div>
      </div>

      <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
        Non-custodial notice: InsightEd does not process payments, escrow, or deposits. Always verify
        hardware in person on campus.
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void load();
        }}
        className="grid gap-3 rounded-xl border border-[#232b3b] bg-[#121721] p-4 sm:grid-cols-6"
      >
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search model, title, brand…"
          aria-label="Search marketplace"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5] sm:col-span-2"
        />
        <select
          value={condition}
          onChange={(e) => setCondition(e.target.value)}
          aria-label="Condition grade"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
        >
          <option value="">All Grades</option>
          <option value="A">Grade A (Like New)</option>
          <option value="B">Grade B (Good)</option>
          <option value="C">Grade C (Fair)</option>
          <option value="D">Grade D (For Parts)</option>
        </select>
        <input
          type="number"
          min="0"
          value={maxPrice}
          onChange={(e) => setMaxPrice(e.target.value)}
          placeholder="Max ₹"
          aria-label="Maximum price"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
        />
        <input
          value={location}
          onChange={(e) => setLocation(e.target.value)}
          placeholder="Campus / Area"
          aria-label="Coarse location"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
        />
        <select
          value={sort}
          onChange={(e) => setSort(e.target.value)}
          aria-label="Sort listings"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
        >
          <option value="newest">Newest</option>
          <option value="price_asc">Price: Low to High</option>
          <option value="price_desc">Price: High to Low</option>
        </select>
      </form>

      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          {err}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-[#98a4b8]">Loading marketplace listings…</p>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-8 text-center text-sm text-[#98a4b8]">
          No student listings match your filters yet. Be the first to post an item.
        </div>
      ) : (
        <div className="space-y-2">
          <div className="text-xs text-[#98a4b8]">{total} listing(s)</div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {items.map((item) => (
              <Link
                key={item.id}
                href={`/marketplace/${item.id}`}
                className="flex flex-col justify-between space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-4 transition-colors hover:border-[#38bdf8]/60"
              >
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge label={`Grade ${item.condition_grade}`} tone="neutral" />
                    <StatusBadge label="Student-listed" tone="warn" />
                    {item.moderation_status === "flagged" && (
                      <StatusBadge label="Review flagged" tone="error" />
                    )}
                  </div>
                  <h2 className="text-sm font-semibold text-[#e6ecf5]">{item.title}</h2>
                  <p className="text-xs text-[#98a4b8]">
                    {[item.brand_name, item.model_number].filter(Boolean).join(" · ") || item.category_name || "Equipment"}
                  </p>
                </div>
                <div className="space-y-1 border-t border-[#232b3b] pt-2 text-xs">
                  <div className="font-mono text-sm font-semibold text-[#e6ecf5]">
                    {formatINR(Number(item.price_inr))}
                  </div>
                  <div className="text-[11px] text-[#98a4b8]">
                    Retail:{" "}
                    {item.retail_price_inr
                      ? `${formatINR(Number(item.retail_price_inr))} (${item.retail_price_state})`
                      : "Unavailable"}
                  </div>
                  <div className="text-[11px] text-[#98a4b8]">
                    {item.seller_display_name} · {item.seller_verification_status.replace(/_/g, " ")}
                    {item.coarse_location ? ` · ${item.coarse_location}` : ""}
                  </div>
                </div>
              </Link>
            ))}
          </div>
        </div>
      )}
    </main>
  );
}
