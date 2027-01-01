"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowUpRight, ChevronDown, RefreshCw, Sparkles } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { ExpandableSection, FadeIn } from "@/components/motion/motion-primitives";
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
import { resolveProductImage } from "@/lib/product-image";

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
  { id: "specifications", label: "Specifications" },
  { id: "display-performance", label: "Benchmarks" },
  { id: "suitability", label: "Suitability" },
  { id: "pro-reviews", label: "Pro Reviews" },
  { id: "owner-reviews", label: "Owner Reviews" },
  { id: "review-trust", label: "Trust & Topics" },
  { id: "seller-offers", label: "Pricing" },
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
    <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3.5 text-xs leading-relaxed text-[var(--text-muted)]">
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
  const initialBudgetParam = sp.get("budget") ?? "";
  const { user } = useAuth();

  const [product, setProduct] = useState<ProductDetail | null>(null);
  const [selectedVariantId, setSelectedVariantId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [failedImgUrls, setFailedImgUrls] = useState<string[]>([]);

  const [budgetCapInr, setBudgetCapInr] = useState(initialBudgetParam);
  const [includeStale, setIncludeStale] = useState(false);
  const [offers, setOffers] = useState<OfferDTO[]>([]);
  const [comparison, setComparison] = useState<ComparisonResponse | null>(null);
  const [historyRange, setHistoryRange] = useState<"30d" | "90d" | "180d" | "all">("90d");
  const [history, setHistory] = useState<PriceHistoryResponse | null>(null);
  const [reviewsSummary, setReviewsSummary] = useState<VariantReviewsSummary | null>(null);
  const [researchingReviews, setResearchingReviews] = useState(false);
  const [enrichingSpecs, setEnrichingSpecs] = useState(false);

  const [showAuditDrawer, setShowAuditDrawer] = useState(false);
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
        const firstPriced = res.data.variants.find(
          (v) => v.price_inr !== null && v.price_inr !== undefined,
        );
        setSelectedVariantId(
          matchParam?.id ?? firstPriced?.id ?? res.data.variants[0]?.id ?? "",
        );
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Product not found."))
      .finally(() => setLoading(false));
  }, [slug, initialVariantParam]);

  const loadVariantData = useCallback(async () => {
    if (!selectedVariantId) return;
    setFailedImgUrls([]);
    setOffers([]);
    setComparison(null);
    const [offersRes, cmpRes, histRes, revRes] = await Promise.allSettled([
      listVariantOffers(selectedVariantId, includeStale, true),
      compareVariantOffers(selectedVariantId, {
        budgetCapInr: budgetCapInr.trim() || undefined,
        includeStale,
        trustedIndianOnly: true,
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
      sections.push({ title: "Other attributes", items: extras });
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
      <main id="main-content" className="mx-auto max-w-6xl space-y-5 px-5 py-10">
        <div className="ie-skeleton h-72 rounded-2xl" />
        <div className="grid gap-4 md:grid-cols-2">
          <div className="ie-skeleton h-40 rounded-xl" />
          <div className="ie-skeleton h-40 rounded-xl" />
        </div>
      </main>
    );
  }

  if (error || !product) {
    return (
      <main id="main-content" className="mx-auto max-w-6xl space-y-4 px-5 py-12">
        <div
          role="alert"
          style={{
            backgroundColor: "var(--error-bg)",
            borderColor: "var(--error-border)",
            color: "var(--error-text)",
          }}
          className="rounded-xl border p-4 text-sm"
        >
          {error ?? "Product not found."}
        </div>
        <Link
          href="/discover"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent)] hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Discover
        </Link>
      </main>
    );
  }

  const proReviews = reviewsSummary?.professional_reviews ?? [];
  const benchmarks = reviewsSummary?.benchmarks ?? [];
  const topicSentiments = reviewsSummary?.topic_sentiments ?? [];
  const ownerReviews = reviewsSummary?.reviews ?? [];
  const familyHeroImage =
    product.variants.find((v) => v.primary_image_url && v.id !== activeVariant?.id)?.primary_image_url ?? null;
  const resolvedHeroImg = resolveProductImage({
    primaryUrl: activeVariant?.primary_image_url ?? null,
    familyUrl: familyHeroImage,
    seed: `${product.id}:${activeVariant?.id ?? product.slug}`,
    failedUrls: failedImgUrls,
  });

  const activeProv = activeVariant?.price_provenance ?? null;
  const secondaryIntlRef = activeVariant?.secondary_price_reference as
    | { price_inr?: string | null; native_price?: string | null; native_currency?: string | null; seller_name?: string | null }
    | null
    | undefined;
  const bestOfferPrice =
    activeVariant?.price_inr !== null && activeVariant?.price_inr !== undefined
      ? formatINR(Number(activeVariant.price_inr))
      : activeProv?.price_source_kind === "unavailable"
        ? "Price unavailable"
        : comparison?.winners.cheapest
          ? formatINR(
              Number(
                comparison.winners.cheapest.offer.comparable_total_inr ??
                  comparison.winners.cheapest.offer.base_known_cost_inr,
              ),
            )
          : offers[0]
            ? formatINR(Number(offers[0].comparable_total_inr ?? offers[0].base_known_cost_inr))
            : "Price unavailable";

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-6 px-5 py-7 pb-24">
      {/* Breadcrumb */}
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
        <Link href="/" className="hover:text-[var(--text-primary)]">Home</Link>
        <span className="text-[var(--border-strong)]">/</span>
        <Link href="/discover" className="hover:text-[var(--text-primary)]">Discover</Link>
        <span className="text-[var(--border-strong)]">/</span>
        <Link
          href={`/discover?category=${encodeURIComponent(product.category.slug)}`}
          className="hover:text-[var(--text-primary)]"
        >
          {product.category.name}
        </Link>
      </nav>

      {/* Sticky Section Nav */}
      <nav
        aria-label="Product sections"
        style={{ backgroundColor: "var(--header-bg)" }}
        className="sticky top-14 z-20 -mx-1 flex gap-1 overflow-x-auto rounded-lg border border-[var(--border-subtle)] px-2 py-1.5 backdrop-blur-xl"
      >
        {SECTION_LINKS.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            className="whitespace-nowrap rounded-md px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]"
          >
            {s.label}
          </a>
        ))}
      </nav>

      {/* 1. Apple-Inspired Studio Product Presentation Hero */}
      <FadeIn>
        <section id="overview" className="ie-surface scroll-mt-28 overflow-hidden rounded-2xl">
          <div className="grid gap-0 lg:grid-cols-12">
            {/* Studio Image Stage */}
            <div
              className="relative flex aspect-[16/10] items-center justify-center overflow-hidden border-b border-[var(--border-subtle)] lg:col-span-5 lg:aspect-auto lg:min-h-[300px] lg:border-r lg:border-b-0"
              style={{
                backgroundColor:
                  resolvedHeroImg.tier === "representative_fallback" ? "#0d1117" : "#ffffff",
              }}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={resolvedHeroImg.src}
                alt={`${product.family_name || product.title}${resolvedHeroImg.altSuffix}`}
                onError={() =>
                  setFailedImgUrls((prev) =>
                    prev.includes(resolvedHeroImg.src) ? prev : [...prev, resolvedHeroImg.src],
                  )
                }
                className={
                  resolvedHeroImg.tier === "representative_fallback"
                    ? "h-full w-full object-cover opacity-95"
                    : "max-h-72 max-w-full object-contain p-6 transition-transform duration-500 hover:scale-[1.03]"
                }
              />
              {resolvedHeroImg.badgeLabel && (
                <span className="pointer-events-none absolute right-3 bottom-3 rounded bg-black/70 px-2 py-0.5 font-mono text-[10px] text-white/85 backdrop-blur-sm">
                  {resolvedHeroImg.badgeLabel}
                </span>
              )}
            </div>

            {/* Technical Overview & Primary Actions */}
            <div className="flex flex-col justify-between gap-6 p-6 sm:p-8 lg:col-span-7">
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-widest text-[var(--accent)]">
                    {product.brand?.name ?? "Generic"}
                  </span>
                  <span className="text-[var(--border-strong)]">·</span>
                  <span className="text-xs text-[var(--text-muted)]">{product.category.name}</span>
                  {activeVariant?.is_demo_seed && <DemoDataBanner compact />}
                </div>
                <h1 className="text-2xl font-semibold leading-tight tracking-[-0.025em] text-[var(--text-primary)] sm:text-3xl">
                  {product.family_name || product.title}
                </h1>
                {activeVariant && (
                  <p className="font-mono text-xs text-[var(--text-secondary)]">
                    {activeVariant.variant_label}
                    {activeVariant.model_number ? ` · Model ${activeVariant.model_number}` : ""}
                    {activeVariant.generation_year ? ` · ${activeVariant.generation_year}` : ""}
                  </p>
                )}
                {product.description && (
                  <p className="max-w-2xl text-sm leading-relaxed text-[var(--text-secondary)]">
                    {product.description}
                  </p>
                )}
                <div className="flex flex-wrap gap-2 pt-1">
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
                  <StatusBadge
                    label={`${proReviews.length} pro · ${ownerReviews.length} owner reviews`}
                    tone={proReviews.length + ownerReviews.length > 0 ? "neutral" : "warn"}
                  />
                </div>
              </div>

              {/* Best Known Offer & Actions Bar */}
              <div className="flex flex-wrap items-end justify-between gap-4 border-t border-[var(--border-subtle)] pt-5">
                <div>
                  <div className="text-[10px] font-medium uppercase tracking-widest text-[var(--text-muted)]">
                    Best known offer
                  </div>
                  <div className="tabular-nums mt-0.5 font-mono text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
                    {bestOfferPrice}
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                    {activeProv?.source_tier_label && activeProv.price_source_kind !== "unavailable" ? (
                      <span
                        className="rounded border px-2 py-0.5 font-medium"
                        style={
                          activeProv.is_official_brand
                            ? { backgroundColor: "var(--ok-bg)", color: "var(--ok-text)", borderColor: "var(--ok-border)" }
                            : activeProv.is_trusted_source
                              ? { backgroundColor: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--border-subtle)" }
                              : { backgroundColor: "var(--warn-bg)", color: "var(--warn-text)", borderColor: "var(--warn-border)" }
                        }
                      >
                        {activeProv.source_tier_label}
                      </span>
                    ) : null}
                    {activeProv?.seller_name && (
                      activeProv.source_url?.startsWith("https://") ? (
                        <a
                          href={activeProv.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-0.5 font-medium text-[var(--accent)] hover:underline"
                        >
                          {activeProv.seller_name}
                          <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="text-[var(--text-secondary)]">{activeProv.seller_name}</span>
                      )
                    )}
                    {activeProv?.is_multi_source_verified && (activeProv.verified_source_count ?? 0) >= 2 && (
                      <span
                        className="rounded border px-2 py-0.5 font-medium"
                        style={{ backgroundColor: "var(--ok-bg)", color: "var(--ok-text)", borderColor: "var(--ok-border)" }}
                      >
                        Cross-verified across {activeProv.verified_source_count} trusted sources
                      </span>
                    )}
                    {!activeProv?.seller_name && (
                      comparison?.winners.cheapest ? (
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
                      )
                    )}
                  </div>
                  {secondaryIntlRef?.price_inr && (
                    <p className="mt-1 text-[10px] text-[var(--text-muted)]">
                      Intl. reference: {formatINR(Number(secondaryIntlRef.price_inr))}
                      {secondaryIntlRef.native_price && secondaryIntlRef.native_currency
                        ? ` (${secondaryIntlRef.native_price} ${secondaryIntlRef.native_currency})`
                        : ""}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={enrichingSpecs || !selectedVariantId}
                    onClick={handleEnrichSpecs}
                    className="ie-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium disabled:opacity-50"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                    {enrichingSpecs ? "Enriching…" : "Enrich specs"}
                  </button>
                  <button
                    type="button"
                    onClick={handleResearchReviews}
                    disabled={researchingReviews}
                    className="ie-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${researchingReviews ? "animate-spin" : ""}`}
                      aria-hidden="true"
                    />
                    {researchingReviews ? "Researching…" : "Research live reviews"}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </section>
      </FadeIn>

      {/* 2. Exact Configuration Switcher */}
      <section id="configuration" className="ie-surface scroll-mt-28 space-y-4 rounded-xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
              Configurations ({product.variants.length})
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Generations, model numbers, GPUs, RAM, and storage are kept strictly separate so prices and reviews never mix.
            </p>
          </div>
          {product.variants.length > 1 && (
            <Link
              href={`/compare?ids=${encodeURIComponent(product.variants.slice(0, 4).map((v) => v.id).join(","))}`}
              className="ie-btn-secondary inline-flex items-center gap-1 rounded-lg px-3.5 py-1.5 text-xs font-medium"
            >
              Compare family configs
              <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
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
                className={`rounded-lg border p-3.5 text-left transition-all duration-150 ${
                  active
                    ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  {v.generation_year && (
                    <span className="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[var(--accent)]">
                      {v.generation_year}
                    </span>
                  )}
                  <span className="text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                    {v.is_demo_seed ? "Starter" : "Discovered"}
                  </span>
                  {v.identity_status === "uncertain" && (
                    <span
                      className="rounded px-1.5 py-0.5 text-[10px]"
                      style={{ backgroundColor: "var(--warn-bg)", color: "var(--warn-text)" }}
                    >
                      Uncertain ID
                    </span>
                  )}
                </div>
                <div
                  className={`mt-1.5 text-xs font-medium ${
                    active ? "text-[var(--accent)]" : "text-[var(--text-primary)]"
                  }`}
                >
                  {v.variant_label}
                </div>
                <div className="mt-1 flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-[var(--text-muted)]">
                  <span>Model: {v.model_number ?? "Unspecified"} · {v.region_code}</span>
                  <span className={v.price_inr ? "font-semibold text-[var(--text-primary)]" : ""}>
                    {v.price_inr ? formatINR(Number(v.price_inr)) : "Price unavailable"}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      <PricingDisclosureNote demo={activeVariant?.is_demo_seed ?? product.is_demo_seed} />

      {actionMsg && (
        <div
          style={{
            backgroundColor: "var(--ok-bg)",
            borderColor: "var(--ok-border)",
            color: "var(--ok-text)",
          }}
          className="rounded-xl border px-4 py-2.5 text-xs"
        >
          {actionMsg}
        </div>
      )}
      {actionErr && (
        <div
          role="alert"
          style={{
            backgroundColor: "var(--error-bg)",
            borderColor: "var(--error-border)",
            color: "var(--error-text)",
          }}
          className="rounded-xl border px-4 py-2.5 text-xs"
        >
          {actionErr}
        </div>
      )}

      {/* Logged-in tracking controls */}
      {user && activeVariant && (
        <section className="ie-surface grid gap-3 rounded-xl p-4 sm:grid-cols-3">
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
              <button type="submit" className="ie-btn-primary rounded-lg px-3 py-1.5 text-xs">
                Submit report
              </button>
            </form>
          )}
        </section>
      )}

      {/* 3. Complete Specifications */}
      <section id="specifications" className="ie-surface scroll-mt-28 space-y-5 rounded-xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
              Complete specifications
            </h2>
            <p className="tabular-nums text-xs text-[var(--text-muted)]">
              {groupedSpecs.verifiedCount} verified / {groupedSpecs.all.length} captured attribute(s)
            </p>
          </div>
        </div>
        {groupedSpecs.all.length === 0 ? (
          <UnverifiedSpecEmptyState topic="Detailed hardware" />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {groupedSpecs.sections.map((sec) => (
              <div
                key={sec.title}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-4"
              >
                <h3 className="mb-2.5 text-[11px] font-semibold uppercase tracking-widest text-[var(--accent)]">
                  {sec.title}
                </h3>
                <dl className="divide-y divide-[var(--border-subtle)] text-xs">
                  {sec.items.map((s) => (
                    <div key={s.attr_key} className="flex items-start justify-between gap-3 py-2">
                      <dt className="font-mono text-[11px] text-[var(--text-muted)]">
                        {s.attr_key.replace(/_/g, " ")}
                      </dt>
                      <dd className="flex flex-wrap items-center justify-end gap-2 text-right font-medium text-[var(--text-primary)]">
                        <span>{formatSpecValue(s)}</span>
                        {!s.is_verified && <StatusBadge label="Unverified" tone="warn" />}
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
      <section id="display-performance" className="ie-surface scroll-mt-28 space-y-4 rounded-xl p-6">
        <div className="space-y-1">
          <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
            Display &amp; performance benchmarks
          </h2>
          <p className="text-xs text-[var(--text-secondary)]">
            Independently measured lab results are separated explicitly from manufacturer-published specifications.
          </p>
        </div>
        {benchmarks.length === 0 ? (
          <UnverifiedSpecEmptyState topic="Independent lab benchmark" />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {benchmarks.map((bm) => (
              <div
                key={bm.id}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-4 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-semibold uppercase tracking-widest text-[var(--accent)]">
                    {bm.category}
                  </span>
                  <span className="text-[10px] text-[var(--text-muted)]">
                    {bm.is_independently_measured ? "Independently measured" : "Published spec"}
                  </span>
                </div>
                <div className="mt-1.5 font-medium text-[var(--text-primary)]">{bm.metric_name}</div>
                <div
                  className="tabular-nums mt-1 font-mono text-xl font-semibold"
                  style={{ color: bm.is_independently_measured ? "var(--ok-text)" : "var(--text-primary)" }}
                >
                  {bm.value_numeric !== null ? Number(bm.value_numeric) : bm.value_text ?? "—"}
                  {bm.unit ? (
                    <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">{bm.unit}</span>
                  ) : null}
                </div>
                {bm.test_methodology && (
                  <p className="mt-1.5 text-[11px] leading-snug text-[var(--text-muted)]">
                    {bm.test_methodology}
                  </p>
                )}
                <a
                  href={bm.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-2 inline-flex items-center gap-1 text-[11px] text-[var(--accent)] hover:underline"
                >
                  {bm.source_name}
                  <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                </a>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 5. Gaming & Programming Suitability */}
      <section id="suitability" className="grid gap-4 scroll-mt-28 md:grid-cols-2">
        <div className="ie-surface space-y-2 rounded-xl p-5">
          <h2 className="text-sm font-semibold tracking-tight text-[var(--text-primary)]">
            Gaming suitability
          </h2>
          <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {groupedSpecs.all.some((s) => s.attr_key === "gpu")
              ? `Equipped GPU evidence: ${formatSpecValue(groupedSpecs.all.find((s) => s.attr_key === "gpu")!)}. Check TGP, VRAM, and cooling benchmarks above before heavy AAA workloads.`
              : "Dedicated GPU and cooling specifications are not yet verified for this configuration."}
          </p>
        </div>
        <div className="ie-surface space-y-2 rounded-xl p-5">
          <h2 className="text-sm font-semibold tracking-tight text-[var(--text-primary)]">
            Programming suitability
          </h2>
          <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {groupedSpecs.all.some((s) => s.attr_key === "ram_gb")
              ? `Memory evidence: ${formatSpecValue(groupedSpecs.all.find((s) => s.attr_key === "ram_gb")!)}. Consider CPU core count, display sharpness, and owner keyboard/Linux feedback below.`
              : "RAM, CPU, and keyboard specifications are not yet verified for this configuration."}
          </p>
        </div>
      </section>

      {/* 6. Professional Reviews */}
      <section id="pro-reviews" className="ie-surface scroll-mt-28 space-y-4 rounded-xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
              Professional reviews ({proReviews.length})
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Independent hardware publications and technical video reviewers.
            </p>
          </div>
        </div>

        {proReviews.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-4 text-xs text-[var(--text-muted)]">
            No professional reviews stored yet for this configuration. Use{" "}
            <strong className="text-[var(--text-secondary)]">Research live reviews</strong> above to
            check authorized publications and reviewer feeds.
          </div>
        ) : (
          <div className="space-y-3">
            {proReviews.map((pr) => (
              <article
                key={pr.id}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-4 text-xs"
              >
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
                    <span
                      style={{ backgroundColor: "var(--ok-bg)", color: "var(--ok-text)" }}
                      className="tabular-nums rounded-md px-2.5 py-0.5 font-mono font-semibold"
                    >
                      {Number(pr.score_value)} / {Number(pr.score_scale ?? 100)}
                    </span>
                  )}
                </div>
                <h3 className="mt-2 text-sm font-medium text-[var(--text-primary)]">{pr.headline}</h3>
                {pr.summary && (
                  <p className="mt-1 leading-relaxed text-[var(--text-secondary)]">{pr.summary}</p>
                )}
                {(pr.pros.length > 0 || pr.cons.length > 0) && (
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    {pr.pros.length > 0 && (
                      <ul className="space-y-1 text-[11px]" style={{ color: "var(--ok-text)" }}>
                        {pr.pros.map((p, i) => <li key={i}>+ {p}</li>)}
                      </ul>
                    )}
                    {pr.cons.length > 0 && (
                      <ul className="space-y-1 text-[11px]" style={{ color: "var(--warn-text)" }}>
                        {pr.cons.map((c, i) => <li key={i}>− {c}</li>)}
                      </ul>
                    )}
                  </div>
                )}
                <a
                  href={pr.review_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-2.5 inline-flex items-center gap-1 font-medium text-[var(--accent)] hover:underline"
                >
                  Read original review
                  <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                </a>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* 7. Owner Reviews & Verified Student Experiences */}
      <section id="owner-reviews" className="ie-surface scroll-mt-28 space-y-4 rounded-xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
                Owner reviews ({ownerReviews.length}) &amp; student reports ({reviewsSummary?.student_experience_count ?? 0})
              </h2>
              {reviewsSummary?.genuine_only_enforced !== false && (
                <StatusBadge label="Genuine reviews only" tone="ok" />
              )}
              {(reviewsSummary?.commercialized_filtered_count ?? 0) > 0 && (
                <StatusBadge
                  label={`${reviewsSummary?.commercialized_filtered_count} commercialized filtered`}
                  tone="warn"
                />
              )}
            </div>
            <p className="text-xs text-[var(--text-secondary)]">
              Deduplicated genuine independent owner discussions and verified student durability reports. Commercialized, sponsored, and affiliate reviews are excluded.
            </p>
          </div>
          {user && (
            <button
              type="button"
              onClick={() => setShowExpForm((s) => !s)}
              className="ie-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium"
            >
              {showExpForm ? "Cancel" : "Share student experience"}
            </button>
          )}
        </div>

        <ExpandableSection isOpen={showExpForm && Boolean(user && activeVariant)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!activeVariant) return;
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
            <button type="submit" className="ie-btn-primary rounded-lg px-3 py-1.5 text-xs">
              Submit experience
            </button>
          </form>
        </ExpandableSection>

        {ownerReviews.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3.5 text-xs text-[var(--text-muted)]">
            Owner reviews are not yet researched for this configuration. Run{" "}
            <strong className="text-[var(--text-secondary)]">Research live reviews</strong> above to
            collect public discussions.
          </div>
        ) : (
          <div className="space-y-2.5">
            {ownerReviews.slice(0, 12).map((rv) => (
              <article
                key={rv.id}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-4 text-xs"
              >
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
                    <a
                      href={rv.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-[11px] text-[var(--accent)] hover:underline"
                    >
                      Source
                      <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                    </a>
                  )}
                </div>
                {rv.title && (
                  <div className="mt-2 font-medium text-[var(--text-primary)]">{rv.title}</div>
                )}
                <p className="mt-1 leading-relaxed text-[var(--text-secondary)]">{rv.body}</p>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* 8. Review Trust Analysis & 12-Topic Sentiment */}
      <section id="review-trust" className="ie-surface scroll-mt-28 space-y-5 rounded-xl p-6">
        <div className="space-y-1">
          <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
            Review trust analysis &amp; topic sentiment
          </h2>
          <p className="text-xs text-[var(--text-secondary)]">
            {reviewsSummary?.trust_notice ??
              "Deduplicated counts, LightGBM + TreeSHAP authenticity distribution, and topic-wise sentiment."}
          </p>
        </div>

        {reviewsSummary && (
          <div className="flex flex-wrap gap-2 text-xs">
            {reviewsSummary.genuine_only_enforced !== false && (
              <StatusBadge label="Genuine reviews only" tone="ok" />
            )}
            {(reviewsSummary.commercialized_filtered_count ?? 0) > 0 && (
              <StatusBadge
                label={`Commercialized filtered: ${reviewsSummary.commercialized_filtered_count}`}
                tone="warn"
              />
            )}
            {(reviewsSummary.suspicious_filtered_count ?? 0) > 0 && (
              <StatusBadge
                label={`Suspicious excluded: ${reviewsSummary.suspicious_filtered_count}`}
                tone="warn"
              />
            )}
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

        {topicSentiments.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {topicSentiments.map((ts) => {
              const total = Math.max(1, ts.positive_count + ts.negative_count + ts.mixed_count);
              const posPct = Math.round((ts.positive_count / total) * 100);
              const negPct = Math.round((ts.negative_count / total) * 100);
              return (
                <div
                  key={ts.topic}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-3.5 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium capitalize text-[var(--text-primary)]">
                      {ts.topic.replace(/_/g, " ")}
                    </span>
                    <span className="tabular-nums font-mono text-[10px] text-[var(--text-muted)]">
                      +{ts.positive_count} / −{ts.negative_count} / ~{ts.mixed_count}
                    </span>
                  </div>
                  <div className="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
                    <div style={{ width: `${posPct}%`, backgroundColor: "var(--ok-text)" }} />
                    <div style={{ width: `${negPct}%`, backgroundColor: "var(--error-text)" }} />
                  </div>
                  {ts.recurring_complaints[0] && (
                    <p className="mt-2 text-[11px] leading-snug" style={{ color: "var(--warn-text)" }}>
                      Watch: {ts.recurring_complaints[0].slice(0, 95)}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Collapsible Paste-to-Audit Checker */}
        <div className="border-t border-[var(--border-subtle)] pt-4">
          <button
            type="button"
            aria-expanded={showAuditDrawer}
            onClick={() => setShowAuditDrawer((v) => !v)}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            Paste-to-audit review checker (commercialized / sponsored + LightGBM)
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform duration-200 ${showAuditDrawer ? "rotate-180" : ""}`}
              aria-hidden="true"
            />
          </button>
          <ExpandableSection isOpen={showAuditDrawer}>
            <div className="mt-3 space-y-3">
              <div className="flex flex-col gap-2 sm:flex-row">
                <textarea
                  rows={2}
                  value={auditBody}
                  onChange={(e) => setAuditBody(e.target.value)}
                  placeholder="Paste any review to check sponsored, affiliate, incentivized, or authenticity signals…"
                  className="ie-input flex-1 rounded-lg px-3 py-2 text-xs"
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
                  className="ie-btn-primary rounded-lg px-4 py-2 text-xs"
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
                    {auditResult.is_commercialized && (
                      <StatusBadge
                        label={`Commercialized · ${(auditResult.commercialized_category ?? "flagged").replace(/_/g, " ")}`}
                        tone="error"
                      />
                    )}
                    <span className="font-mono text-[11px] text-[var(--text-muted)]">
                      Confidence: {auditResult.confidence} · {auditResult.model_version}
                    </span>
                  </div>
                  {auditResult.is_commercialized && (auditResult.commercialized_signals?.length ?? 0) > 0 && (
                    <p className="text-[11px] font-medium" style={{ color: "var(--error-text)" }}>
                      Detected commercial signals: {auditResult.commercialized_signals!.join(", ")}
                    </p>
                  )}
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
          </ExpandableSection>
        </div>
      </section>

      {/* 9. Seller Offers & Pricing */}
      {activeVariant && (
        <section id="seller-offers" className="ie-surface scroll-mt-28 space-y-4 rounded-xl p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
                Seller offers &amp; pricing ({offers.length})
              </h2>
              {offers.length > 0 && (() => {
                const isIntl = (o: OfferDTO) =>
                  o.seller.domain === "www.notebookcheck.net" ||
                  o.seller.name.toLowerCase().includes("notebookcheck") ||
                  (o.native_currency !== null && o.native_currency.toUpperCase() !== "INR");
                const indianIn = offers.filter((o) => !isIntl(o) && (o.availability === "in_stock" || o.availability === "limited_stock")).length;
                const indianOos = offers.filter((o) => !isIntl(o) && o.availability === "out_of_stock").length;
                const intlRef = offers.filter(isIntl).length;
                const parts: string[] = [];
                if (indianIn > 0) parts.push(`${indianIn} in-stock Indian`);
                if (indianOos > 0) parts.push(`${indianOos} out-of-stock Indian`);
                if (intlRef > 0) parts.push(`${intlRef} converted intl. ref.`);
                return parts.length > 0 ? (
                  <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">{parts.join(" · ")}</p>
                ) : null;
              })()}
            </div>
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
              const rawReason = comparison?.ineligible_reasons[key];
              const reasonMap: Record<string, string> = {
                no_eligible_new_offers: "No in-stock Indian retail offers available for comparison.",
                no_confirmed_shipping_offers: "Shipping cost unconfirmed — cannot verify lowest delivered total.",
                insufficient_reliability_evidence: "Seller reliability data unavailable — cannot rank reliability.",
                budget_not_provided: "Enter a budget cap above to highlight the best option within budget.",
                no_offers_within_budget: "No eligible in-stock offer falls within your budget cap.",
                no_confirmed_budget_offers: "No offer with confirmed shipping falls within your budget cap.",
              };
              const reason = rawReason ? (reasonMap[rawReason] ?? rawReason.replace(/_/g, " ")) : null;
              return (
                <div
                  key={key}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/60 p-3.5 text-xs"
                >
                  <div className="text-[10px] font-semibold uppercase tracking-widest text-[var(--accent)]">
                    {title}
                  </div>
                  {w ? (
                    <div className="mt-2 space-y-1.5">
                      <div className="font-medium text-[var(--text-primary)]">{w.offer.seller.name}</div>
                      <div className="tabular-nums font-mono text-base font-semibold text-[var(--text-primary)]">
                        {formatINR(Number(w.offer.comparable_total_inr ?? w.offer.base_known_cost_inr))}
                      </div>
                      <PriceFreshnessBadge priceState={w.offer.price_state} freshnessTier={w.offer.freshness_tier} />
                      <a
                        href={w.offer.seller_url}
                        target="_blank"
                        rel="noopener noreferrer nofollow sponsored"
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent)] hover:underline"
                      >
                        View offer
                        <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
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
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {offers.map((offer) => {
                    const isIntlRef =
                      offer.seller.domain === "www.notebookcheck.net" ||
                      offer.seller.name.toLowerCase().includes("notebookcheck") ||
                      (offer.native_currency !== null && offer.native_currency.toUpperCase() !== "INR");
                    return (
                      <tr key={offer.id} className="hover:bg-[var(--bg-elevated)]/40">
                        <td className="py-2.5 pr-4">
                          <div className="font-medium text-[var(--text-primary)]">{offer.seller.name}</div>
                          {isIntlRef && (
                            <div className="mt-0.5 text-[10px] text-[var(--text-muted)]">
                              Converted international reference — not a guaranteed Indian retail price
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 pr-4 capitalize text-[var(--text-secondary)]">{offer.item_condition}</td>
                        <td className="tabular-nums py-2.5 pr-4 font-mono text-[var(--text-primary)]">
                          <div>{formatINR(Number(offer.comparable_total_inr ?? offer.base_known_cost_inr))}</div>
                          {isIntlRef && offer.native_price && offer.native_currency && (
                            <div className="mt-0.5 text-[10px] font-normal text-[var(--text-muted)]">
                              Orig: {Number(offer.native_price).toLocaleString()} {offer.native_currency}
                              {offer.fx_snapshot
                                ? ` @ ${Number(offer.fx_snapshot.rate).toFixed(4)} (${offer.fx_snapshot.source_name}, ${offer.fx_snapshot.observed_at.slice(0, 10)})`
                                : ""}
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 pr-4 text-[var(--text-secondary)]">
                          {offer.shipping_unknown ? "Shipping unknown" : offer.shipping_charge_inr ? `Ship ${formatINR(Number(offer.shipping_charge_inr))}` : "Free"} · Tax {offer.tax_status}
                        </td>
                        <td className="py-2.5 pr-4">
                          <PriceFreshnessBadge
                            priceState={isIntlRef ? "converted_international_reference" : offer.price_state}
                            freshnessTier={offer.freshness_tier}
                          />
                        </td>
                        <td className="py-2.5">
                          <a
                            href={offer.seller_url}
                            target="_blank"
                            rel="noopener noreferrer nofollow sponsored"
                            className="inline-flex items-center gap-0.5 font-medium text-[var(--accent)] hover:underline"
                          >
                            {isIntlRef ? "Source" : "Open"}
                            <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                          </a>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* 10. Price History */}
      {activeVariant && (
        <section id="price-history" className="ie-surface scroll-mt-28 space-y-3 rounded-xl p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
              Price history
            </h2>
            <div className="flex gap-1">
              {(["30d", "90d", "180d", "all"] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setHistoryRange(r)}
                  className={`rounded-md px-2.5 py-1 font-mono text-[11px] transition-colors ${
                    historyRange === r
                      ? "bg-[var(--btn-primary-bg)] font-medium text-[var(--btn-primary-ink)]"
                      : "border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]"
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
        </section>
      )}

      {/* 11. Compatibility */}
      <section
        id="compatibility"
        className="ie-surface scroll-mt-28 flex flex-wrap items-center justify-between gap-4 rounded-xl p-6"
      >
        <div>
          <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
            Software compatibility
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
            Evaluate hardware against CAD, ML/AI, coding, and lab software profiles using the deterministic solver.
          </p>
        </div>
        <Link
          href="/compatibility"
          className="ie-btn-secondary inline-flex items-center gap-1 rounded-lg px-4 py-2 text-xs font-medium"
        >
          Open compatibility checker
          <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
        </Link>
      </section>

      {/* 12. Evidence & Student Ecosystem */}
      {activeVariant && (
        <section id="evidence" className="ie-surface scroll-mt-28 space-y-4 rounded-xl p-6">
          <div className="space-y-1">
            <h2 className="text-base font-semibold tracking-tight text-[var(--text-primary)]">
              Evidence, sources &amp; student ecosystem
            </h2>
            <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
              SKU fingerprint{" "}
              <code className="font-mono text-[var(--text-primary)]">
                {activeVariant.sku_fingerprint.slice(0, 16)}
              </code>{" "}
              · Identity status:{" "}
              <strong className="font-medium text-[var(--text-primary)]">
                {activeVariant.identity_status ?? "verified"}
              </strong>
              . Commercial marketplace APIs remain explicitly disabled until approved credentials are configured.
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <Link href={`/marketplace/create?variantId=${encodeURIComponent(activeVariant.id)}`} className="ie-btn-primary rounded-lg px-3.5 py-2">
              Sell yours used
            </Link>
            <Link href={`/groups/create?variantId=${encodeURIComponent(activeVariant.id)}`} className="ie-btn-secondary rounded-lg px-3.5 py-2 font-medium">
              Start group buy
            </Link>
            <Link href="/marketplace" className="ie-btn-secondary rounded-lg px-3.5 py-2">Browse marketplace</Link>
            <Link href="/rentals" className="ie-btn-secondary rounded-lg px-3.5 py-2">Browse rentals</Link>
            <Link href="/labs" className="ie-btn-secondary rounded-lg px-3.5 py-2">Check lab availability</Link>
          </div>
        </section>
      )}
    </main>
  );
}
