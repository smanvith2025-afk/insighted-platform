import React from "react";
import { StatusBadge, type BadgeTone } from "@/components/status-badge";

const STATE_CONFIG: Record<string, { label: string; tone: BadgeTone }> = {
  live: { label: "Live Verified", tone: "ok" },
  live_verified: { label: "Live Verified", tone: "ok" },
  verified_indian_live: { label: "Indian Offer · Live", tone: "ok" },
  cached: { label: "Cached Price", tone: "warn" },
  cached_indian_retailer: { label: "Indian Offer · Cached", tone: "warn" },
  converted_international_reference: { label: "Intl. Reference (INR Est.)", tone: "neutral" },
  community_verified: { label: "Community Verified", tone: "neutral" },
  unavailable: { label: "Price Unavailable", tone: "error" },
  stale: { label: "Stale Price", tone: "warn" },
};

export function PriceFreshnessBadge({
  priceState,
  freshnessTier,
}: {
  priceState: string;
  freshnessTier?: string | null;
}) {
  const cfg = STATE_CONFIG[priceState] ?? {
    label: priceState.replace(/_/g, " "),
    tone: "neutral" as BadgeTone,
  };
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <StatusBadge label={cfg.label} tone={cfg.tone} />
      {freshnessTier && (
        <span className="font-mono text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
          {freshnessTier.replace(/_/g, " ")}
        </span>
      )}
    </span>
  );
}

export function PricingDisclosureNote({ demo = false }: { demo?: boolean }) {
  return (
    <div
      role="note"
      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 text-[11px] leading-relaxed text-[var(--text-secondary)]"
    >
      <strong className="font-medium text-[var(--text-primary)]">Price Integrity Notice:</strong>{" "}
      InsightEd never fabricates prices, shipping fees, discounts, or seller reliability. Unknown
      shipping/tax values are labeled explicitly. Outbound retailer links may carry referral
      attributes when enabled and are marked{" "}
      <span className="font-mono text-[var(--text-primary)]">sponsored</span>.
      {demo && (
        <>
          {" "}
          Items tagged <span style={{ color: "var(--warn-text)" }}>Demo / Unverified</span> belong
          to the starter catalogue and do not represent live retailer quotes.
        </>
      )}
    </div>
  );
}
