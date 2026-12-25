"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { StatusBadge } from "@/components/status-badge";
import { type LabEquipment, searchLabEquipment } from "@/lib/ecosystem-api";

export default function LabsPage() {
  const [items, setItems] = useState<LabEquipment[]>([]);
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const r = await searchLabEquipment({ q: q || undefined, category: category || undefined });
      setItems(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load lab equipment.");
    } finally {
      setLoading(false);
    }
  }, [q, category]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold text-[#e6ecf5]">Laboratory Equipment Directory</h1>
          <p className="text-sm text-[#98a4b8]">
            Discover campus lab instruments, verify safety prerequisites, and book non-overlapping
            academic slots.
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          <Link href="/labs/bookings" className="rounded-lg border border-[#232b3b] bg-[#121721] px-3 py-2 text-[#e6ecf5]">
            My Bookings
          </Link>
          <Link href="/labs/manage" className="rounded-lg border border-[#38bdf8]/50 bg-[#171d2a] px-3 py-2 text-[#38bdf8]">
            Staff Console
          </Link>
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void load();
        }}
        className="grid gap-3 rounded-xl border border-[#232b3b] bg-[#121721] p-4 sm:grid-cols-3"
      >
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search oscilloscope, Rigol, FPGA, lab…"
          aria-label="Search lab equipment"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5] sm:col-span-2"
        />
        <input
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          placeholder="Category (e.g., oscilloscope)"
          aria-label="Equipment category"
          className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
        />
      </form>

      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">{err}</div>}
      {loading ? (
        <p className="text-sm text-[#98a4b8]">Loading lab equipment…</p>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-8 text-center text-sm text-[#98a4b8]">
          No lab equipment found for your filter.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {items.map((a) => (
            <Link
              key={a.id}
              href={`/labs/${a.id}`}
              className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5 hover:border-[#38bdf8]/60"
            >
              <div className="flex flex-wrap gap-1.5">
                <StatusBadge
                  label={a.operating_condition.replace(/_/g, " ")}
                  tone={a.operating_condition === "operational" ? "ok" : "warn"}
                />
                {a.requires_approval && <StatusBadge label="Approval required" tone="neutral" />}
                {a.safety_prerequisites.length > 0 && <StatusBadge label="Safety ack required" tone="warn" />}
              </div>
              <div>
                <h2 className="text-sm font-semibold text-[#e6ecf5]">{a.name}</h2>
                <p className="text-xs text-[#98a4b8]">
                  {[a.manufacturer, a.model_number].filter(Boolean).join(" · ")} — {a.location || "Campus Lab"}
                </p>
              </div>
              <p className="text-[11px] text-[#98a4b8]">
                {a.college_name} · Max {a.max_weekly_hours_per_student}h/week per student
              </p>
            </Link>
          ))}
        </div>
      )}
    </main>
  );
}
