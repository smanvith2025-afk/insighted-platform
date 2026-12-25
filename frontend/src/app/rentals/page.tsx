"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { StatusBadge } from "@/components/status-badge";
import { formatINR } from "@/lib/format";
import { type RentalItem, searchRentals } from "@/lib/ecosystem-api";

export default function RentalsPage() {
  const [items, setItems] = useState<RentalItem[]>([]);
  const [q, setQ] = useState("");
  const [location, setLocation] = useState("");
  const [maxDaily, setMaxDaily] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const r = await searchRentals({
        q: q || undefined,
        coarse_location: location || undefined,
        max_daily_rate: maxDaily || undefined,
      });
      setItems(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load rentals.");
    } finally {
      setLoading(false);
    }
  }, [q, location, maxDaily]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Equipment Rentals</h1>
          <p className="text-sm text-[var(--text-secondary)]">
            Short-term peer rentals for calculators, laptops, dev kits, and instruments with
            double-booking protection.
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          <Link href="/rentals/bookings" className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-[var(--text-primary)]">
            My Bookings
          </Link>
          <Link href="/rentals/manage" className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 font-semibold text-[var(--btn-primary-ink)]">
            List / Manage Rentals
          </Link>
        </div>
      </div>

      <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
        Non-custodial peer rentals: InsightEd prevents overlapping slots and tracks condition
        handover, but does not hold deposits or collect rental payments.
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void load();
        }}
        className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:grid-cols-4"
      >
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search equipment…"
          aria-label="Search rentals"
          className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)] sm:col-span-2"
        />
        <input
          value={location}
          onChange={(e) => setLocation(e.target.value)}
          placeholder="Campus / Area"
          aria-label="Rental location"
          className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        />
        <input
          type="number"
          min="0"
          value={maxDaily}
          onChange={(e) => setMaxDaily(e.target.value)}
          placeholder="Max ₹/day"
          aria-label="Max daily rate"
          className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        />
      </form>

      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">{err}</div>}

      {loading ? (
        <p className="text-sm text-[var(--text-secondary)]">Loading rentals…</p>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-[var(--text-secondary)]">
          No rental listings available yet. List your spare kit under List / Manage Rentals.
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((r) => (
            <Link
              key={r.id}
              href={`/rentals/${r.id}`}
              className="flex flex-col justify-between space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 hover:border-[var(--accent)]/60"
            >
              <div className="space-y-2">
                <StatusBadge label={`Grade ${r.condition_grade}`} tone="neutral" />
                <h2 className="text-sm font-semibold text-[var(--text-primary)]">{r.title}</h2>
                <p className="text-xs text-[var(--text-secondary)]">
                  Available {r.available_from} → {r.available_until}
                </p>
              </div>
              <div className="border-t border-[var(--border-subtle)] pt-2 text-xs">
                <div className="font-mono font-semibold text-[var(--text-primary)]">
                  {r.daily_rate_inr ? `${formatINR(Number(r.daily_rate_inr))}/day` : ""}
                  {r.hourly_rate_inr ? ` · ${formatINR(Number(r.hourly_rate_inr))}/hr` : ""}
                  {r.weekly_rate_inr ? ` · ${formatINR(Number(r.weekly_rate_inr))}/wk` : ""}
                </div>
                <div className="text-[11px] text-[var(--text-secondary)]">
                  Ref deposit: {formatINR(Number(r.deposit_inr))} · {r.owner_display_name}
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}
    </main>
  );
}
