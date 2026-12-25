"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { formatINR } from "@/lib/format";
import {
  getGroupBuy,
  type GroupBuyItem,
  joinGroupBuy,
  transitionGroupBuy,
  withdrawGroupBuy,
} from "@/lib/ecosystem-api";

export default function GroupDetailPage() {
  const params = useParams<{ groupId: string }>();
  const { user } = useAuth();
  const [g, setG] = useState<GroupBuyItem | null>(null);
  const [qty, setQty] = useState("1");
  const [quotePrice, setQuotePrice] = useState("");
  const [quoteSeller, setQuoteSeller] = useState("");
  const [quoteNote, setQuoteNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await getGroupBuy(params.groupId);
      setG(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Group not found.");
    }
  }, [params.groupId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!g) {
    return <main className="mx-auto max-w-4xl px-6 py-12 text-sm text-[#98a4b8]">{err || "Loading…"}</main>;
  }

  return (
    <main className="mx-auto max-w-4xl space-y-6 px-6 py-8 text-xs">
      <Link href="/groups" className="text-[#38bdf8] hover:underline">← Back to Group Purchases</Link>
      {msg && <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-emerald-200">{msg}</div>}
      {err && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">{err}</div>}
      <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
        <div className="flex flex-wrap gap-2">
          <StatusBadge label={g.status.replace(/_/g, " ")} tone="ok" />
          <StatusBadge label={g.price_confirmed ? "Seller quote confirmed" : "Unconfirmed estimate"} tone={g.price_confirmed ? "ok" : "warn"} />
          {g.invite_code && <StatusBadge label={`Invite: ${g.invite_code}`} tone="neutral" />}
        </div>
        <h1 className="text-xl font-semibold text-[#e6ecf5]">{g.title}</h1>
        <p className="text-[#98a4b8]">{g.description || g.college_name}</p>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#0b0e14]">
          <div className="h-full bg-[#38bdf8]" style={{ width: `${g.progress_pct}%` }} />
        </div>
        <div className="grid gap-3 sm:grid-cols-3 font-mono">
          <div>Progress: <strong className="text-[#e6ecf5]">{g.total_pledged_quantity}/{g.moq}</strong> ({g.progress_pct}%)</div>
          <div>
            Price:{" "}
            <strong className="text-[#e6ecf5]">
              {g.confirmed_quote_price_inr
                ? `${formatINR(Number(g.confirmed_quote_price_inr))} (confirmed)`
                : g.estimated_unit_price_inr
                ? `${formatINR(Number(g.estimated_unit_price_inr))} (estimate)`
                : "TBD"}
            </strong>
          </div>
          <div>Deadline: <strong className="text-[#e6ecf5]">{new Date(g.deadline_at).toLocaleDateString()}</strong></div>
        </div>
        {g.quote_seller_name && (
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-emerald-200">
            Verified quote from <strong>{g.quote_seller_name}</strong>: {g.quote_provenance_note}
          </div>
        )}
        {g.bom_items.length > 0 && (
          <div className="space-y-1 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3">
            <div className="font-semibold text-[#e6ecf5]">Included BOM Items ({g.bom_items.length})</div>
            {g.bom_items.map((it, i) => (
              <div key={i} className="text-[#98a4b8]">
                {it.quantity}× {it.title} {it.auto_added_accessory ? "(safety accessory)" : ""}
              </div>
            ))}
          </div>
        )}
        <p className="text-[11px] text-amber-200">{g.custodial_notice}</p>

        {user && !g.is_member && ["recruiting", "open", "target_reached"].includes(g.status) && (
          <div className="flex items-center gap-2 pt-2">
            <input type="number" min="1" max="50" value={qty} onChange={(e) => setQty(e.target.value)} className="w-20 rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-2 text-[#e6ecf5]" />
            <button
              onClick={async () => {
                setErr(null);
                try {
                  await joinGroupBuy(g.id, Number(qty));
                  setMsg("Joined group purchase pledge.");
                  await load();
                } catch (e) {
                  setErr(e instanceof Error ? e.message : "Could not join.");
                }
              }}
              className="rounded-lg bg-[#38bdf8] px-4 py-2 font-semibold text-[#0b0e14]"
            >
              Join Group
            </button>
          </div>
        )}
        {user && g.is_member && !["completed", "cancelled"].includes(g.status) && (
          <button onClick={() => void withdrawGroupBuy(g.id).then(() => { setMsg("Pledge withdrawn."); return load(); })} className="rounded-lg border border-rose-500/50 px-3 py-1.5 text-rose-300">
            Withdraw Pledge ({g.my_pledge_quantity} unit)
          </button>
        )}
      </section>

      {g.is_creator && !["completed", "cancelled"].includes(g.status) && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setErr(null);
            try {
              await transitionGroupBuy(g.id, {
                target_status: "quote_received",
                confirmed_quote_price_inr: Number(quotePrice),
                quote_seller_name: quoteSeller,
                quote_provenance_note: quoteNote,
              });
              setMsg("Confirmed seller quote recorded.");
              await load();
            } catch (e2) {
              setErr(e2 instanceof Error ? e2.message : "Failed to record quote.");
            }
          }}
          className="grid gap-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5 sm:grid-cols-3"
        >
          <h2 className="text-sm font-semibold text-[#e6ecf5] sm:col-span-3">Record Confirmed Seller Quote (Organizer)</h2>
          <input required type="number" step="0.01" value={quotePrice} onChange={(e) => setQuotePrice(e.target.value)} placeholder="Confirmed unit ₹" className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
          <input required value={quoteSeller} onChange={(e) => setQuoteSeller(e.target.value)} placeholder="Seller / Distributor name" className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
          <input required value={quoteNote} onChange={(e) => setQuoteNote(e.target.value)} placeholder="Quote reference / date" className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-[#e6ecf5]" />
          <button type="submit" className="rounded-lg bg-emerald-500 px-4 py-2 font-semibold text-[#0b0e14] sm:col-span-3">Save Verified Quote</button>
        </form>
      )}
    </main>
  );
}
