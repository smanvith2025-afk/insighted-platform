"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { API_BASE_URL } from "@/lib/api";
import { formatINR } from "@/lib/format";
import {
  getMarketplaceListing,
  type MarketplaceListing,
  reportListing,
  saveListing,
  sendListingInquiry,
  updateMarketplaceListing,
  uploadListingImage,
} from "@/lib/ecosystem-api";

export default function MarketplaceDetailPage() {
  const params = useParams<{ listingId: string }>();
  const { user } = useAuth();
  const [item, setItem] = useState<MarketplaceListing | null>(null);
  const [inqMsg, setInqMsg] = useState("");
  const [repReason, setRepReason] = useState("misrepresented_condition");
  const [repDetails, setRepDetails] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await getMarketplaceListing(params.listingId);
      setItem(r.data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Listing not found.");
    }
  }, [params.listingId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (err && !item) {
    return <main className="mx-auto max-w-4xl px-6 py-12 text-sm text-rose-300">{err}</main>;
  }
  if (!item) {
    return <main className="mx-auto max-w-4xl px-6 py-12 text-sm text-[var(--text-secondary)]">Loading…</main>;
  }

  return (
    <main className="mx-auto max-w-4xl space-y-6 px-6 py-8 text-xs">
      <Link href="/marketplace" className="text-[var(--accent)] hover:underline">
        ← Back to Marketplace
      </Link>
      {feedback && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-emerald-200">
          {feedback}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-rose-200">
          {err}
        </div>
      )}

      <section className="space-y-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-2">
            <div className="flex flex-wrap gap-1.5">
              <StatusBadge label={`Grade ${item.condition_grade}`} tone="neutral" />
              <StatusBadge label="Student-listed price" tone="warn" />
              <StatusBadge label={item.status} tone={item.status === "available" ? "ok" : "neutral"} />
            </div>
            <h1 className="text-xl font-semibold text-[var(--text-primary)]">{item.title}</h1>
            <p className="text-[var(--text-secondary)]">
              {[item.brand_name, item.model_number, item.coarse_location].filter(Boolean).join(" · ")}
            </p>
          </div>
          <div className="text-right">
            <div className="font-mono text-2xl font-semibold text-[var(--text-primary)]">
              {formatINR(Number(item.price_inr))}
            </div>
            <div className="text-[11px] text-[var(--text-secondary)]">
              Retail:{" "}
              {item.retail_price_inr
                ? `${formatINR(Number(item.retail_price_inr))} (${item.retail_price_state})`
                : "Unavailable"}
            </div>
          </div>
        </div>

        {item.image_urls.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-3">
            {item.image_urls.map((u) => (
              <img
                key={u}
                src={`${API_BASE_URL}${u}`}
                alt={item.title}
                className="h-44 w-full rounded-lg border border-[var(--border-subtle)] object-cover"
              />
            ))}
          </div>
        )}

        <p className="text-sm text-[var(--text-primary)]">{item.description || "No description provided."}</p>
        {item.defects_notes && (
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
            <strong className="text-[var(--text-primary)]">Defects / Notes:</strong>{" "}
            <span className="text-[var(--text-secondary)]">{item.defects_notes}</span>
          </div>
        )}
        <div className="flex flex-wrap gap-4 text-[var(--text-secondary)]">
          <span>Warranty: {item.warranty_status}</span>
          <span>Seller: {item.seller_display_name} ({item.seller_verification_status.replace(/_/g, " ")})</span>
          {item.product_slug && (
            <Link href={`/products/${item.product_slug}`} className="text-[var(--accent)] hover:underline">
              Compare with official product →
            </Link>
          )}
        </div>
        <p className="rounded-md bg-[var(--bg-canvas)] px-3 py-2 text-[11px] text-[var(--text-secondary)]">
          {item.custodial_notice}
        </p>

        {user && !item.is_owner && (
          <button
            type="button"
            onClick={async () => {
              await saveListing(item.id, !item.is_saved);
              setFeedback(item.is_saved ? "Removed from saved listings." : "Saved listing.");
              await load();
            }}
            className="rounded-lg border border-[var(--accent)]/50 px-3 py-1.5 text-[var(--accent)]"
          >
            {item.is_saved ? "Unsave Listing" : "Save Listing"}
          </button>
        )}

        {item.is_owner && (
          <div className="flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-4">
            {(["available", "reserved", "sold", "deactivated"] as const).map((st) => (
              <button
                key={st}
                type="button"
                onClick={async () => {
                  await updateMarketplaceListing(item.id, { status: st });
                  setFeedback(`Status updated to ${st}.`);
                  await load();
                }}
                className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-[var(--text-primary)] hover:border-[var(--accent)]/60"
              >
                Mark {st}
              </button>
            ))}
            <label className="cursor-pointer rounded-md bg-[var(--btn-primary-bg)] px-3 py-1.5 font-semibold text-[var(--btn-primary-ink)]">
              Upload Photo
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                className="hidden"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  try {
                    await uploadListingImage(item.id, f);
                    setFeedback("Image uploaded.");
                    await load();
                  } catch (e2) {
                    setErr(e2 instanceof Error ? e2.message : "Upload failed.");
                  }
                }}
              />
            </label>
          </div>
        )}
      </section>

      {user && !item.is_owner && (
        <div className="grid gap-4 md:grid-cols-2">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                await sendListingInquiry(item.id, inqMsg);
                setInqMsg("");
                setFeedback("Inquiry sent safely without exposing your email.");
              } catch (e2) {
                setErr(e2 instanceof Error ? e2.message : "Failed to send inquiry.");
              }
            }}
            className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5"
          >
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">Send Safe Inquiry</h2>
            <textarea
              required
              minLength={4}
              rows={3}
              value={inqMsg}
              onChange={(e) => setInqMsg(e.target.value)}
              placeholder="Ask about condition or campus handoff time…"
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2 text-[var(--text-primary)]"
            />
            <button type="submit" className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 font-semibold text-[var(--btn-primary-ink)]">
              Send Inquiry
            </button>
          </form>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                await reportListing(item.id, repReason, repDetails);
                setRepDetails("");
                setFeedback("Listing reported for moderation review.");
              } catch (e2) {
                setErr(e2 instanceof Error ? e2.message : "Failed to report listing.");
              }
            }}
            className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5"
          >
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">Report Listing</h2>
            <select
              value={repReason}
              onChange={(e) => setRepReason(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2 text-[var(--text-primary)]"
            >
              <option value="misrepresented_condition">Misrepresented condition</option>
              <option value="fraud_or_scam">Fraud or scam</option>
              <option value="counterfeit">Counterfeit</option>
              <option value="prohibited_item">Prohibited item</option>
              <option value="duplicate_spam">Duplicate spam</option>
              <option value="other">Other</option>
            </select>
            <textarea
              rows={2}
              value={repDetails}
              onChange={(e) => setRepDetails(e.target.value)}
              placeholder="Optional details for moderators…"
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2 text-[var(--text-primary)]"
            />
            <button type="submit" className="rounded-lg border border-rose-500/50 px-4 py-2 text-rose-300">
              Submit Report
            </button>
          </form>
        </div>
      )}
    </main>
  );
}
