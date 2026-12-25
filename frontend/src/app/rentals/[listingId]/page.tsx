"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { formatINR } from "@/lib/format";
import { getRentalDetail, type RentalItem, requestRentalBooking } from "@/lib/ecosystem-api";

export default function RentalDetailPage() {
  const params = useParams<{ listingId: string }>();
  const router = useRouter();
  const { user } = useAuth();
  const [item, setItem] = useState<RentalItem | null>(null);
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [basis, setBasis] = useState("daily");
  const [err, setErr] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    getRentalDetail(params.listingId)
      .then((r) => setItem(r.data))
      .catch((e) => setErr(e instanceof Error ? e.message : "Rental not found."));
  }, [params.listingId]);

  if (!item) {
    return <main className="mx-auto max-w-4xl px-6 py-12 text-sm text-[var(--text-secondary)]">{err || "Loading…"}</main>;
  }

  return (
    <main className="mx-auto max-w-4xl space-y-6 px-6 py-8 text-xs">
      <Link href="/rentals" className="text-[var(--accent)] hover:underline">← Back to Rentals</Link>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <h1 className="text-xl font-semibold text-[var(--text-primary)]">{item.title}</h1>
        <p className="text-sm text-[var(--text-secondary)]">{item.description || "Peer rental item."}</p>
        <div className="flex flex-wrap gap-4 font-mono text-[var(--text-primary)]">
          {item.hourly_rate_inr && <span>{formatINR(Number(item.hourly_rate_inr))}/hr</span>}
          {item.daily_rate_inr && <span>{formatINR(Number(item.daily_rate_inr))}/day</span>}
          {item.weekly_rate_inr && <span>{formatINR(Number(item.weekly_rate_inr))}/wk</span>}
          {item.semester_rate_inr && <span>{formatINR(Number(item.semester_rate_inr))}/sem</span>}
          <span>Deposit ref: {formatINR(Number(item.deposit_inr))}</span>
        </div>
        <div className="text-[var(--text-secondary)]">
          Window: {item.available_from} → {item.available_until} · Cancellation notice: {item.cancellation_hours_notice}h
        </div>
        {item.terms_text && (
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 text-[var(--text-primary)]">
            <strong>Terms:</strong> {item.terms_text}
          </div>
        )}
        <p className="text-[11px] text-amber-200">{item.custodial_notice}</p>
      </section>

      {user && !item.is_owner && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setErr(null);
            setSubmitting(true);
            try {
              await requestRentalBooking(item.id, {
                start_at: new Date(startAt).toISOString(),
                end_at: new Date(endAt).toISOString(),
                rate_basis: basis,
              });
              router.push("/rentals/bookings");
            } catch (e2) {
              setErr(e2 instanceof Error ? e2.message : "Booking failed.");
            } finally {
              setSubmitting(false);
            }
          }}
          className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 sm:grid-cols-3"
        >
          <h2 className="text-sm font-semibold text-[var(--text-primary)] sm:col-span-3">Request Booking</h2>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Start</span>
            <input required type="datetime-local" value={startAt} onChange={(e) => setStartAt(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-2 text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">End</span>
            <input required type="datetime-local" value={endAt} onChange={(e) => setEndAt(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-2 text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Rate Basis</span>
            <select value={basis} onChange={(e) => setBasis(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-2 text-[var(--text-primary)]">
              {item.hourly_rate_inr && <option value="hourly">Hourly</option>}
              {item.daily_rate_inr && <option value="daily">Daily</option>}
              {item.weekly_rate_inr && <option value="weekly">Weekly</option>}
              {item.semester_rate_inr && <option value="semester">Semester</option>}
            </select>
          </label>
          <button disabled={submitting} type="submit" className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 font-semibold text-[var(--btn-primary-ink)] sm:col-span-3">
            {submitting ? "Requesting…" : "Submit Booking Request"}
          </button>
        </form>
      )}
    </main>
  );
}
