"use client";

import React, { useCallback, useEffect, useState } from "react";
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
      <main className="mx-auto max-w-6xl px-6 py-10">
        <div className="h-48 animate-pulse rounded-xl border border-[#232b3b] bg-[#121721]" />
      </main>
    );
  }

  if (error || !product) {
    return (
      <main className="mx-auto max-w-6xl space-y-4 px-6 py-10">
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200">
          {error ?? "Product not found."}
        </div>
        <Link href="/discover" className="text-xs text-[#38bdf8] hover:underline">
          ← Back to Product Discovery
        </Link>
      </main>
    );
  }

  const activeVariant =
    product.variants.find((v) => v.id === selectedVariantId) ?? product.variants[0] ?? null;

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-center gap-2 text-xs text-[#98a4b8]">
        <Link href="/discover" className="text-[#38bdf8] hover:underline">
          Discover
        </Link>
        <span>/</span>
        <span>{product.category.name}</span>
      </div>

      <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge label={product.brand?.name ?? "Generic"} tone="neutral" />
          <StatusBadge label={product.category.name} tone="neutral" />
          {product.is_demo_seed && <DemoDataBanner compact />}
        </div>
        <h1 className="text-2xl font-semibold text-[#e6ecf5]">{product.title}</h1>
        {product.description && <p className="text-sm text-[#98a4b8]">{product.description}</p>}

        {product.variants.length > 0 && (
          <div className="pt-2">
            <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[#98a4b8]">
              Select exact variant
            </p>
            <div className="flex flex-wrap gap-2">
              {product.variants.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  onClick={() => setSelectedVariantId(v.id)}
                  className={`rounded-lg border px-3 py-1.5 text-xs transition-colors ${
                    v.id === activeVariant?.id
                      ? "border-[#38bdf8] bg-[#171d2a] text-[#38bdf8]"
                      : "border-[#232b3b] bg-[#0b0e14] text-[#98a4b8] hover:text-[#e6ecf5]"
                  }`}
                >
                  {v.variant_label}
                </button>
              ))}
            </div>
          </div>
        )}

        {activeVariant && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-4 border-t border-[#232b3b] pt-3 font-mono text-[11px] text-[#98a4b8]">
            <div className="flex flex-wrap gap-4">
              <span>Model: {activeVariant.model_number ?? "Unspecified"}</span>
              <span>MPN/ISBN: {activeVariant.mpn_or_isbn ?? "Unspecified"}</span>
              <span>Region: {activeVariant.region_code}</span>
              <span>Fingerprint: {activeVariant.sku_fingerprint.slice(0, 12)}</span>
            </div>
            <Link
              href={`/compare?ids=${encodeURIComponent(activeVariant.id)}`}
              className="font-sans text-xs font-medium text-[#38bdf8] hover:underline"
            >
              Compare variant →
            </Link>
          </div>
        )}
      </section>

      <PricingDisclosureNote demo={product.is_demo_seed} />

      {actionMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
          {actionMsg}
        </div>
      )}
      {actionErr && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
          {actionErr}
        </div>
      )}

      {user && activeVariant && (
        <section className="grid gap-3 rounded-xl border border-[#232b3b] bg-[#121721] p-4 sm:grid-cols-3">
          <div className="flex flex-col gap-2">
            <label className="text-[11px] font-medium text-[#98a4b8]">
              Watchlist target budget (optional INR)
            </label>
            <div className="flex gap-2">
              <input
                type="number"
                min="1"
                value={watchTarget}
                onChange={(e) => setWatchTarget(e.target.value)}
                placeholder="e.g., 65000"
                className="w-full rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <button
                type="button"
                onClick={handleWatchlist}
                className="whitespace-nowrap rounded-md bg-[#38bdf8] px-3 py-1.5 text-xs font-semibold text-[#0b0e14]"
              >
                Watch
              </button>
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <label className="text-[11px] font-medium text-[#98a4b8]">
              Price alert target (INR)
            </label>
            <div className="flex gap-2">
              <input
                type="number"
                min="1"
                value={alertTarget}
                onChange={(e) => setAlertTarget(e.target.value)}
                placeholder="e.g., 60000"
                className="w-full rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <button
                type="button"
                onClick={handleCreateAlert}
                className="whitespace-nowrap rounded-md border border-[#38bdf8]/50 bg-[#171d2a] px-3 py-1.5 text-xs font-medium text-[#38bdf8]"
              >
                Alert
              </button>
            </div>
          </div>

          <div className="flex items-end justify-end">
            <button
              type="button"
              onClick={() => setShowReportForm((s) => !s)}
              className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-3 py-1.5 text-xs text-[#e6ecf5] hover:border-[#38bdf8]/60"
            >
              {showReportForm ? "Cancel report" : "Report observed price"}
            </button>
          </div>

          {showReportForm && (
            <form
              onSubmit={handleCommunityReport}
              className="grid gap-3 border-t border-[#232b3b] pt-3 sm:col-span-3 sm:grid-cols-5"
            >
              <input
                required
                minLength={2}
                value={reportSeller}
                onChange={(e) => setReportSeller(e.target.value)}
                placeholder="Seller name"
                className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <input
                required
                type="url"
                value={reportUrl}
                onChange={(e) => setReportUrl(e.target.value)}
                placeholder="https://seller.example/item"
                className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <input
                required
                type="number"
                min="1"
                step="0.01"
                value={reportPrice}
                onChange={(e) => setReportPrice(e.target.value)}
                placeholder="Observed INR"
                className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <select
                value={reportTax}
                onChange={(e) => setReportTax(e.target.value as typeof reportTax)}
                className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              >
                <option value="unknown">Tax unknown</option>
                <option value="included">Tax included</option>
                <option value="excluded">Tax excluded</option>
              </select>
              <button
                type="submit"
                className="rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#0b0e14]"
              >
                Submit report
              </button>
            </form>
          )}
        </section>
      )}

      {activeVariant && (
        <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-[#e6ecf5]">4-Winner Offer Comparison</h2>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <input
                type="number"
                min="1"
                value={budgetCapInr}
                onChange={(e) => setBudgetCapInr(e.target.value)}
                placeholder="Budget cap (INR)"
                className="w-36 rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1 text-xs text-[#e6ecf5]"
              />
              <label className="inline-flex items-center gap-1.5 text-[#98a4b8]">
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
                  className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3.5 text-xs"
                >
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-[#38bdf8]">
                    {title}
                  </div>
                  {w ? (
                    <div className="mt-2 space-y-1.5">
                      <div className="font-semibold text-[#e6ecf5]">{w.offer.seller.name}</div>
                      <div className="font-mono text-base font-semibold text-emerald-300">
                        {formatINR(Number(w.offer.comparable_total_inr ?? w.offer.base_known_cost_inr))}
                      </div>
                      <PriceFreshnessBadge
                        priceState={w.offer.price_state}
                        freshnessTier={w.offer.freshness_tier}
                      />
                      <p className="text-[11px] text-[#98a4b8]">{w.explanation.summary}</p>
                      <a
                        href={w.offer.seller_url}
                        target="_blank"
                        rel="noopener noreferrer nofollow sponsored"
                        className="inline-block text-[11px] text-[#38bdf8] hover:underline"
                      >
                        View offer →
                      </a>
                    </div>
                  ) : (
                    <p className="mt-2 text-[11px] text-[#98a4b8]">
                      {reason ?? "No eligible verified offer currently available."}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      {activeVariant && (
        <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5">
          <h2 className="text-base font-semibold text-[#e6ecf5]">
            Seller Offers ({offers.length})
          </h2>
          {offers.length === 0 ? (
            <p className="text-xs text-[#98a4b8]">
              No active verified offers are currently stored for this exact variant. InsightEd
              keeps verified products discoverable even when live pricing is unavailable.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[#232b3b] text-[10px] uppercase tracking-wider text-[#98a4b8]">
                  <tr>
                    <th className="py-2 pr-4">Seller</th>
                    <th className="py-2 pr-4">Condition</th>
                    <th className="py-2 pr-4">Total / Base</th>
                    <th className="py-2 pr-4">Shipping / Tax</th>
                    <th className="py-2 pr-4">Freshness</th>
                    <th className="py-2">Link</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#232b3b]/60">
                  {offers.map((offer) => (
                    <tr key={offer.id}>
                      <td className="py-2.5 pr-4 font-medium text-[#e6ecf5]">
                        {offer.seller.name}
                      </td>
                      <td className="py-2.5 pr-4 capitalize text-[#98a4b8]">
                        {offer.item_condition}
                      </td>
                      <td className="py-2.5 pr-4 font-mono text-[#e6ecf5]">
                        {formatINR(Number(offer.comparable_total_inr ?? offer.base_known_cost_inr))}
                      </td>
                      <td className="py-2.5 pr-4 text-[#98a4b8]">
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
                          className="text-[#38bdf8] hover:underline"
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
        </section>
      )}

      {activeVariant && (
        <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-[#e6ecf5]">Price History</h2>
            <div className="flex gap-1">
              {(["30d", "90d", "180d", "all"] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setHistoryRange(r)}
                  className={`rounded-md px-2.5 py-1 font-mono text-[11px] ${
                    historyRange === r
                      ? "bg-[#38bdf8] font-semibold text-[#0b0e14]"
                      : "border border-[#232b3b] bg-[#0b0e14] text-[#98a4b8]"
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
            <p className="text-xs text-[#98a4b8]">Loading verified price history…</p>
          )}
        </section>
      )}

      {activeVariant && activeVariant.specifications.length > 0 && (
        <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-5">
          <h2 className="text-base font-semibold text-[#e6ecf5]">Specifications</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#232b3b] text-[10px] uppercase tracking-wider text-[#98a4b8]">
                <tr>
                  <th className="py-2 pr-4">Attribute</th>
                  <th className="py-2 pr-4">Value</th>
                  <th className="py-2">Verification</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232b3b]/60">
                {activeVariant.specifications.map((s) => (
                  <tr key={s.attr_key}>
                    <td className="py-2 pr-4 font-mono text-[#98a4b8]">{s.attr_key}</td>
                    <td className="py-2 pr-4 text-[#e6ecf5]">
                      {s.value_text ??
                        (s.value_numeric !== null
                          ? `${s.value_numeric}${s.unit ? ` ${s.unit}` : ""}`
                          : s.value_bool !== null
                            ? s.value_bool
                              ? "Yes"
                              : "No"
                            : "—")}
                    </td>
                    <td className="py-2">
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
        </section>
      )}

      {activeVariant && (
        <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-[#e6ecf5]">
                Reviews, Durability &amp; Authenticity Audit
              </h2>
              <p className="text-xs text-[#98a4b8]">
                {reviewsSummary?.trust_notice ??
                  "Verified student experiences and transparent review-text checks."}
              </p>
            </div>
            {user && (
              <button
                type="button"
                onClick={() => setShowExpForm((s) => !s)}
                className="rounded-md border border-[#38bdf8]/50 bg-[#171d2a] px-3 py-1.5 text-xs font-medium text-[#38bdf8]"
              >
                {showExpForm ? "Cancel" : "Share student experience"}
              </button>
            )}
          </div>

          {reviewsSummary && (
            <div className="flex flex-wrap gap-3 text-xs text-[#98a4b8]">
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
              className="grid gap-3 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-4 sm:grid-cols-3"
            >
              <input
                type="number"
                min="0"
                max="120"
                required
                value={expMonths}
                onChange={(e) => setExpMonths(e.target.value)}
                placeholder="Months owned"
                className="rounded-md border border-[#232b3b] bg-[#121721] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <input
                required
                minLength={2}
                value={expCondition}
                onChange={(e) => setExpCondition(e.target.value)}
                placeholder="Condition now"
                className="rounded-md border border-[#232b3b] bg-[#121721] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              />
              <select
                value={expEndorse}
                onChange={(e) => setExpEndorse(e.target.value as typeof expEndorse)}
                className="rounded-md border border-[#232b3b] bg-[#121721] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
              >
                <option value="recommended">Recommended</option>
                <option value="conditional">Conditional</option>
                <option value="avoid">Avoid</option>
              </select>
              <input
                value={expPros}
                onChange={(e) => setExpPros(e.target.value)}
                placeholder="Pros (optional)"
                className="rounded-md border border-[#232b3b] bg-[#121721] px-2.5 py-1.5 text-xs text-[#e6ecf5] sm:col-span-1"
              />
              <input
                value={expCons}
                onChange={(e) => setExpCons(e.target.value)}
                placeholder="Cons / tradeoffs (optional)"
                className="rounded-md border border-[#232b3b] bg-[#121721] px-2.5 py-1.5 text-xs text-[#e6ecf5] sm:col-span-1"
              />
              <button
                type="submit"
                className="rounded-md bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-[#0b0e14]"
              >
                Submit experience
              </button>
            </form>
          )}

          <div className="space-y-2 border-t border-[#232b3b] pt-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#98a4b8]">
              Paste-to-Audit Review Checker (Heuristic Advisory)
            </h3>
            <div className="flex flex-col gap-2 sm:flex-row">
              <textarea
                rows={2}
                value={auditBody}
                onChange={(e) => setAuditBody(e.target.value)}
                placeholder="Paste any external review text to check for technical specificity vs hype phrasing…"
                className="flex-1 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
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
                className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14]"
              >
                Audit text
              </button>
            </div>
            {auditResult && (
              <div className="space-y-2 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs">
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
                  <span className="font-mono text-[11px] text-[#98a4b8]">
                    Confidence: {auditResult.confidence} · {auditResult.model_version}
                  </span>
                </div>
                <ul className="list-disc space-y-0.5 pl-5 text-[11px] text-[#98a4b8]">
                  {auditResult.drivers.map((d, i) => (
                    <li key={i}>
                      {d.detail}
                      {typeof d.shap_value === "number" && (
                        <span className="ml-1 font-mono text-[10px] text-[#38bdf8]">
                          (SHAP: {d.shap_value > 0 ? "+" : ""}
                          {d.shap_value.toFixed(3)})
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
                {auditResult.unavailable_signals && auditResult.unavailable_signals.length > 0 && (
                  <p className="text-[10px] text-amber-300/90">
                    Unavailable single-text signals:{" "}
                    {auditResult.unavailable_signals.map((s) => s.replace(/_/g, " ")).join(", ")}.
                  </p>
                )}
                <p className="text-[10px] text-[#98a4b8]">{auditResult.disclaimer}</p>
              </div>
            )}
          </div>
        </section>
      )}

      {selectedVariantId && (
        <section className="space-y-3 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-[#e6ecf5]">Student Ecosystem Options</h2>
            <p className="text-xs text-[#98a4b8]">
              Explore peer used listings, short-term rentals, lab access, or coordinate a bulk
              group purchase linked to this exact variant.
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <Link
              href={`/marketplace/create?variantId=${encodeURIComponent(selectedVariantId)}`}
              className="rounded-lg bg-[#38bdf8] px-3 py-1.5 font-semibold text-[#0b0e14]"
            >
              Sell Yours Used
            </Link>
            <Link
              href={`/groups/create?variantId=${encodeURIComponent(selectedVariantId)}`}
              className="rounded-lg border border-[#38bdf8]/50 bg-[#171d2a] px-3 py-1.5 text-[#38bdf8]"
            >
              Start Group Buy
            </Link>
            <Link
              href="/marketplace"
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-1.5 text-[#e6ecf5]"
            >
              Browse Marketplace
            </Link>
            <Link
              href="/rentals"
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-1.5 text-[#e6ecf5]"
            >
              Browse Rentals
            </Link>
            <Link
              href="/labs"
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-1.5 text-[#e6ecf5]"
            >
              Check Lab Availability
            </Link>
          </div>
        </section>
      )}
    </main>
  );
}
