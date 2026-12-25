"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { formatINR } from "@/lib/format";
import {
  getMyInquiries,
  getMyListings,
  getSavedListings,
  type MarketplaceInquiry,
  type MarketplaceListing,
} from "@/lib/ecosystem-api";

export default function MyListingsPage() {
  const { user } = useAuth();
  const [mine, setMine] = useState<MarketplaceListing[]>([]);
  const [saved, setSaved] = useState<MarketplaceListing[]>([]);
  const [inquiries, setInquiries] = useState<MarketplaceInquiry[]>([]);

  useEffect(() => {
    if (!user) return;
    getMyListings().then((r) => setMine(r.data)).catch(() => {});
    getSavedListings().then((r) => setSaved(r.data)).catch(() => {});
    getMyInquiries().then((r) => setInquiries(r.data)).catch(() => {});
  }, [user]);

  if (!user) {
    return (
      <main className="mx-auto max-w-5xl px-6 py-12 text-sm text-[var(--text-secondary)]">
        Please sign in to manage your marketplace listings and saved items.
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 px-6 py-8 text-xs">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-[var(--text-primary)]">My Listings, Saved &amp; Inquiries</h1>
        <Link href="/marketplace/create" className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 font-semibold text-[var(--btn-primary-ink)]">
          + Post Listing
        </Link>
      </div>

      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-sm font-semibold text-[var(--text-primary)]">My Listings ({mine.length})</h2>
        {mine.length === 0 ? (
          <p className="text-[var(--text-secondary)]">You have not posted any listings yet.</p>
        ) : (
          <div className="space-y-2">
            {mine.map((it) => (
              <Link
                key={it.id}
                href={`/marketplace/${it.id}`}
                className="flex items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 hover:border-[var(--accent)]/50"
              >
                <span className="font-medium text-[var(--text-primary)]">{it.title}</span>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[var(--text-primary)]">{formatINR(Number(it.price_inr))}</span>
                  <StatusBadge label={it.status} tone="neutral" />
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-sm font-semibold text-[var(--text-primary)]">Saved Listings ({saved.length})</h2>
        {saved.length === 0 ? (
          <p className="text-[var(--text-secondary)]">No saved listings yet.</p>
        ) : (
          <div className="space-y-2">
            {saved.map((it) => (
              <Link
                key={it.id}
                href={`/marketplace/${it.id}`}
                className="flex items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3"
              >
                <span className="font-medium text-[var(--text-primary)]">{it.title}</span>
                <span className="font-mono text-[var(--text-secondary)]">{formatINR(Number(it.price_inr))}</span>
              </Link>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-sm font-semibold text-[var(--text-primary)]">Safe Inquiries ({inquiries.length})</h2>
        {inquiries.length === 0 ? (
          <p className="text-[var(--text-secondary)]">No inquiries yet.</p>
        ) : (
          <div className="space-y-2">
            {inquiries.map((inq) => (
              <div key={inq.id} className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                <div className="flex justify-between text-[var(--text-secondary)]">
                  <span>
                    <strong className="text-[var(--text-primary)]">{inq.listing_title}</strong> ·{" "}
                    {inq.is_sender ? `To ${inq.recipient_display_name}` : `From ${inq.sender_display_name}`}
                  </span>
                  <StatusBadge label={inq.status} tone="neutral" />
                </div>
                <p className="mt-1 text-[var(--text-primary)]">{inq.message}</p>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
