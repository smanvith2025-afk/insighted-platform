"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { DemoDataBanner } from "@/components/demo-data-banner";
import {
  PriceFreshnessBadge,
  PricingDisclosureNote,
} from "@/components/pricing/price-freshness-badge";
import { PriceHistoryChart } from "@/components/pricing/price-history-chart";
import { StatusBadge } from "@/components/status-badge";
import {
  addWatchlistItem,
  auditReviewText,
  compareVariantOffers,
  createPriceAlert,
  getProductDetail,
  getVariantPriceHistory,
  getVariantReviews,
  listVariantOffers,
  submitCommunityOfferReport,
  submitStudentExperience,
  type ComparisonResponse,
  type OfferDTO,
  type PriceHistoryResponse,
  type ProductDetail,
  type ReviewAuthenticityAudit,
  type VariantReviewsSummary,
} from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

const WINNER_LABELS: Array<{
  key: "cheapest" | "best_value" | "most_reliable" | "within_budget";
  title: string;
}> = [
  { key: "cheapest", title: "Cheapest Confirmed Total" },
  { key: "best_value", title: "Best Value" },
  { key: "most_reliable", title: "Most Reliable Seller" },
  { key: "within_budget", title: "Best Within Budget" },
];

const SECTION_LINKS: Array<{ id: string; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "specifications", label: "Specs" },
  { id: "display", label: "Display" },
  { id: "performance", label: "CPU / GPU" },
  { id: "portability", label: "Portability" },
  { id: "programming", label: "Programming" },
  { id: "gaming", label: "Gaming" },
  { id: "reviews", label: "Reviews" },
  { id: "pricing", label: "Prices & Offers" },
  { id: "compatibility", label: "Compatibility" },
  { id: "evidence", label: "Evidence & Ecosystem" },
];

interface SpecRow {
  attr_key: string;
  value_text: string | null;
  value_numeric: string | null;
  unit: string | null;
  value_bool: boolean | null;
  is_verified: boolean;
}

function formatSpecValue(s: SpecRow): string {
  if (s.value_text !== null && s.value_text !== "") return s.value_text;
  if (s.value_numeric !== null && s.value_numeric !== "") {
    return `${s.value_numeric}${s.unit ? ` ${s.unit}` : ""}`;
  }
  if (s.value_bool !== null) return s.value_bool ? "Yes" : "No";
  return "—";
}

function filterSpecsByKeywords(specs: SpecRow[], keywords: string[]): SpecRow[] {
  return specs.filter((s) => {
    const k = s.attr_key.toLowerCase();
    return keywords.some((kw) => k.includes(kw));
  });
}

function UnverifiedSpecEmptyState({ topic }: { topic: string }) {
  return (
    <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3 text-xs text-[var(--text-muted)]">
      {topic} specifications are <strong className="font-medium text-[var(--text-secondary)]">not yet verified in specification evidence</strong>. InsightEd does not fabricate missing benchmark numbers, panels, or battery runtimes.
    </div>
  );
}

function SpecMiniGrid({ specs }: { specs: SpecRow[] }) {
  return (
    <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
      {specs.map((s) => (
        <div
          key={s.attr_key}
          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] text-[var(--text-muted)]">
              {s.attr_key.replace(/_/g, " ")}
            </span>
            <StatusBadge
              label={s.is_verified ? "Verified" : "Unverified"}
              tone={s.is_verified ? "ok" : "warn"}
            />
          </div>
          <div className="mt-1 text-sm font-medium text-[var(--text-primary)]">
            {formatSpecValue(s)}
          </div>
        </div>
      ))}
    </div>
  );
}

export default function ProductDetailPage() {
  const params = useParams<{ slug: string }>();
  const slug = params?.slug ?? "";
  const { user } = useAuth();

  const [product, setProduct] = useState<ProductDetail | null>(null);
  const [selectedVariantId, setSelectedVariantId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [budgetCapInr, setBudgetCapInr] = useState("");
  const [includeStale, setIncludeStale] = useState(false);
  const [offers, setOffers] = useState<OfferDTO[]>([]);
  const [comparison, setComparison] = useState<ComparisonResponse | null>(null);
  const [historyRange, setHistoryRange] = useState<"30d" | "90d" | "180d" | "all">("90d");
  const [history, setHistory] = useState<PriceHistoryResponse | null>(null);
  const [reviewsSummary, setReviewsSummary] = useState<VariantReviewsSummary | null>(null);

  const [auditBody, setAuditBody] = useState("");
  const [auditResult, setAuditResult] = useState<ReviewAuthenticityAudit | null>(null);
  const [expMonths, setExpMonths] = useState("6");
  const [expCondition, setExpCondition] = useState("Good working condition");
  const [expEndorse, setExpEndorse] = useState<"recommended" | "conditional" | "avoid">("recommended");
  const [expPros, setExpPros] = useState("");
  const [expCons, setExpCons] = useState("");
  const [showExpForm, setShowExpForm] = useState(false);

  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [watchTarget, setWatchTarget] = useState("");
  const [alertTarget, setAlertTarget] = useState("");

  const [reportSeller, setReportSeller] = useState("");
  const [reportUrl, setReportUrl] = useState("");
  const [reportPrice, setReportPrice] = useState("");
  const [reportTax, setReportTax] = useState<"included" | "excluded" | "unknown">("unknown");
  const [showReportForm, setShowReportForm] = useState(false);

  useEffect(() => {
    if (!slug) return;
    setLoading(true);
    setError(null);
    getProductDetail(slug)
      .then((res) => {
        setProduct(res.data);
        setSelectedVariantId(res.data.variants[0]?.id ?? "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Product not found."))
      .finally(() => setLoading(false));
  }, [slug]);

  const loadVariantData = useCallback(async () => {
    if (!selectedVariantId) return;
    const [offersRes, cmpRes, histRes, revRes] = await Promise.allSettled([
      listVariantOffers(selectedVariantId, includeStale),
      compareVariantOffers(selectedVariantId, {
        budgetCapInr: budgetCapInr.trim() || undefined,
        includeStale,
      }),
      getVariantPriceHistory(selectedVariantId, historyRange),
      getVariantReviews(selectedVariantId),
    ]);
    if (offersRes.status === "fulfilled") setOffers(offersRes.value.data);
    if (cmpRes.status === "fulfilled") setComparison(cmpRes.value.data);
    if (histRes.status === "fulfilled") setHistory(histRes.value.data);
    if (revRes.status === "fulfilled") setReviewsSummary(revRes.value.data);
  }, [selectedVariantId, includeStale, budgetCapInr, historyRange]);

  useEffect(() => {
    void loadVariantData();
  }, [loadVariantData]);

  const activeVariant =
    product?.variants.find((v) => v.id === selectedVariantId) ?? product?.variants[0] ?? null;

  const groupedSpecs = useMemo(() => {
    const specs: SpecRow[] = (activeVariant?.specifications ?? []).map((s) => ({
      attr_key: s.attr_key,
      value_text: s.value_text ?? null,
      value_numeric: s.value_numeric !== null && s.value_numeric !== undefined ? String(s.value_numeric) : null,
      unit: s.unit ?? null,
      value_bool: s.value_bool ?? null,
      is_verified: Boolean(s.is_verified),
    }));
    return {
      all: specs,
      verifiedCount: specs.filter((s) => s.is_verified).length,
      display: filterSpecsByKeywords(specs, ["display", "screen", "panel", "oled", "ips", "refresh", "brightness", "color", "colour", "resolution", "nit", "srgb", "dci"]),
      performance: filterSpecsByKeywords(specs, ["cpu", "processor", "gpu", "graphics", "ram", "memory", "storage", "ssd", "vram", "core", "clock", "rtx", "benchmark"]),
      portability: filterSpecsByKeywords(specs, ["weight", "mass", "battery", "whr", "watt_hour", "thickness", "dimension", "charge", "charger", "port", "usb", "thunderbolt"]),
    };
  }, [activeVariant]);

  const suitabilityNotes = useMemo(() => {
    const titleLow = (product?.title ?? "").toLowerCase();
    const catSlug = product?.category.slug ?? "";
    const isLaptop = catSlug === "laptops-workstations";

    const matchReasons: string[] = [];
    if (product?.category.name) matchReasons.push(`Category match: ${product.category.name}`);
    if (product?.brand?.name) matchReasons.push(`Brand: ${product.brand.name}`);
    if (activeVariant?.model_number) matchReasons.push(`Identified model number: ${activeVariant.model_number}`);
    if (groupedSpecs.verifiedCount > 0) {
      matchReasons.push(`${groupedSpecs.verifiedCount} verified technical specification(s) attached`);
    }

    const programming: string[] = [];
    const gaming: string[] = [];

    if (groupedSpecs.performance.length > 0) {
      programming.push("Performance hardware specs are available above to evaluate compiling, containers, and IDE responsiveness.");
      gaming.push("CPU/GPU specifications above provide evidence for graphics and thermal expectations.");
    } else if (isLaptop) {
      if (titleLow.includes("thinkpad") || titleLow.includes("probook") || titleLow.includes("latitude") || titleLow.includes("macbook")) {
        programming.push("Positioned as a developer/workstation-class line by product title; verify exact RAM and CPU specs before purchase.");
      } else {
        programming.push("Exact RAM, CPU, and keyboard specifications are not yet verified in evidence.");
      }
      if (titleLow.includes("rog") || titleLow.includes("zephyrus") || titleLow.includes("loq") || titleLow.includes("victus") || titleLow.includes("g15") || titleLow.includes("gaming")) {
        gaming.push("Identified as a gaming/performance line by product title; verify exact GPU wattage, cooling, and refresh rate.");
      } else {
        gaming.push("Dedicated GPU and cooling specifications are not yet verified in evidence.");
      }
    } else {
      programming.push("Not a laptop/workstation category; evaluate based on project or lab course requirements.");
      gaming.push("Not a gaming hardware category.");
    }

    return { matchReasons, programming, gaming };
  }, [product, activeVariant, groupedSpecs]);

  const handleWatchlist = async () => {
    if (!selectedVariantId) return;
    setActionMsg(null);
    setActionErr(null);
    try {
      await addWatchlistItem({
        variant_id: selectedVariantId,
        target_budget_inr: watchTarget.trim() || null,
      });
      setActionMsg("Variant added to your watchlist.");
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Could not add to watchlist.");
    }
  };

  const handleCreateAlert = async () => {
    if (!selectedVariantId || !alertTarget.trim()) {
      setActionErr("Enter a target INR price to create a price alert.");
      return;
    }
    setActionMsg(null);
    setActionErr(null);
    try {
      await createPriceAlert({
        variant_id: selectedVariantId,
        item_condition: "new",
        target_price_inr: alertTarget.trim(),
        channel_in_app: true,
        channel_email: false,
      });
      setActionMsg("Price alert created (in-app notifications enabled).");
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Could not create price alert.");
    }
  };

  const handleCommunityReport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedVariantId) return;
    setActionMsg(null);
    setActionErr(null);
    try {
      const res = await submitCommunityOfferReport({
        variant_id: selectedVariantId,
        seller_name: reportSeller.trim(),
        seller_url: reportUrl.trim(),
        observed_price_inr: reportPrice.trim(),
        tax_status: reportTax,
        item_condition: "new",
        availability: "in_stock",
      });
      setActionMsg(
        `Community price report recorded (${res.data.confirmation_count} confirmation${res.data.confirmation_count === 1 ? "" : "s"}).`,
      );
      setShowReportForm(false);
      setReportSeller("");
      setReportUrl("");
      setReportPrice("");
      void loadVariantData();
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Could not submit community report.");
    }
  };

  if (loading) {
    return (
      <main id="main-content" className="mx-auto max-w-6xl px-5 py-10">
        <div className="ie-surface h-48 animate-pulse rounded-2xl opacity-60" />
      </main>
    );
  }

  if (error || !product) {
    return (
      <main id="main-content" className="mx-auto max-w-6xl space-y-4 px-5 py-10">
        <div role="alert" className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-300">
          {error ?? "Product not found."}
        </div>
        <Link href="/discover" className="text-xs font-medium text-[var(--accent)] hover:underline">
          ← Back to Discover
        </Link>
      </main>
    );
  }

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-6 px-5 py-8 pb-20">
      {/* Breadcrumb */}
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
        <Link href="/" className="hover:text-[var(--accent)]">Home</Link>
        <span>/</span>
        <Link href="/discover" className="hover:text-[var(--accent)]">Discover</Link>
        <span>/</span>
        <Link
          href={`/discover?category=${encodeURIComponent(product.category.slug)}`}
          className="hover:text-[var(--accent)]"
        >
          {product.category.name}
        </Link>
      </nav>

      {/* Sticky 11-Section Jump Nav */}
      <nav
        aria-label="Product sections"
        className="sticky top-14 z-20 -mx-2 flex gap-1.5 overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 px-3 py-2 backdrop-blur"
      >
        {SECTION_LINKS.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            className="whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--accent-soft)] hover:text-[var(--accent)]"
          >
            {s.label}
          </a>
        ))}
      </nav>

      {/* 1. Overview */}
      <section id="overview" className="ie-surface scroll-mt-28 space-y-5 rounded-2xl p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge label={product.brand?.name ?? "Generic"} tone="neutral" />
              <StatusBadge label={product.category.name} tone="neutral" />
              <StatusBadge
                label={
                  groupedSpecs.verifiedCount > 0
                    ? `${groupedSpecs.verifiedCount} verified spec(s)`
                    : "Specs pending verification"
                }
                tone={groupedSpecs.verifiedCount > 0 ? "ok" : "warn"}
              />
              {product.is_demo_seed && <DemoDataBanner compact />}
            </div>
            <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-3xl">
              {product.title}
            </h1>
            {product.description && (
              <p className="max-w-3xl text-sm leading-relaxed text-[var(--text-secondary)]">
                {product.description}
              </p>
            )}
          </div>

          {activeVariant && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3 text-right">
              <div className="text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
                Best known offer
              </div>
              <div className="mt-0.5 font-mono text-xl font-semibold text-[var(--text-primary)]">
                {comparison?.winners.cheapest
                  ? formatINR(
                      Number(
                        comparison.winners.cheapest.offer.comparable_total_inr ??
                          comparison.winners.cheapest.offer.base_known_cost_inr,
                      ),
                    )
                  : "Unavailable"}
              </div>
              <div className="mt-1">
                {comparison?.winners.cheapest ? (
                  <PriceFreshnessBadge
                    priceState={comparison.winners.cheapest.offer.price_state}
                    freshnessTier={comparison.winners.cheapest.offer.freshness_tier}
                  />
                ) : (
                  <span className="text-[11px] text-[var(--text-muted)]">
                    No active verified offer yet
                  </span>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Why this product matches */}
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--accent-soft)] p-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-[var(--accent)]">
            Why this product matches
          </div>
          <ul className="mt-2 grid gap-1.5 text-xs text-[var(--text-primary)] sm:grid-cols-2">
            {suitabilityNotes.matchReasons.map((reason, idx) => (
              <li key={idx} className="flex items-start gap-2">
                <span aria-hidden="true" className="text-[var(--accent)]">✓</span>
                <span>{reason}</span>
              </li>
            ))}
          </ul>
        </div>

        {/* Variant selector */}
        {product.variants.length > 0 && (
          <div className="space-y-2">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Select exact configuration
            </p>
            <div className="flex flex-wrap gap-2">
              {product.variants.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  onClick={() => setSelectedVariantId(v.id)}
                  className={`rounded-xl border px-3.5 py-2 text-xs font-medium transition-colors ${
                    v.id === activeVariant?.id
                      ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  {v.variant_label}
                </button>
              ))}
            </div>
          </div>
        )}

        {activeVariant && (
          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-[var(--border-subtle)] pt-4 text-xs">
            <div className="flex flex-wrap gap-4 font-mono text-[11px] text-[var(--text-muted)]">
              <span>Model: {activeVariant.model_number ?? "Unspecified"}</span>
              <span>MPN/ISBN: {activeVariant.mpn_or_isbn ?? "Unspecified"}</span>
              <span>Region: {activeVariant.region_code}</span>
              <span>ID: {activeVariant.sku_fingerprint.slice(0, 12)}</span>
            </div>
            <Link
              href={`/compare?ids=${encodeURIComponent(activeVariant.id)}`}
              className="ie-btn-secondary rounded-xl px-3.5 py-1.5 text-xs font-medium"
            >
              Compare variant →
            </Link>
          </div>
        )}
      </section>

      <PricingDisclosureNote demo={product.is_demo_seed} />

      {actionMsg && (
        <div className="rounded-xl border border-emerald-500/40 bg-[var(--ok-bg)] px-4 py-2.5 text-xs text-[var(--ok-text)]">
          {actionMsg}
        </div>
      )}
      {actionErr && (
        <div role="alert" className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">
          {actionErr}
        </div>
      )}

      {/* Logged-in quick tracking controls */}
      {user && activeVariant && (
        <section className="ie-surface grid gap-3 rounded-2xl p-4 sm:grid-cols-3">
          <div className="flex flex-col gap-2">
            <label htmlFor="watch-target" className="text-[11px] font-medium text-[var(--text-secondary)]">
              Watchlist target budget (optional INR)
            </label>
            <div className="flex gap-2">
              <input
                id="watch-target"
                type="number"
                min="1"
                value={watchTarget}
                onChange={(e) => setWatchTarget(e.target.value)}
                placeholder="e.g., 65000"
                className="ie-input w-full rounded-lg px-2.5 py-1.5 text-xs"
              />
              <button
                type="button"
                onClick={handleWatchlist}
                className="ie-btn-primary whitespace-nowrap rounded-lg px-3 py-1.5 text-xs"
              >
                Watch
              </button>
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <label htmlFor="alert-target" className="text-[11px] font-medium text-[var(--text-secondary)]">
              Price alert target (INR)
            </label>
            <div className="flex gap-2">
              <input
                id="alert-target"
                type="number"
                min="1"
                value={alertTarget}
                onChange={(e) => setAlertTarget(e.target.value)}
                placeholder="e.g., 60000"
                className="ie-input w-full rounded-lg px-2.5 py-1.5 text-xs"
              />
              <button
                type="button"
                onClick={handleCreateAlert}
                className="ie-btn-secondary whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium"
              >
                Alert
              </button>
            </div>
          </div>

          <div className="flex items-end justify-end">
            <button
              type="button"
              onClick={() => setShowReportForm((s) => !s)}
              className="ie-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium"
            >
              {showReportForm ? "Cancel report" : "Report observed price"}
            </button>
          </div>

          {showReportForm && (
            <form
              onSubmit={handleCommunityReport}
              className="grid gap-3 border-t border-[var(--border-subtle)] pt-3 sm:col-span-3 sm:grid-cols-5"
            >
              <input
                required
                minLength={2}
                value={reportSeller}
                onChange={(e) => setReportSeller(e.target.value)}
                placeholder="Seller name"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              />
              <input
                required
                type="url"
                value={reportUrl}
                onChange={(e) => setReportUrl(e.target.value)}
                placeholder="https://seller.example/item"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              />
              <input
                required
                type="number"
                min="1"
                step="0.01"
                value={reportPrice}
                onChange={(e) => setReportPrice(e.target.value)}
                placeholder="Observed INR"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              />
              <select
                value={reportTax}
                onChange={(e) => setReportTax(e.target.value as typeof reportTax)}
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              >
                <option value="unknown">Tax unknown</option>
                <option value="included">Tax included</option>
                <option value="excluded">Tax excluded</option>
              </select>
              <button
                type="submit"
                className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#06121f]"
              >
                Submit report
              </button>
            </form>
          )}
        </section>
      )}

      {/* 2. Specifications */}
      <section id="specifications" className="ie-surface scroll-mt-28 space-y-3 rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">2. Specifications</h2>
          <span className="text-xs text-[var(--text-muted)]">
            {groupedSpecs.verifiedCount} verified / {groupedSpecs.all.length} total attribute(s)
          </span>
        </div>
        {groupedSpecs.all.length === 0 ? (
          <UnverifiedSpecEmptyState topic="Detailed hardware" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border-subtle)] text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                <tr>
                  <th className="py-2 pr-4">Attribute</th>
                  <th className="py-2 pr-4">Value</th>
                  <th className="py-2">Verification</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]/70">
                {groupedSpecs.all.map((s) => (
                  <tr key={s.attr_key}>
                    <td className="py-2.5 pr-4 font-mono text-[var(--text-secondary)]">{s.attr_key}</td>
                    <td className="py-2.5 pr-4 text-[var(--text-primary)]">{formatSpecValue(s)}</td>
                    <td className="py-2.5">
                      <StatusBadge
                        label={s.is_verified ? "Verified" : "Unverified"}
                        tone={s.is_verified ? "ok" : "warn"}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 3, 4, 5 — Display / CPU-GPU / Portability */}
      <div className="grid gap-5 lg:grid-cols-3">
        <section id="display" className="ie-surface scroll-mt-28 space-y-3 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">3. Display quality</h2>
          {groupedSpecs.display.length > 0 ? (
            <SpecMiniGrid specs={groupedSpecs.display} />
          ) : (
            <UnverifiedSpecEmptyState topic="Display (panel, brightness, colour coverage)" />
          )}
        </section>

        <section id="performance" className="ie-surface scroll-mt-28 space-y-3 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">4. CPU / GPU performance</h2>
          {groupedSpecs.performance.length > 0 ? (
            <SpecMiniGrid specs={groupedSpecs.performance} />
          ) : (
            <UnverifiedSpecEmptyState topic="CPU, GPU, RAM and storage" />
          )}
        </section>

        <section id="portability" className="ie-surface scroll-mt-28 space-y-3 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">5. Portability &amp; battery</h2>
          {groupedSpecs.portability.length > 0 ? (
            <SpecMiniGrid specs={groupedSpecs.portability} />
          ) : (
            <UnverifiedSpecEmptyState topic="Weight, dimensions and battery" />
          )}
        </section>
      </div>

      {/* 6 & 7 — Programming & Gaming Suitability */}
      <div className="grid gap-5 md:grid-cols-2">
        <section id="programming" className="ie-surface scroll-mt-28 space-y-2.5 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">6. Programming suitability</h2>
          <ul className="space-y-2 text-xs leading-relaxed text-[var(--text-secondary)]">
            {suitabilityNotes.programming.map((n, i) => (
              <li key={i} className="flex items-start gap-2">
                <span aria-hidden="true" className="text-[var(--accent)]">•</span>
                <span>{n}</span>
              </li>
            ))}
          </ul>
        </section>

        <section id="gaming" className="ie-surface scroll-mt-28 space-y-2.5 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">7. Gaming suitability</h2>
          <ul className="space-y-2 text-xs leading-relaxed text-[var(--text-secondary)]">
            {suitabilityNotes.gaming.map((n, i) => (
              <li key={i} className="flex items-start gap-2">
                <span aria-hidden="true" className="text-[var(--accent)]">•</span>
                <span>{n}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* 8. Review Trust & Explanation */}
      {activeVariant && (
        <section id="reviews" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-[var(--text-primary)]">
                8. Review trust &amp; explanation
              </h2>
              <p className="text-xs text-[var(--text-secondary)]">
                {reviewsSummary?.trust_notice ??
                  "Verified student experiences and transparent LightGBM + TreeSHAP review checks."}
              </p>
            </div>
            {user && (
              <button
                type="button"
                onClick={() => setShowExpForm((s) => !s)}
                className="ie-btn-secondary rounded-xl px-3 py-1.5 text-xs font-medium"
              >
                {showExpForm ? "Cancel" : "Share student experience"}
              </button>
            )}
          </div>

          {reviewsSummary && (
            <div className="flex flex-wrap gap-2 text-xs">
              <StatusBadge label={`Reviews: ${reviewsSummary.review_count}`} tone="neutral" />
              <StatusBadge
                label={`Student reports: ${reviewsSummary.student_experience_count}`}
                tone={reviewsSummary.student_experience_count > 0 ? "ok" : "neutral"}
              />
              {reviewsSummary.average_months_owned && (
                <StatusBadge
                  label={`Avg owned: ${reviewsSummary.average_months_owned} mo`}
                  tone="neutral"
                />
              )}
            </div>
          )}

          {showExpForm && user && (
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setActionMsg(null);
                setActionErr(null);
                try {
                  await submitStudentExperience(activeVariant.id, {
                    months_owned: Number(expMonths),
                    condition_now: expCondition,
                    failure_occurred: false,
                    endorsement_type: expEndorse,
                    pros: expPros || null,
                    cons: expCons || null,
                  });
                  setActionMsg("Verified student experience submitted.");
                  setShowExpForm(false);
                  setExpPros("");
                  setExpCons("");
                  void loadVariantData();
                } catch (err) {
                  setActionErr(
                    err instanceof Error ? err.message : "Could not submit student experience.",
                  );
                }
              }}
              className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4 sm:grid-cols-3"
            >
              <input
                type="number"
                min="0"
                max="120"
                required
                value={expMonths}
                onChange={(e) => setExpMonths(e.target.value)}
                placeholder="Months owned"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              />
              <input
                required
                minLength={2}
                value={expCondition}
                onChange={(e) => setExpCondition(e.target.value)}
                placeholder="Condition now"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              />
              <select
                value={expEndorse}
                onChange={(e) => setExpEndorse(e.target.value as typeof expEndorse)}
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs"
              >
                <option value="recommended">Recommended</option>
                <option value="conditional">Conditional</option>
                <option value="avoid">Avoid</option>
              </select>
              <input
                value={expPros}
                onChange={(e) => setExpPros(e.target.value)}
                placeholder="Pros (optional)"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs sm:col-span-1"
              />
              <input
                value={expCons}
                onChange={(e) => setExpCons(e.target.value)}
                placeholder="Cons / tradeoffs (optional)"
                className="ie-input rounded-lg px-2.5 py-1.5 text-xs sm:col-span-1"
              />
              <button
                type="submit"
                className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#06121f]"
              >
                Submit experience
              </button>
            </form>
          )}

          <div className="space-y-2 border-t border-[var(--border-subtle)] pt-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Paste-to-Audit Review Checker (LightGBM + TreeSHAP)
            </h3>
            <div className="flex flex-col gap-2 sm:flex-row">
              <textarea
                rows={2}
                value={auditBody}
                onChange={(e) => setAuditBody(e.target.value)}
                placeholder="Paste any external review text to check for technical specificity vs hype phrasing…"
                className="ie-input flex-1 rounded-xl px-3 py-2 text-xs"
              />
              <button
                type="button"
                onClick={async () => {
                  if (!auditBody.trim()) return;
                  try {
                    const res = await auditReviewText({ body: auditBody });
                    setAuditResult(res.data);
                  } catch (err) {
                    setActionErr(err instanceof Error ? err.message : "Review audit failed.");
                  }
                }}
                className="ie-btn-primary rounded-xl px-4 py-2 text-xs"
              >
                Audit text
              </button>
            </div>
            {auditResult && (
              <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge
                    label={auditResult.label.replace(/_/g, " ")}
                    tone={
                      auditResult.label === "likely_genuine"
                        ? "ok"
                        : auditResult.label === "suspicious"
                          ? "error"
                          : "warn"
                    }
                  />
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                    Confidence: {auditResult.confidence} · {auditResult.model_version}
                  </span>
                </div>
                <ul className="list-disc space-y-0.5 pl-5 text-[11px] text-[var(--text-secondary)]">
                  {auditResult.drivers.map((d, i) => (
                    <li key={i}>
                      {d.detail}
                      {typeof d.shap_value === "number" && (
                        <span className="ml-1 font-mono text-[10px] text-[var(--accent)]">
                          (SHAP: {d.shap_value > 0 ? "+" : ""}
                          {d.shap_value.toFixed(3)})
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
                {auditResult.unavailable_signals && auditResult.unavailable_signals.length > 0 && (
                  <p className="text-[10px] text-[var(--warn-text)]">
                    Unavailable single-text signals:{" "}
                    {auditResult.unavailable_signals.map((s) => s.replace(/_/g, " ")).join(", ")}.
                  </p>
                )}
                <p className="text-[10px] text-[var(--text-muted)]">{auditResult.disclaimer}</p>
              </div>
            )}
          </div>
        </section>
      )}

      {/* 9. Price History & Seller Offers */}
      {activeVariant && (
        <section id="pricing" className="scroll-mt-28 space-y-5">
          <div className="ie-surface space-y-4 rounded-2xl p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold text-[var(--text-primary)]">
                9. Price history &amp; seller offers
              </h2>
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <input
                  type="number"
                  min="1"
                  value={budgetCapInr}
                  onChange={(e) => setBudgetCapInr(e.target.value)}
                  placeholder="Budget cap (INR)"
                  className="ie-input w-36 rounded-lg px-2.5 py-1 text-xs"
                />
                <label className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                  <input
                    type="checkbox"
                    checked={includeStale}
                    onChange={(e) => setIncludeStale(e.target.checked)}
                  />
                  Include stale
                </label>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {WINNER_LABELS.map(({ key, title }) => {
                const w = comparison?.winners[key] ?? null;
                const reason = comparison?.ineligible_reasons[key];
                return (
                  <div
                    key={key}
                    className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 text-xs"
                  >
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--accent)]">
                      {title}
                    </div>
                    {w ? (
                      <div className="mt-2 space-y-1.5">
                        <div className="font-semibold text-[var(--text-primary)]">{w.offer.seller.name}</div>
                        <div className="font-mono text-base font-semibold text-[var(--ok-text)]">
                          {formatINR(Number(w.offer.comparable_total_inr ?? w.offer.base_known_cost_inr))}
                        </div>
                        <PriceFreshnessBadge
                          priceState={w.offer.price_state}
                          freshnessTier={w.offer.freshness_tier}
                        />
                        <p className="text-[11px] text-[var(--text-secondary)]">{w.explanation.summary}</p>
                        <a
                          href={w.offer.seller_url}
                          target="_blank"
                          rel="noopener noreferrer nofollow sponsored"
                          className="inline-block text-[11px] font-medium text-[var(--accent)] hover:underline"
                        >
                          View offer →
                        </a>
                      </div>
                    ) : (
                      <p className="mt-2 text-[11px] text-[var(--text-muted)]">
                        {reason ?? "No eligible verified offer currently available."}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="space-y-2 border-t border-[var(--border-subtle)] pt-4">
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                Seller offers ({offers.length})
              </h3>
              {offers.length === 0 ? (
                <p className="text-xs text-[var(--text-muted)]">
                  No active verified offers are currently stored for this exact variant. InsightEd
                  keeps verified products discoverable even when live pricing is unavailable.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[var(--border-subtle)] text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                      <tr>
                        <th className="py-2 pr-4">Seller</th>
                        <th className="py-2 pr-4">Condition</th>
                        <th className="py-2 pr-4">Total / Base</th>
                        <th className="py-2 pr-4">Shipping / Tax</th>
                        <th className="py-2 pr-4">Freshness</th>
                        <th className="py-2">Link</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]/70">
                      {offers.map((offer) => (
                        <tr key={offer.id}>
                          <td className="py-2.5 pr-4 font-medium text-[var(--text-primary)]">
                            {offer.seller.name}
                          </td>
                          <td className="py-2.5 pr-4 capitalize text-[var(--text-secondary)]">
                            {offer.item_condition}
                          </td>
                          <td className="py-2.5 pr-4 font-mono text-[var(--text-primary)]">
                            {formatINR(Number(offer.comparable_total_inr ?? offer.base_known_cost_inr))}
                          </td>
                          <td className="py-2.5 pr-4 text-[var(--text-secondary)]">
                            {offer.shipping_unknown
                              ? "Shipping unknown"
                              : offer.shipping_charge_inr
                                ? `Ship ${formatINR(Number(offer.shipping_charge_inr))}`
                                : "Free"}{" "}
                            · Tax {offer.tax_status}
                          </td>
                          <td className="py-2.5 pr-4">
                            <PriceFreshnessBadge
                              priceState={offer.price_state}
                              freshnessTier={offer.freshness_tier}
                            />
                          </td>
                          <td className="py-2.5">
                            <a
                              href={offer.seller_url}
                              target="_blank"
                              rel="noopener noreferrer nofollow sponsored"
                              className="font-medium text-[var(--accent)] hover:underline"
                            >
                              Open →
                            </a>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-[var(--text-primary)]">Price history</h3>
                <div className="flex gap-1">
                  {(["30d", "90d", "180d", "all"] as const).map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => setHistoryRange(r)}
                      className={`rounded-lg px-2.5 py-1 font-mono text-[11px] ${
                        historyRange === r
                          ? "bg-[var(--accent)] font-semibold text-[var(--accent-ink)]"
                          : "border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]"
                      }`}
                    >
                      {r}
                    </button>
                  ))}
                </div>
              </div>
              {history ? (
                <PriceHistoryChart history={history} />
              ) : (
                <p className="text-xs text-[var(--text-muted)]">Loading verified price history…</p>
              )}
            </div>
          </div>
        </section>
      )}

      {/* 10. Compatibility */}
      <section id="compatibility" className="ie-surface scroll-mt-28 space-y-3 rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">10. Compatibility</h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Check this hardware against your target engineering workloads (CAD, ML/AI, coding, embedded labs) using the deterministic compatibility solver.
            </p>
          </div>
          <Link href="/compatibility" className="ie-btn-secondary rounded-xl px-4 py-2 text-xs font-medium">
            Open compatibility checker →
          </Link>
        </div>
      </section>

      {/* 11. Source Evidence & Student Ecosystem */}
      {selectedVariantId && (
        <section id="evidence" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-[var(--text-primary)]">
              11. Source evidence &amp; Student Ecosystem
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              {product.is_demo_seed
                ? "This item comes from InsightEd's labelled starter catalogue. Live seller prices and detailed hardware specs remain marked unavailable until verified through authorized sources."
                : "This item was ingested from an authorized external discovery source with preserved provenance."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <Link
              href={`/marketplace/create?variantId=${encodeURIComponent(selectedVariantId)}`}
              className="ie-btn-primary rounded-xl px-3.5 py-2"
            >
              Sell Yours Used
            </Link>
            <Link
              href={`/groups/create?variantId=${encodeURIComponent(selectedVariantId)}`}
              className="ie-btn-secondary rounded-xl px-3.5 py-2 font-medium"
            >
              Start Group Buy
            </Link>
            <Link href="/marketplace" className="ie-btn-secondary rounded-xl px-3.5 py-2">
              Browse Marketplace
            </Link>
            <Link href="/rentals" className="ie-btn-secondary rounded-xl px-3.5 py-2">
              Browse Rentals
            </Link>
            <Link href="/labs" className="ie-btn-secondary rounded-xl px-3.5 py-2">
              Check Lab Availability
            </Link>
          </div>
        </section>
      )}
    </main>
  );
}
