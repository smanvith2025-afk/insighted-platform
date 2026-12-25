"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { listCollegesApi } from "@/lib/academic-api";
import { createGroupBuy } from "@/lib/ecosystem-api";

interface DraftBomItem {
  variant_id?: string | null;
  title: string;
  model_number?: string | null;
  quantity: number;
  unit_price_inr?: string | null;
  slot_role?: string | null;
  auto_added_accessory?: boolean;
}

function CreateGroupForm() {
  const router = useRouter();
  const params = useSearchParams();
  const { user } = useAuth();
  const [colleges, setColleges] = useState<Array<{ id: string; name: string }>>([]);
  const [collegeId, setCollegeId] = useState("");
  const [title, setTitle] = useState(params.get("title") ?? "");
  const [variantId, setVariantId] = useState(params.get("variantId") ?? "");
  const [moq, setMoq] = useState("5");
  const [maxParticipants, setMaxParticipants] = useState("20");
  const [estimatedPrice, setEstimatedPrice] = useState("");
  const [deadline, setDeadline] = useState(
    new Date(Date.now() + 14 * 86400_000).toISOString().slice(0, 16),
  );
  const [bomItems, setBomItems] = useState<DraftBomItem[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    listCollegesApi({ page: 1, page_size: 20 })
      .then((r) => {
        setColleges(r.data);
        if (r.data[0]) setCollegeId(r.data[0].id);
      })
      .catch(() => {});
    if (params.get("fromBom") === "1") {
      try {
        const raw = window.sessionStorage.getItem("insighted_bom_draft");
        if (raw) {
          const parsed = JSON.parse(raw) as { goal?: string; items?: DraftBomItem[] };
          if (parsed.goal && !title) setTitle(`BOM Group: ${parsed.goal}`);
          if (Array.isArray(parsed.items)) {
            setBomItems(parsed.items);
            const firstVariant = parsed.items.find((it) => Boolean(it.variant_id))?.variant_id;
            if (firstVariant && !variantId) setVariantId(firstVariant);
          }
        }
      } catch {
        /* ignore draft read errors */
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!user) {
    return <main className="mx-auto max-w-3xl px-6 py-12 text-sm text-[var(--text-secondary)]">Please sign in to start a group purchase.</main>;
  }

  return (
    <main className="mx-auto max-w-3xl space-y-6 px-6 py-8 text-xs">
      <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Start Student Group Purchase</h1>
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setErr(null);
          setSubmitting(true);
          try {
            const res = await createGroupBuy({
              college_id: collegeId,
              title,
              variant_id: variantId.trim() || null,
              bom_items: bomItems.map((b) => ({
                variant_id: b.variant_id || null,
                title: b.title,
                model_number: b.model_number || null,
                quantity: b.quantity || 1,
                unit_price_inr: b.unit_price_inr ? Number(b.unit_price_inr) : null,
                slot_role: b.slot_role || null,
                auto_added_accessory: Boolean(b.auto_added_accessory),
              })),
              moq: Number(moq),
              max_participants: Number(maxParticipants),
              estimated_unit_price_inr: estimatedPrice ? Number(estimatedPrice) : null,
              deadline_at: new Date(deadline).toISOString(),
            });
            router.push(`/groups/${res.data.id}`);
          } catch (e2) {
            setErr(e2 instanceof Error ? e2.message : "Could not create group purchase.");
          } finally {
            setSubmitting(false);
          }
        }}
        className="space-y-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6"
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 sm:col-span-2">
            <span className="text-[var(--text-secondary)]">Group Title</span>
            <input required minLength={4} value={title} onChange={(e) => setTitle(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">College</span>
            <select value={collegeId} onChange={(e) => setCollegeId(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]">
              {colleges.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Target Variant ID (optional if BOM attached)</span>
            <input value={variantId} onChange={(e) => setVariantId(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 font-mono text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Target Quantity (MOQ)</span>
            <input required type="number" min="2" value={moq} onChange={(e) => setMoq(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Max Participants</span>
            <input required type="number" min="2" value={maxParticipants} onChange={(e) => setMaxParticipants(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Estimated Unit ₹ (unconfirmed)</span>
            <input type="number" min="0" step="0.01" value={estimatedPrice} onChange={(e) => setEstimatedPrice(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Participation Deadline</span>
            <input required type="datetime-local" value={deadline} onChange={(e) => setDeadline(e.target.value)} className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]" />
          </label>
        </div>
        {bomItems.length > 0 && (
          <div className="rounded-lg border border-[var(--accent)]/30 bg-[var(--bg-canvas)] p-3">
            <div className="font-semibold text-[var(--accent)]">Imported {bomItems.length} requirement item(s):</div>
            {bomItems.map((b, i) => <div key={i} className="text-[var(--text-secondary)]">{b.quantity}× {b.title}</div>)}
          </div>
        )}
        <button disabled={submitting} type="submit" className="rounded-lg bg-[var(--btn-primary-bg)] px-5 py-2.5 font-semibold text-[var(--btn-primary-ink)]">
          {submitting ? "Creating…" : "Create Group Purchase"}
        </button>
      </form>
    </main>
  );
}

export default function GroupsCreatePage() {
  return (
    <Suspense fallback={<main className="p-8 text-sm text-[var(--text-secondary)]">Loading…</main>}>
      <CreateGroupForm />
    </Suspense>
  );
}
