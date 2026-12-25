"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { StatusBadge } from "@/components/status-badge";
import { formatINR } from "@/lib/format";
import { type GroupBuyItem, searchGroupBuys } from "@/lib/ecosystem-api";

export default function GroupsPage() {
  const [items, setItems] = useState<GroupBuyItem[]>([]);
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const r = await searchGroupBuys({
        q: q || undefined,
        status: statusFilter || undefined,
        invite_code: inviteCode || undefined,
      });
      setItems(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load group purchases.");
    } finally {
      setLoading(false);
    }
  }, [q, statusFilter, inviteCode]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Student Group Purchases</h1>
          <p className="text-sm text-[var(--text-secondary)]">
            Coordinate bulk demand for dev kits, lab supplies, and semester requirement lists without
            holding funds or fabricating bulk discounts.
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          <Link href="/groups/my-groups" className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-[var(--text-primary)]">
            My Groups
          </Link>
          <Link href="/groups/create" className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 font-semibold text-[var(--btn-primary-ink)]">
            + Start Group Buy
          </Link>
        </div>
      </div>

      <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
        Non-custodial notice: Estimated prices remain unconfirmed until a verified seller quote is
        recorded. InsightEd never collects or holds group funds.
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void load();
        }}
        className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:grid-cols-4"
      >
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search group title…" aria-label="Search groups" className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)] sm:col-span-2" />
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Group status" className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]">
          <option value="">All Statuses</option>
          <option value="recruiting">Recruiting</option>
          <option value="target_reached">Target Reached</option>
          <option value="quote_requested">Quote Requested</option>
          <option value="quote_received">Quote Received</option>
        </select>
        <input value={inviteCode} onChange={(e) => setInviteCode(e.target.value)} placeholder="Invite code (GRP-...)" aria-label="Invite code" className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 font-mono text-xs text-[var(--text-primary)]" />
      </form>

      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-[var(--text-secondary)]">Loading group purchases…</p>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-sm text-[var(--text-secondary)]">
          No active purchasing groups yet. Start one from a product page or semester checklist.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {items.map((g) => (
            <Link key={g.id} href={`/groups/${g.id}`} className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 hover:border-[var(--accent)]/60">
              <div className="flex flex-wrap gap-1.5">
                <StatusBadge label={g.status.replace(/_/g, " ")} tone={g.price_confirmed ? "ok" : "neutral"} />
                <StatusBadge label={g.price_confirmed ? "Confirmed quote" : "Estimated only"} tone={g.price_confirmed ? "ok" : "warn"} />
              </div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">{g.title}</h2>
              <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-canvas)]">
                <div className="h-full bg-[var(--btn-primary-bg)]" style={{ width: `${g.progress_pct}%` }} />
              </div>
              <div className="flex justify-between text-xs text-[var(--text-secondary)]">
                <span>{g.total_pledged_quantity} / {g.moq} units ({g.participant_count} joined)</span>
                <span className="font-mono text-[var(--text-primary)]">
                  {g.confirmed_quote_price_inr
                    ? formatINR(Number(g.confirmed_quote_price_inr))
                    : g.estimated_unit_price_inr
                    ? `~${formatINR(Number(g.estimated_unit_price_inr))}`
                    : "Quote TBD"}
                </span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </main>
  );
}
