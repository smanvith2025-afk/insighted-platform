"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import {
  createLabBooking,
  getLabEquipment,
  getLabSlots,
  type LabEquipment,
} from "@/lib/ecosystem-api";

export default function LabEquipmentDetailPage() {
  const params = useParams<{ equipmentId: string }>();
  const router = useRouter();
  const { user } = useAuth();
  const [item, setItem] = useState<LabEquipment | null>(null);
  const [slots, setSlots] = useState<Array<{ booking_id: string; start_at: string; end_at: string; status: string }>>([]);
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [purpose, setPurpose] = useState("");
  const [safetyAck, setSafetyAck] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    getLabEquipment(params.equipmentId)
      .then((r) => setItem(r.data))
      .catch((e) => setErr(e instanceof Error ? e.message : "Equipment not found."));
    getLabSlots(params.equipmentId)
      .then((r) => setSlots(r.data))
      .catch(() => {});
  }, [params.equipmentId]);

  if (!item) {
    return <main className="mx-auto max-w-4xl px-6 py-12 text-sm text-[#98a4b8]">{err || "Loading…"}</main>;
  }

  return (
    <main className="mx-auto max-w-4xl space-y-6 px-6 py-8 text-xs">
      <Link href="/labs" className="text-[#38bdf8] hover:underline">← Back to Lab Directory</Link>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
        <div className="flex flex-wrap gap-2">
          <StatusBadge label={item.operating_condition} tone={item.operating_condition === "operational" ? "ok" : "warn"} />
          <StatusBadge label={`Maintenance: ${item.maintenance_status}`} tone="neutral" />
        </div>
        <h1 className="text-xl font-semibold text-[#e6ecf5]">{item.name}</h1>
        <p className="text-[#98a4b8]">
          {[item.manufacturer, item.model_number, item.location].filter(Boolean).join(" · ")}
        </p>
        {item.usage_requirements && (
          <div className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-[#e6ecf5]">
            <strong>Usage Requirements:</strong> {item.usage_requirements}
          </div>
        )}
        {item.safety_prerequisites.length > 0 && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-200">
            <strong>Mandatory Safety Prerequisites:</strong>
            <ul className="mt-1 list-disc pl-5">
              {item.safety_prerequisites.map((p, i) => <li key={i}>{p}</li>)}
            </ul>
          </div>
        )}
        {slots.length > 0 && (
          <div className="space-y-1">
            <div className="font-semibold text-[#e6ecf5]">Occupied / Maintenance Slots:</div>
            {slots.map((s) => (
              <div key={s.booking_id} className="font-mono text-[#98a4b8]">
                {new Date(s.start_at).toLocaleString()} → {new Date(s.end_at).toLocaleString()} ({s.status})
              </div>
            ))}
          </div>
        )}
      </section>

      {user ? (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setErr(null);
            setSubmitting(true);
            try {
              await createLabBooking(item.id, {
                start_at: new Date(startAt).toISOString(),
                end_at: new Date(endAt).toISOString(),
                purpose,
                safety_acknowledged: safetyAck,
              });
              router.push("/labs/bookings");
            } catch (e2) {
              setErr(e2 instanceof Error ? e2.message : "Booking rejected.");
            } finally {
              setSubmitting(false);
            }
          }}
          className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-6"
        >
          <h2 className="text-sm font-semibold text-[#e6ecf5]">Request Lab Slot (Max {item.max_weekly_hours_per_student}h/week)</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="text-[#98a4b8]">Start Time</span>
              <input required type="datetime-local" value={startAt} onChange={(e) => setStartAt(e.target.value)} className="w-full rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-2 text-[#e6ecf5]" />
            </label>
            <label className="space-y-1">
              <span className="text-[#98a4b8]">End Time</span>
              <input required type="datetime-local" value={endAt} onChange={(e) => setEndAt(e.target.value)} className="w-full rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-2 text-[#e6ecf5]" />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-[#98a4b8]">Academic Purpose</span>
            <textarea required minLength={5} rows={2} value={purpose} onChange={(e) => setPurpose(e.target.value)} placeholder="Course code / lab experiment / capstone prototype…" className="w-full rounded-md border border-[#232b3b] bg-[#0b0e14] p-2 text-[#e6ecf5]" />
          </label>
          {item.safety_prerequisites.length > 0 && (
            <label className="flex items-start gap-2 text-amber-200">
              <input type="checkbox" checked={safetyAck} onChange={(e) => setSafetyAck(e.target.checked)} className="mt-0.5" />
              <span>I have completed and acknowledge all mandatory safety prerequisites listed above.</span>
            </label>
          )}
          <button disabled={submitting} type="submit" className="rounded-lg bg-[#38bdf8] px-4 py-2 font-semibold text-[#0b0e14]">
            {submitting ? "Submitting…" : "Request Slot"}
          </button>
        </form>
      ) : (
        <p className="text-[#98a4b8]">Sign in to request a lab equipment booking.</p>
      )}
    </main>
  );
}
