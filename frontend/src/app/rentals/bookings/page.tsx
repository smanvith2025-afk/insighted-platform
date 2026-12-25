"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { formatINR } from "@/lib/format";
import { getMyRentalBookings, type RentalBooking, transitionRentalBooking } from "@/lib/ecosystem-api";

export default function MyRentalBookingsPage() {
  const { user } = useAuth();
  const [bookings, setBookings] = useState<RentalBooking[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    try {
      const r = await getMyRentalBookings();
      setBookings(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load bookings.");
    }
  }, [user]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!user) {
    return <main className="mx-auto max-w-5xl px-6 py-12 text-sm text-[var(--text-secondary)]">Please sign in to view your rental bookings.</main>;
  }

  const act = async (id: string, next: string) => {
    setErr(null);
    try {
      await transitionRentalBooking(id, next, `Updated by renter to ${next}`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Action failed.");
    }
  };

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-6 py-8 text-xs">
      <h1 className="text-2xl font-semibold text-[var(--text-primary)]">My Rental Bookings</h1>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      {bookings.length === 0 ? (
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[var(--text-secondary)]">No rental bookings yet.</div>
      ) : (
        <div className="space-y-3">
          {bookings.map((b) => (
            <div key={b.id} className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-[var(--text-primary)]">{b.listing_title}</div>
                <StatusBadge label={b.status.replace(/_/g, " ")} tone={b.status === "disputed" ? "error" : "ok"} />
              </div>
              <div className="font-mono text-[var(--text-secondary)]">
                {new Date(b.start_at).toLocaleString()} → {new Date(b.end_at).toLocaleString()} · Quote: {formatINR(Number(b.quoted_total_inr))} ({b.rate_basis})
              </div>
              <div className="flex flex-wrap gap-2 pt-1">
                {["requested", "approved"].includes(b.status) && (
                  <button onClick={() => void act(b.id, "cancelled")} className="rounded-md border border-rose-500/50 px-3 py-1 text-rose-300">Cancel</button>
                )}
                {b.status === "approved" && (
                  <button onClick={() => void act(b.id, "active")} className="rounded-md bg-[var(--btn-primary-bg)] px-3 py-1 font-semibold text-[var(--btn-primary-ink)]">Confirm Pickup</button>
                )}
                {b.status === "active" && (
                  <button onClick={() => void act(b.id, "return_requested")} className="rounded-md bg-[var(--btn-primary-bg)] px-3 py-1 font-semibold text-[var(--btn-primary-ink)]">Request Return</button>
                )}
                {["active", "return_requested"].includes(b.status) && (
                  <button onClick={() => void act(b.id, "disputed")} className="rounded-md border border-amber-500/50 px-3 py-1 text-amber-300">Report Dispute</button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </main>
  );
}
