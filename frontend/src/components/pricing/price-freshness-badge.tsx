import React from "react";
import { StatusBadge, type BadgeTone } from "@/components/status-badge";

const STATE_CONFIG: Record<string, { label: string; tone: BadgeTone }> = {
  live: { label: "Live Verified", tone: "ok" },
  live_verified: { label: "Live Verified", tone: "ok" },
  cached: { label: "Cached Price", tone: "warn" },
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
        <span className="font-mono text-[10px] uppercase tracking-wider text-[#98a4b8]">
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
      className="rounded-lg border border-[#232b3b] bg-[#121721] px-4 py-2.5 text-[11px] leading-relaxed text-[#98a4b8]"
    >
      <strong className="text-[#e6ecf5]">Price Integrity Notice:</strong> InsightEd never
      fabricates prices, shipping fees, discounts, or seller reliability. Unknown shipping/tax
      values are labeled explicitly. Outbound retailer links may carry referral attributes when
      enabled and are marked <span className="font-mono text-[#e6ecf5]">sponsored</span>.
      {demo && (
        <>
          {" "}
          Items tagged <span className="text-amber-300">Demo / Unverified</span> belong to the
          starter catalogue and do not represent live retailer quotes.
        </>
      )}
    </div>
  );
}
