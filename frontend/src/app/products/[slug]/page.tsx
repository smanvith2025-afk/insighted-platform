"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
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
  enrichVariantSpecs,
  getProductDetail,
  getVariantPriceHistory,
  getVariantReviews,
  listVariantOffers,
  submitCommunityOfferReport,
  submitStudentExperience,
  triggerVariantReviewResearch,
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
  { id: "configuration", label: "Configurations" },
  { id: "specifications", label: "Specs" },
  { id: "display-performance", label: "Display & Perf" },
  { id: "suitability", label: "Gaming & Coding" },
  { id: "pro-reviews", label: "Pro Reviews" },
  { id: "owner-reviews", label: "Owner Reviews" },
  { id: "review-trust", label: "Trust & Topics" },
  { id: "seller-offers", label: "Prices & Offers" },
  { id: "price-history", label: "Price History" },
  { id: "compatibility", label: "Compatibility" },
  { id: "evidence", label: "Evidence" },
];

interface SpecRow {
  attr_key: string;
  value_text: string | null;
  value_numeric: string | null;
  unit: string | null;
  value_bool: boolean | null;
  is_verified: boolean;
  source_type?: string | null;
}

function formatSpecValue(s: SpecRow): string {
  if (s.value_text !== null && s.value_text !== "") return s.value_text;
  if (s.value_numeric !== null && s.value_numeric !== "") {
    return `${s.value_numeric}${s.unit ? ` ${s.unit}` : ""}`;
  }
  if (s.value_bool !== null) return s.value_bool ? "Yes" : "No";
  return "—";
}

function UnverifiedSpecEmptyState({ topic }: { topic: string }) {
  return (
    <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3 text-xs text-[var(--text-muted)]">
      {topic} specifications are{" "}
      <strong className="font-medium text-[var(--text-secondary)]">
        not yet verified in specification evidence
      </strong>
      . InsightEd never fabricates missing specs, panels, or runtimes.
    </div>
  );
}

const SPEC_GROUPS: Array<{ title: string; keys: string[] }> = [
  { title: "Processor", keys: ["cpu", "processor", "cpu_cores", "cpu_clock_ghz"] },
  { title: "Graphics", keys: ["gpu", "gpu_type", "vram_gb", "gpu_tgp_w"] },
  { title: "Memory", keys: ["ram_gb", "ram_type", "ram_speed_mhz", "ram_slots", "upgradeable_ram", "max_ram_gb"] },
  { title: "Storage", keys: ["storage_gb", "storage_interface", "storage_slots", "ssd"] },
  {
    title: "Display",
    keys: [
      "display_inches", "resolution", "panel_type", "refresh_hz",
      "brightness_nits", "color_gamut", "color_accuracy_delta_e", "hdr", "response_time_ms",
    ],
  },
  { title: "Portability", keys: ["weight_kg", "charger_weight_g", "dimensions", "chassis_material"] },
  { title: "Battery & Cooling", keys: ["battery_wh", "battery_runtime_wifi_h", "charging", "cooling_fan_noise_db"] },
  {
    title: "Connectivity & Other",
    keys: ["ports", "thunderbolt_usb4", "hdmi", "ethernet", "wireless", "bluetooth", "webcam", "speakers", "keyboard", "os", "warranty"],
  },
];

export default function ProductDetailPage() {
  const params = useParams<{ slug: string }>();
  const router = useRouter();
  const sp = useSearchParams();
  const slug = params?.slug ?? "";
  const initialVariantParam = sp.get("variant") ?? "";
  const { user } = useAuth();

  const [product, setProduct] = useState<ProductDetail | null>(null);
  const [selectedVariantId, setSelectedVariantId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [imgFailed, setImgFailed] = useState(false);

  const [budgetCapInr, setBudgetCapInr] = useState("");
  const [includeStale, setIncludeStale] = useState(false);
  const [offers, setOffers] = useState<OfferDTO[]>([]);
  const [comparison, setComparison] = useState<ComparisonResponse | null>(null);
  const [historyRange, setHistoryRange] = useState<"30d" | "90d" | "180d" | "all">("90d");
  const [history, setHistory] = useState<PriceHistoryResponse | null>(null);
  const [reviewsSummary, setReviewsSummary] = useState<VariantReviewsSummary | null>(null);
  const [researchingReviews, setResearchingReviews] = useState(false);
  const [enrichingSpecs, setEnrichingSpecs] = useState(false);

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
        const matchParam = res.data.variants.find((v) => v.id === initialVariantParam);
        setSelectedVariantId(matchParam?.id ?? res.data.variants[0]?.id ?? "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Product not found."))
      .finally(() => setLoading(false));
  }, [slug, initialVariantParam]);

  const loadVariantData = useCallback(async () => {
    if (!selectedVariantId) return;
    setImgFailed(false);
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
      source_type: s.source_type ?? null,
    }));
    const byKey = new Map(specs.map((s) => [s.attr_key.toLowerCase(), s]));
    const assigned = new Set<string>();
    const sections = SPEC_GROUPS.map((g) => {
      const items = g.keys
        .map((k) => {
          const hit = byKey.get(k);
          if (hit) assigned.add(k);
          return hit;
        })
        .filter((x): x is SpecRow => Boolean(x));
      return { title: g.title, items };
    });
    const extras = specs.filter((s) => !assigned.has(s.attr_key.toLowerCase()));
    if (extras.length > 0) {
      sections.push({ title: "Other verified attributes", items: extras });
    }
    return {
      all: specs,
      verifiedCount: specs.filter((s) => s.is_verified).length,
      sections: sections.filter((s) => s.items.length > 0),
    };
  }, [activeVariant]);

  const handleResearchReviews = async () => {
    if (!selectedVariantId) return;
    setResearchingReviews(true);
    setActionMsg(null);
    setActionErr(null);
    try {
      const res = await triggerVariantReviewResearch(selectedVariantId);
      setReviewsSummary(res.data);
      setActionMsg("Live review & independent benchmark research updated.");
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Could not research reviews right now.");
    } finally {
      setResearchingReviews(false);
    }
  };

  const handleEnrichSpecs = async () => {
    if (!selectedVariantId) return;
    setEnrichingSpecs(true);
    setActionMsg(null);
    setActionErr(null);
    try {
      const res = await enrichVariantSpecs(selectedVariantId);
      const refreshed = await getProductDetail(slug);
      setProduct(refreshed.data);
      setActionMsg(
        res.data.added_specs > 0
          ? `Added ${res.data.added_specs} verified specification(s) (${res.data.after_completeness_pct ?? 0}% complete).`
          : "No additional verified specifications found from permitted free sources yet.",
      );
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Could not enrich specifications right now.");
    } finally {
      setEnrichingSpecs(false);
    }
  };

  const selectVariant = (vid: string) => {
    setSelectedVariantId(vid);
    const next = new URLSearchParams(sp.toString());
    next.set("variant", vid);
    router.replace(`/products/${encodeURIComponent(slug)}?${next.toString()}`, { scroll: false });
  };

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

  const proReviews = reviewsSummary?.professional_reviews ?? [];
  const benchmarks = reviewsSummary?.benchmarks ?? [];
  const topicSentiments = reviewsSummary?.topic_sentiments ?? [];
  const ownerReviews = reviewsSummary?.reviews ?? [];
  const primaryImage =
    activeVariant?.primary_image_url ??
    product.variants.find((v) => v.primary_image_url)?.primary_image_url ??
    null;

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

      {/* Sticky 12-Section Jump Nav */}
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
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="flex items-start gap-5">
            {primaryImage && !imgFailed && (
              <div className="hidden h-28 w-28 shrink-0 items-center justify-center overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-white p-2 sm:flex">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={primaryImage}
                  alt={product.family_name || product.title}
                  onError={() => setImgFailed(true)}
                  className="max-h-full max-w-full object-contain"
                />
              </div>
            )}
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge label={product.brand?.name ?? "Generic"} tone="neutral" />
                <StatusBadge label={product.category.name} tone="neutral" />
                <StatusBadge
                  label={`${product.variants.length} configuration${product.variants.length === 1 ? "" : "s"}`}
                  tone="neutral"
                />
                <StatusBadge
                  label={
                    groupedSpecs.verifiedCount > 0
                      ? `${groupedSpecs.verifiedCount} verified spec(s)`
                      : "Specs pending verification"
                  }
                  tone={groupedSpecs.verifiedCount > 0 ? "ok" : "warn"}
                />
                {activeVariant?.is_demo_seed && <DemoDataBanner compact />}
              </div>
              <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-3xl">
                {product.family_name || product.title}
              </h1>
              {product.description && (
                <p className="max-w-3xl text-sm leading-relaxed text-[var(--text-secondary)]">
                  {product.description}
                </p>
              )}
            </div>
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
                  : offers[0]
                    ? formatINR(Number(offers[0].comparable_total_inr ?? offers[0].base_known_cost_inr))
                    : "Unavailable"}
              </div>
              <div className="mt-1">
                {comparison?.winners.cheapest ? (
                  <PriceFreshnessBadge
                    priceState={comparison.winners.cheapest.offer.price_state}
                    freshnessTier={comparison.winners.cheapest.offer.freshness_tier}
                  />
                ) : offers[0] ? (
                  <PriceFreshnessBadge
                    priceState={offers[0].price_state}
                    freshnessTier={offers[0].freshness_tier}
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
      </section>

      {/* 2. Exact Configuration */}
      <section id="configuration" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">
              2. Exact configuration ({product.variants.length})
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Distinct generations, model numbers, GPUs, RAM, and storage configurations are kept separate so offers and reviews never mix.
            </p>
          </div>
          {product.variants.length > 1 && (
            <Link
              href={`/compare?ids=${encodeURIComponent(product.variants.slice(0, 4).map((v) => v.id).join(","))}`}
              className="ie-btn-secondary rounded-xl px-3.5 py-1.5 text-xs font-medium"
            >
              Compare family configs →
            </Link>
          )}
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {product.variants.map((v) => {
            const active = v.id === activeVariant?.id;
            return (
              <button
                key={v.id}
                type="button"
                onClick={() => selectVariant(v.id)}
                className={`rounded-xl border p-3.5 text-left transition-all ${
                  active
                    ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  {v.generation_year && (
                    <span className="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--accent)]">
                      {v.generation_year}
                    </span>
                  )}
                  <span className="text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                    {v.is_demo_seed ? "Starter" : "Discovered"}
                  </span>
                  {v.identity_status === "uncertain" && (
                    <span className="rounded bg-[var(--warn-bg)] px-1.5 py-0.5 text-[10px] text-[var(--warn-text)]">
                      Uncertain ID
                    </span>
                  )}
                </div>
                <div className={`mt-1 text-xs font-semibold ${active ? "text-[var(--accent)]" : "text-[var(--text-primary)]"}`}>
                  {v.variant_label}
                </div>
                <div className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">
                  Model: {v.model_number ?? "Unspecified"} · {v.region_code}
                </div>
              </button>
            );
          })}
        </div>
      </section>

      <PricingDisclosureNote demo={activeVariant?.is_demo_seed ?? product.is_demo_seed} />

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
                placeholder="e.g., 165000"
                className="ie-input w-full rounded-lg px-2.5 py-1.5 text-xs"
              />
              <button type="button" onClick={handleWatchlist} className="ie-btn-primary whitespace-nowrap rounded-lg px-3 py-1.5 text-xs">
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
                placeholder="e.g., 150000"
                className="ie-input w-full rounded-lg px-2.5 py-1.5 text-xs"
              />
              <button type="button" onClick={handleCreateAlert} className="ie-btn-secondary whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium">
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
              <input required minLength={2} value={reportSeller} onChange={(e) => setReportSeller(e.target.value)} placeholder="Seller name" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
              <input required type="url" value={reportUrl} onChange={(e) => setReportUrl(e.target.value)} placeholder="https://seller.example/item" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
              <input required type="number" min="1" step="0.01" value={reportPrice} onChange={(e) => setReportPrice(e.target.value)} placeholder="Observed INR" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
              <select value={reportTax} onChange={(e) => setReportTax(e.target.value as typeof reportTax)} className="ie-input rounded-lg px-2.5 py-1.5 text-xs">
                <option value="unknown">Tax unknown</option>
                <option value="included">Tax included</option>
                <option value="excluded">Tax excluded</option>
              </select>
              <button type="submit" className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#06121f]">
                Submit report
              </button>
            </form>
          )}
        </section>
      )}

      {/* 3. Complete Specifications */}
      <section id="specifications" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">3. Complete specifications</h2>
          <div className="flex items-center gap-3">
            <span className="text-xs text-[var(--text-muted)]">
              {groupedSpecs.verifiedCount} verified / {groupedSpecs.all.length} total attribute(s)
            </span>
            <button
              type="button"
              disabled={enrichingSpecs || !selectedVariantId}
              onClick={handleEnrichSpecs}
              className="ie-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            >
              {enrichingSpecs ? "Enriching…" : "Enrich specs"}
            </button>
          </div>
        </div>
        {groupedSpecs.all.length === 0 ? (
          <UnverifiedSpecEmptyState topic="Detailed hardware" />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {groupedSpecs.sections.map((sec) => (
              <div key={sec.title} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4">
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-[var(--accent)]">
                  {sec.title}
                </h3>
                <dl className="divide-y divide-[var(--border-subtle)]/60 text-xs">
                  {sec.items.map((s) => (
                    <div key={s.attr_key} className="flex items-center justify-between gap-3 py-1.5">
                      <dt className="font-mono text-[var(--text-muted)]">{s.attr_key.replace(/_/g, " ")}</dt>
                      <dd className="flex items-center gap-2 text-right text-[var(--text-primary)]">
                        <span>{formatSpecValue(s)}</span>
                        <StatusBadge label={s.is_verified ? "Verified" : "Unverified"} tone={s.is_verified ? "ok" : "warn"} />
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 4. Display & Performance Benchmarks */}
      <section id="display-performance" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">
          4. Display &amp; performance benchmarks
        </h2>
        {benchmarks.length === 0 ? (
          <UnverifiedSpecEmptyState topic="Independent lab benchmark" />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {benchmarks.map((bm) => (
              <div key={bm.id} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="uppercase tracking-wider text-[10px] font-semibold text-[var(--accent)]">
                    {bm.category}
                  </span>
                  <span className="text-[10px] text-[var(--text-muted)]">
                    {bm.is_independently_measured ? "Independently measured" : "Published spec"}
                  </span>
                </div>
                <div className="mt-1 font-medium text-[var(--text-primary)]">{bm.metric_name}</div>
                <div className="mt-1 font-mono text-lg font-semibold text-[var(--ok-text)]">
                  {bm.value_numeric !== null ? Number(bm.value_numeric) : bm.value_text ?? "—"}
                  {bm.unit ? <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">{bm.unit}</span> : null}
                </div>
                {bm.test_methodology && (
                  <p className="mt-1 text-[11px] leading-snug text-[var(--text-muted)]">{bm.test_methodology}</p>
                )}
                <a
                  href={bm.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-block text-[11px] text-[var(--accent)] hover:underline"
                >
                  Source: {bm.source_name} →
                </a>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 5. Gaming & Programming Suitability */}
      <section id="suitability" className="grid gap-5 md:grid-cols-2 scroll-mt-28">
        <div className="ie-surface space-y-2 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">5. Gaming suitability</h2>
          <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {groupedSpecs.all.some((s) => s.attr_key === "gpu")
              ? `Equipped GPU evidence: ${formatSpecValue(groupedSpecs.all.find((s) => s.attr_key === "gpu")!)}. Check TGP, VRAM, and cooling benchmarks above before heavy AAA workloads.`
              : "Dedicated GPU and cooling specifications are not yet verified for this configuration."}
          </p>
        </div>
        <div className="ie-surface space-y-2 rounded-2xl p-5">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">Programming suitability</h2>
          <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {groupedSpecs.all.some((s) => s.attr_key === "ram_gb")
              ? `Memory evidence: ${formatSpecValue(groupedSpecs.all.find((s) => s.attr_key === "ram_gb")!)}. Consider CPU core count, display sharpness, and owner keyboard/Linux feedback below.`
              : "RAM, CPU, and keyboard specifications are not yet verified for this configuration."}
          </p>
        </div>
      </section>

      {/* 6. Professional Reviews */}
      <section id="pro-reviews" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">
              6. Professional reviews ({proReviews.length})
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Independent hardware publications (e.g., Notebookcheck) and technical video reviewers.
            </p>
          </div>
          <button
            type="button"
            onClick={handleResearchReviews}
            disabled={researchingReviews}
            className="ie-btn-primary rounded-xl px-4 py-2 text-xs disabled:opacity-60"
          >
            {researchingReviews ? "Researching live sources…" : "Research live reviews"}
          </button>
        </div>

        {proReviews.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-4 text-xs text-[var(--text-muted)]">
            No professional reviews stored yet for this configuration. Click{" "}
            <strong className="text-[var(--text-secondary)]">Research live reviews</strong> to check authorized publications and reviewer feeds.
          </div>
        ) : (
          <div className="space-y-3">
            {proReviews.map((pr) => (
              <article key={pr.id} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-[var(--accent)]">{pr.publication}</span>
                    {pr.author && <span className="text-[var(--text-muted)]">by {pr.author}</span>}
                    <StatusBadge
                      label={pr.config_match_level === "exact_configuration" ? "Exact config" : "Family level"}
                      tone={pr.config_match_level === "exact_configuration" ? "ok" : "warn"}
                    />
                  </div>
                  {pr.score_value && (
                    <span className="rounded-lg bg-[var(--ok-bg)] px-2.5 py-0.5 font-mono font-semibold text-[var(--ok-text)]">
                      {Number(pr.score_value)} / {Number(pr.score_scale ?? 100)}
                    </span>
                  )}
                </div>
                <h3 className="mt-1.5 text-sm font-semibold text-[var(--text-primary)]">{pr.headline}</h3>
                {pr.summary && <p className="mt-1 leading-relaxed text-[var(--text-secondary)]">{pr.summary}</p>}
                {(pr.pros.length > 0 || pr.cons.length > 0) && (
                  <div className="mt-2.5 grid gap-2 sm:grid-cols-2">
                    {pr.pros.length > 0 && (
                      <ul className="space-y-0.5 text-[11px] text-[var(--ok-text)]">
                        {pr.pros.map((p, i) => <li key={i}>+ {p}</li>)}
                      </ul>
                    )}
                    {pr.cons.length > 0 && (
                      <ul className="space-y-0.5 text-[11px] text-[var(--warn-text)]">
                        {pr.cons.map((c, i) => <li key={i}>− {c}</li>)}
                      </ul>
                    )}
                  </div>
                )}
                <a
                  href={pr.review_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-2 inline-block font-medium text-[var(--accent)] hover:underline"
                >
                  Read original review →
                </a>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* 7. Owner Reviews & Verified Student Experiences */}
      <section id="owner-reviews" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">
              7. Owner reviews ({ownerReviews.length}) &amp; student reports ({reviewsSummary?.student_experience_count ?? 0})
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Deduplicated public engineer/owner discussions and verified student durability experiences.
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

        {showExpForm && user && activeVariant && (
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
                setActionErr(err instanceof Error ? err.message : "Could not submit student experience.");
              }
            }}
            className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-4 sm:grid-cols-3"
          >
            <input type="number" min="0" max="120" required value={expMonths} onChange={(e) => setExpMonths(e.target.value)} placeholder="Months owned" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
            <input required minLength={2} value={expCondition} onChange={(e) => setExpCondition(e.target.value)} placeholder="Condition now" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
            <select value={expEndorse} onChange={(e) => setExpEndorse(e.target.value as typeof expEndorse)} className="ie-input rounded-lg px-2.5 py-1.5 text-xs">
              <option value="recommended">Recommended</option>
              <option value="conditional">Conditional</option>
              <option value="avoid">Avoid</option>
            </select>
            <input value={expPros} onChange={(e) => setExpPros(e.target.value)} placeholder="Pros (optional)" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
            <input value={expCons} onChange={(e) => setExpCons(e.target.value)} placeholder="Cons / tradeoffs (optional)" className="ie-input rounded-lg px-2.5 py-1.5 text-xs" />
            <button type="submit" className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#06121f]">
              Submit experience
            </button>
          </form>
        )}

        {ownerReviews.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3 text-xs text-[var(--text-muted)]">
            Owner reviews are not yet researched for this configuration. Run{" "}
            <strong className="text-[var(--text-secondary)]">Research live reviews</strong> above to collect public discussions.
          </div>
        ) : (
          <div className="space-y-2.5">
            {ownerReviews.slice(0, 12).map((rv) => (
              <article key={rv.id} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge
                      label={rv.config_match_level === "exact_configuration" ? "Exact config" : "Family level"}
                      tone={rv.config_match_level === "exact_configuration" ? "ok" : "warn"}
                    />
                    {rv.assessment_label && (
                      <StatusBadge
                        label={rv.assessment_label.replace(/_/g, " ")}
                        tone={rv.assessment_label === "likely_genuine" ? "ok" : rv.assessment_label === "suspicious" ? "error" : "warn"}
                      />
                    )}
                    <span className="text-[11px] text-[var(--text-muted)]">
                      {rv.source_type.replace(/_/g, " ")}
                    </span>
                  </div>
                  {rv.source_url && (
                    <a href={rv.source_url} target="_blank" rel="noopener noreferrer" className="text-[11px] text-[var(--accent)] hover:underline">
                      Source →
                    </a>
                  )}
                </div>
                {rv.title && <div className="mt-1.5 font-medium text-[var(--text-primary)]">{rv.title}</div>}
                <p className="mt-1 leading-relaxed text-[var(--text-secondary)]">{rv.body}</p>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* 8. Review Trust Analysis & 12-Topic Sentiment */}
      <section id="review-trust" className="ie-surface scroll-mt-28 space-y-5 rounded-2xl p-6">
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            8. Review trust analysis &amp; topic sentiment
          </h2>
          <p className="text-xs text-[var(--text-secondary)]">
            {reviewsSummary?.trust_notice ??
              "Deduplicated counts, LightGBM + TreeSHAP authenticity distribution, and topic-wise sentiment."}
          </p>
        </div>

        {reviewsSummary && (
          <div className="flex flex-wrap gap-2 text-xs">
            <StatusBadge label={`Collected: ${reviewsSummary.total_reviews_collected ?? reviewsSummary.review_count}`} tone="neutral" />
            <StatusBadge label={`Deduplicated: ${reviewsSummary.deduplicated_review_count ?? reviewsSummary.review_count}`} tone="ok" />
            <StatusBadge label={`Exact config: ${reviewsSummary.exact_config_review_count ?? 0}`} tone="neutral" />
            <StatusBadge label={`Family level: ${reviewsSummary.family_level_review_count ?? 0}`} tone="warn" />
            {reviewsSummary.authenticity_distribution &&
              Object.entries(reviewsSummary.authenticity_distribution)
                .filter(([, cnt]) => cnt > 0)
                .map(([lbl, cnt]) => (
                  <StatusBadge
                    key={lbl}
                    label={`${lbl.replace(/_/g, " ")}: ${cnt}`}
                    tone={lbl === "likely_genuine" ? "ok" : lbl === "suspicious" ? "error" : "warn"}
                  />
                ))}
          </div>
        )}

        {/* 12-topic sentiment grid */}
        {topicSentiments.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {topicSentiments.map((ts) => {
              const total = Math.max(1, ts.positive_count + ts.negative_count + ts.mixed_count);
              const posPct = Math.round((ts.positive_count / total) * 100);
              const negPct = Math.round((ts.negative_count / total) * 100);
              return (
                <div key={ts.topic} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold capitalize text-[var(--text-primary)]">
                      {ts.topic.replace(/_/g, " ")}
                    </span>
                    <span className="font-mono text-[10px] text-[var(--text-muted)]">
                      +{ts.positive_count} / −{ts.negative_count} / ~{ts.mixed_count}
                    </span>
                  </div>
                  <div className="mt-1.5 flex h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-surface)]">
                    <div style={{ width: `${posPct}%` }} className="bg-emerald-500" />
                    <div style={{ width: `${negPct}%` }} className="bg-rose-500" />
                  </div>
                  {ts.recurring_complaints[0] && (
                    <p className="mt-1.5 text-[11px] text-[var(--warn-text)]">
                      Watch: {ts.recurring_complaints[0].slice(0, 95)}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Paste-to-Audit Review Checker */}
        <div className="space-y-2 border-t border-[var(--border-subtle)] pt-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Paste-to-Audit Review Checker (LightGBM + TreeSHAP)
          </h3>
          <div className="flex flex-col gap-2 sm:flex-row">
            <textarea
              rows={2}
              value={auditBody}
              onChange={(e) => setAuditBody(e.target.value)}
              placeholder="Paste any external review text to check for authenticity signals…"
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
                  tone={auditResult.label === "likely_genuine" ? "ok" : auditResult.label === "suspicious" ? "error" : "warn"}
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
                        (SHAP: {d.shap_value > 0 ? "+" : ""}{d.shap_value.toFixed(3)})
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              <p className="text-[10px] text-[var(--text-muted)]">{auditResult.disclaimer}</p>
            </div>
          )}
        </div>
      </section>

      {/* 9. Seller Offers & Pricing */}
      {activeVariant && (
        <section id="seller-offers" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-[var(--text-primary)]">
              9. Seller offers &amp; pricing ({offers.length})
            </h2>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <input type="number" min="1" value={budgetCapInr} onChange={(e) => setBudgetCapInr(e.target.value)} placeholder="Budget cap (INR)" className="ie-input w-36 rounded-lg px-2.5 py-1 text-xs" />
              <label className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                <input type="checkbox" checked={includeStale} onChange={(e) => setIncludeStale(e.target.checked)} />
                Include stale
              </label>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {WINNER_LABELS.map(({ key, title }) => {
              const w = comparison?.winners[key] ?? null;
              const reason = comparison?.ineligible_reasons[key];
              return (
                <div key={key} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-3.5 text-xs">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--accent)]">{title}</div>
                  {w ? (
                    <div className="mt-2 space-y-1.5">
                      <div className="font-semibold text-[var(--text-primary)]">{w.offer.seller.name}</div>
                      <div className="font-mono text-base font-semibold text-[var(--ok-text)]">
                        {formatINR(Number(w.offer.comparable_total_inr ?? w.offer.base_known_cost_inr))}
                      </div>
                      <PriceFreshnessBadge priceState={w.offer.price_state} freshnessTier={w.offer.freshness_tier} />
                      <a href={w.offer.seller_url} target="_blank" rel="noopener noreferrer nofollow sponsored" className="inline-block text-[11px] font-medium text-[var(--accent)] hover:underline">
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

          {offers.length > 0 && (
            <div className="overflow-x-auto border-t border-[var(--border-subtle)] pt-3">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                  <tr>
                    <th className="py-2 pr-4">Seller</th>
                    <th className="py-2 pr-4">Condition</th>
                    <th className="py-2 pr-4">Price</th>
                    <th className="py-2 pr-4">Shipping / Tax</th>
                    <th className="py-2 pr-4">Freshness</th>
                    <th className="py-2">Link</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]/70">
                  {offers.map((offer) => (
                    <tr key={offer.id}>
                      <td className="py-2.5 pr-4 font-medium text-[var(--text-primary)]">{offer.seller.name}</td>
                      <td className="py-2.5 pr-4 capitalize text-[var(--text-secondary)]">{offer.item_condition}</td>
                      <td className="py-2.5 pr-4 font-mono text-[var(--text-primary)]">{formatINR(Number(offer.comparable_total_inr ?? offer.base_known_cost_inr))}</td>
                      <td className="py-2.5 pr-4 text-[var(--text-secondary)]">
                        {offer.shipping_unknown ? "Shipping unknown" : offer.shipping_charge_inr ? `Ship ${formatINR(Number(offer.shipping_charge_inr))}` : "Free"} · Tax {offer.tax_status}
                      </td>
                      <td className="py-2.5 pr-4"><PriceFreshnessBadge priceState={offer.price_state} freshnessTier={offer.freshness_tier} /></td>
                      <td className="py-2.5">
                        <a href={offer.seller_url} target="_blank" rel="noopener noreferrer nofollow sponsored" className="font-medium text-[var(--accent)] hover:underline">
                          Open →
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* 10. Price History */}
      {activeVariant && (
        <section id="price-history" className="ie-surface scroll-mt-28 space-y-3 rounded-2xl p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-[var(--text-primary)]">10. Price history</h2>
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
          {history ? <PriceHistoryChart history={history} /> : <p className="text-xs text-[var(--text-muted)]">Loading verified price history…</p>}
        </section>
      )}

      {/* 11. Compatibility */}
      <section id="compatibility" className="ie-surface scroll-mt-28 flex flex-wrap items-center justify-between gap-3 rounded-2xl p-6">
        <div>
          <h2 className="text-base font-semibold text-[var(--text-primary)]">11. Compatibility</h2>
          <p className="text-xs text-[var(--text-secondary)]">
            Evaluate hardware against CAD, ML/AI, coding, and lab software profiles using the deterministic solver.
          </p>
        </div>
        <Link href="/compatibility" className="ie-btn-secondary rounded-xl px-4 py-2 text-xs font-medium">
          Open compatibility checker →
        </Link>
      </section>

      {/* 12. Evidence & Sources + Student Ecosystem */}
      {activeVariant && (
        <section id="evidence" className="ie-surface scroll-mt-28 space-y-4 rounded-2xl p-6">
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-[var(--text-primary)]">12. Evidence, sources &amp; Student Ecosystem</h2>
            <p className="text-xs text-[var(--text-secondary)]">
              SKU fingerprint <code className="font-mono">{activeVariant.sku_fingerprint.slice(0, 16)}</code> · Identity status:{" "}
              <strong className="text-[var(--text-primary)]">{activeVariant.identity_status ?? "verified"}</strong>.
              Amazon India, Flipkart, Croma, and Reliance Digital live pricing require approved commercial API/affiliate credentials and remain explicitly disabled until configured.
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <Link href={`/marketplace/create?variantId=${encodeURIComponent(activeVariant.id)}`} className="ie-btn-primary rounded-xl px-3.5 py-2">
              Sell Yours Used
            </Link>
            <Link href={`/groups/create?variantId=${encodeURIComponent(activeVariant.id)}`} className="ie-btn-secondary rounded-xl px-3.5 py-2 font-medium">
              Start Group Buy
            </Link>
            <Link href="/marketplace" className="ie-btn-secondary rounded-xl px-3.5 py-2">Browse Marketplace</Link>
            <Link href="/rentals" className="ie-btn-secondary rounded-xl px-3.5 py-2">Browse Rentals</Link>
            <Link href="/labs" className="ie-btn-secondary rounded-xl px-3.5 py-2">Check Lab Availability</Link>
          </div>
        </section>
      )}
    </main>
  );
}
