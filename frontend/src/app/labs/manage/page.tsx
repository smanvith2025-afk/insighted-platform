"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import {
  decideLabBooking,
  getStaffLabBookings,
  type LabBooking,
} from "@/lib/ecosystem-api";

export default function LabsManagePage() {
  const { user } = useAuth();
  const [bookings, setBookings] = useState<LabBooking[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const isStaff =
    user?.role === "college_admin" ||
    user?.role === "platform_admin" ||
    user?.role === "senior_contributor";

  const load = useCallback(async () => {
    if (!isStaff) return;
    try {
      const r = await getStaffLabBookings();
      setBookings(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load staff booking queue.");
    }
  }, [isStaff]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!isStaff) {
    return (
      <main className="mx-auto max-w-5xl px-6 py-12 text-sm text-[#98a4b8]">
        Lab staff permissions (`college_admin`, `platform_admin`, or `senior_contributor`) are required.
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-6 py-8 text-xs">
      <h1 className="text-2xl font-semibold text-[#e6ecf5]">Lab Staff Booking Console</h1>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      <div className="space-y-3">
        {bookings.length === 0 ? (
          <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-8 text-center text-[#98a4b8]">No lab booking requests yet.</div>
        ) : (
          bookings.map((b) => (
            <div key={b.id} className="space-y-2 rounded-xl border border-[#232b3b] bg-[#121721] p-4">
              <div className="flex justify-between">
                <strong className="text-sm text-[#e6ecf5]">{b.lab_asset_name} — {b.requester_display_name}</strong>
                <StatusBadge label={b.is_maintenance_block ? "maintenance" : b.status} tone="neutral" />
              </div>
              <div className="font-mono text-[#98a4b8]">{new Date(b.start_at).toLocaleString()} → {new Date(b.end_at).toLocaleString()}</div>
              {b.purpose && <div className="text-[#98a4b8]">{b.purpose}</div>}
              {b.status === "pending" && !b.is_maintenance_block && (
                <div className="flex gap-2">
                  <button onClick={() => void decideLabBooking(b.id, "approve").then(load)} className="rounded-md bg-[#38bdf8] px-3 py-1 font-semibold text-[#0b0e14]">Approve</button>
                  <button onClick={() => void decideLabBooking(b.id, "reject").then(load)} className="rounded-md border border-rose-500/50 px-3 py-1 text-rose-300">Reject</button>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </main>
  );
}
