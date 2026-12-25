"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { cancelLabBooking, getMyLabBookings, type LabBooking } from "@/lib/ecosystem-api";

export default function MyLabBookingsPage() {
  const { user } = useAuth();
  const [bookings, setBookings] = useState<LabBooking[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    try {
      const r = await getMyLabBookings();
      setBookings(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load lab bookings.");
    }
  }, [user]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!user) {
    return <main className="mx-auto max-w-5xl px-6 py-12 text-sm text-[var(--text-secondary)]">Please sign in to view your lab bookings.</main>;
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-6 py-8 text-xs">
      <h1 className="text-2xl font-semibold text-[var(--text-primary)]">My Lab Equipment Bookings</h1>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      {bookings.length === 0 ? (
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[var(--text-secondary)]">No lab bookings yet.</div>
      ) : (
        <div className="space-y-3">
          {bookings.map((b) => (
            <div key={b.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="space-y-1">
                <div className="text-sm font-semibold text-[var(--text-primary)]">{b.lab_asset_name}</div>
                <div className="font-mono text-[var(--text-secondary)]">
                  {new Date(b.start_at).toLocaleString()} → {new Date(b.end_at).toLocaleString()}
                </div>
                {b.purpose && <div className="text-[var(--text-secondary)]">Purpose: {b.purpose}</div>}
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge label={b.status} tone={b.status === "approved" ? "ok" : b.status === "rejected" ? "error" : "neutral"} />
                {["pending", "approved"].includes(b.status) && (
                  <button
                    onClick={() => void cancelLabBooking(b.id).then(load).catch((e) => setErr(e.message))}
                    className="rounded-md border border-rose-500/50 px-3 py-1 text-rose-300"
                  >
                    Cancel
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </main>
  );
}
