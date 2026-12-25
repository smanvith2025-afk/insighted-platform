"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { listCollegesApi } from "@/lib/academic-api";
import { listProductCategories } from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";
import {
  createRental,
  getOwnerRentalManagement,
  type RentalBooking,
  type RentalItem,
  transitionRentalBooking,
} from "@/lib/ecosystem-api";

export default function ManageRentalsPage() {
  const { user } = useAuth();
  const [colleges, setColleges] = useState<Array<{ id: string; name: string }>>([]);
  const [categories, setCategories] = useState<Array<{ id: string; name: string }>>([]);
  const [listings, setListings] = useState<RentalItem[]>([]);
  const [incoming, setIncoming] = useState<RentalBooking[]>([]);
  const [title, setTitle] = useState("");
  const [collegeId, setCollegeId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [dailyRate, setDailyRate] = useState("150");
  const [deposit, setDeposit] = useState("500");
  const [availFrom, setAvailFrom] = useState(new Date().toISOString().slice(0, 10));
  const [availUntil, setAvailUntil] = useState(
    new Date(Date.now() + 30 * 86400_000).toISOString().slice(0, 10),
  );
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    const r = await getOwnerRentalManagement();
    setListings(r.data.listings);
    setIncoming(r.data.incoming_bookings);
  }, [user]);

  useEffect(() => {
    listCollegesApi({ page: 1, page_size: 20 }).then((r) => {
      setColleges(r.data);
      if (r.data[0]) setCollegeId(r.data[0].id);
    }).catch(() => {});
    listProductCategories().then((r) => {
      setCategories(r.data);
      if (r.data[0]) setCategoryId(r.data[0].id);
    }).catch(() => {});
    void load().catch(() => {});
  }, [load]);

  if (!user) {
    return <main className="mx-auto max-w-5xl px-6 py-12 text-sm text-[#98a4b8]">Please sign in to list or manage equipment rentals.</main>;
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-6 py-8 text-xs">
      <h1 className="text-2xl font-semibold text-[#e6ecf5]">Manage Rentals</h1>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      {msg && <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-emerald-200">{msg}</div>}

      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setErr(null);
          try {
            await createRental({
              title,
              college_id: collegeId,
              category_id: categoryId,
              condition_grade: "B",
              daily_rate_inr: Number(dailyRate),
              deposit_inr: Number(deposit),
              available_from: availFrom,
              available_until: availUntil,
            });
            setTitle("");
            setMsg("Rental listing created.");
            await load();
          } catch (e2) {
            setErr(e2 instanceof Error ? e2.message : "Failed to create rental.");
          }
        }}
        className="grid gap-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5 sm:grid-cols-3"
      >
        <h2 className="text-sm font-semibold text-[#e6ecf5] sm:col-span-3">New Rental Listing</h2>
        <input required minLength={4} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Equipment title" className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5] sm:col-span-3" />
        <select value={collegeId} onChange={(e) => setCollegeId(e.target.value)} className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]">
          {colleges.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <select value={categoryId} onChange={(e) => setCategoryId(e.target.value)} className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]">
          {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <input type="number" min="0" value={dailyRate} onChange={(e) => setDailyRate(e.target.value)} placeholder="Daily ₹" className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
        <input type="number" min="0" value={deposit} onChange={(e) => setDeposit(e.target.value)} placeholder="Deposit ref ₹" className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
        <input type="date" value={availFrom} onChange={(e) => setAvailFrom(e.target.value)} className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
        <input type="date" value={availUntil} onChange={(e) => setAvailUntil(e.target.value)} className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
        <button type="submit" className="rounded-lg bg-[#38bdf8] px-4 py-2 font-semibold text-[#0b0e14] sm:col-span-3">Publish Rental</button>
      </form>

      <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5">
        <h2 className="text-sm font-semibold text-[#e6ecf5]">Incoming Booking Requests ({incoming.length})</h2>
        {incoming.map((b) => (
          <div key={b.id} className="space-y-2 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3">
            <div className="flex justify-between">
              <strong className="text-[#e6ecf5]">{b.listing_title} — {b.renter_display_name}</strong>
              <StatusBadge label={b.status} tone="neutral" />
            </div>
            <div className="font-mono text-[#98a4b8]">{formatINR(Number(b.quoted_total_inr))} · {new Date(b.start_at).toLocaleDateString()} → {new Date(b.end_at).toLocaleDateString()}</div>
            <div className="flex gap-2">
              {b.status === "requested" && (
                <>
                  <button onClick={() => void transitionRentalBooking(b.id, "approved").then(load)} className="rounded-md bg-[#38bdf8] px-3 py-1 font-semibold text-[#0b0e14]">Approve</button>
                  <button onClick={() => void transitionRentalBooking(b.id, "rejected").then(load)} className="rounded-md border border-rose-500/50 px-3 py-1 text-rose-300">Reject</button>
                </>
              )}
              {b.status === "return_requested" && (
                <button onClick={() => void transitionRentalBooking(b.id, "returned", "Condition verified on return").then(load)} className="rounded-md bg-emerald-500 px-3 py-1 font-semibold text-[#0b0e14]">Confirm Returned</button>
              )}
            </div>
          </div>
        ))}
        {listings.length > 0 && <div className="text-[#98a4b8]">Your active rental listings: {listings.length}</div>}
      </section>
    </main>
  );
}
