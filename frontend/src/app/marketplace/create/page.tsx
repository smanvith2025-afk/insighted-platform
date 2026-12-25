"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { listCollegesApi } from "@/lib/academic-api";
import { listProductCategories } from "@/lib/discovery-pricing-api";
import { createMarketplaceListing } from "@/lib/ecosystem-api";

function CreateListingForm() {
  const router = useRouter();
  const params = useSearchParams();
  const { user } = useAuth();
  const [colleges, setColleges] = useState<Array<{ id: string; name: string }>>([]);
  const [categories, setCategories] = useState<Array<{ id: string; name: string }>>([]);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [collegeId, setCollegeId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [variantId, setVariantId] = useState(params.get("variantId") ?? "");
  const [listingType, setListingType] = useState("sale_used");
  const [conditionGrade, setConditionGrade] = useState("B");
  const [priceInr, setPriceInr] = useState("");
  const [brandName, setBrandName] = useState("");
  const [modelNumber, setModelNumber] = useState("");
  const [defectsNotes, setDefectsNotes] = useState("");
  const [warrantyStatus, setWarrantyStatus] = useState("unknown");
  const [coarseLocation, setCoarseLocation] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    listCollegesApi({ page: 1, page_size: 20 })
      .then((r) => {
        setColleges(r.data);
        if (r.data[0]) setCollegeId(r.data[0].id);
      })
      .catch(() => {});
    listProductCategories()
      .then((r) => {
        setCategories(r.data);
        if (r.data[0]) setCategoryId(r.data[0].id);
      })
      .catch(() => {});
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setSubmitting(true);
    try {
      const res = await createMarketplaceListing({
        title,
        description: description || null,
        college_id: collegeId,
        category_id: categoryId,
        variant_id: variantId.trim() || null,
        listing_type: listingType,
        condition_grade: conditionGrade,
        price_inr: Number(priceInr),
        brand_name: brandName || null,
        model_number: modelNumber || null,
        defects_notes: defectsNotes || null,
        warranty_status: warrantyStatus,
        coarse_location: coarseLocation || null,
      });
      router.push(`/marketplace/${res.data.id}`);
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Could not create listing.");
    } finally {
      setSubmitting(false);
    }
  };

  if (!user) {
    return (
      <main className="mx-auto max-w-3xl px-6 py-12 text-sm text-[var(--text-secondary)]">
        Please sign in to create a student marketplace listing.
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-3xl space-y-6 px-6 py-8">
      <div>
        <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Post Marketplace Listing</h1>
        <p className="text-xs text-[var(--text-secondary)]">
          Non-custodial listing. Private contact details are never exposed publicly.
        </p>
      </div>
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
          {err}
        </div>
      )}
      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-xs"
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 sm:col-span-2">
            <span className="text-[var(--text-secondary)]">Title</span>
            <input
              required
              minLength={4}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g., Mitutoyo 150mm Digital Caliper (lightly used)"
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">College</span>
            <select
              required
              value={collegeId}
              onChange={(e) => setCollegeId(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            >
              {colleges.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Category</span>
            <select
              required
              value={categoryId}
              onChange={(e) => setCategoryId(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            >
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Listing Type</span>
            <select
              value={listingType}
              onChange={(e) => setListingType(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            >
              <option value="sale_used">Used Sale</option>
              <option value="exchange">Exchange / Swap</option>
              <option value="share">Free Share</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Condition Grade</span>
            <select
              value={conditionGrade}
              onChange={(e) => setConditionGrade(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            >
              <option value="A">A — Like New</option>
              <option value="B">B — Good</option>
              <option value="C">C — Fair</option>
              <option value="D">D — For Parts</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Asking Price (INR)</span>
            <input
              required
              type="number"
              min="0"
              step="0.01"
              value={priceInr}
              onChange={(e) => setPriceInr(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Warranty Status</span>
            <select
              value={warrantyStatus}
              onChange={(e) => setWarrantyStatus(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            >
              <option value="unknown">Unknown</option>
              <option value="active">Active</option>
              <option value="expired">Expired</option>
              <option value="none">None</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Brand</span>
            <input
              value={brandName}
              onChange={(e) => setBrandName(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Model Number</span>
            <input
              value={modelNumber}
              onChange={(e) => setModelNumber(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Coarse Campus Area</span>
            <input
              value={coarseLocation}
              onChange={(e) => setCoarseLocation(e.target.value)}
              placeholder="e.g., Hostel Block C / Main Gate"
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--text-secondary)]">Linked Product Variant ID (optional)</span>
            <input
              value={variantId}
              onChange={(e) => setVariantId(e.target.value)}
              placeholder="UUID for retail price comparison"
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 font-mono text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="text-[var(--text-secondary)]">Description</span>
            <textarea
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="text-[var(--text-secondary)]">Known Defects / Missing Accessories</span>
            <textarea
              rows={2}
              value={defectsNotes}
              onChange={(e) => setDefectsNotes(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[var(--text-primary)]"
            />
          </label>
        </div>
        <button
          type="submit"
          disabled={submitting}
          className="rounded-lg bg-[var(--btn-primary-bg)] px-5 py-2.5 text-xs font-semibold text-[var(--btn-primary-ink)] disabled:opacity-50"
        >
          {submitting ? "Publishing…" : "Publish Listing"}
        </button>
      </form>
    </main>
  );
}

export default function MarketplaceCreatePage() {
  return (
    <Suspense fallback={<main className="p-8 text-sm text-[var(--text-secondary)]">Loading…</main>}>
      <CreateListingForm />
    </Suspense>
  );
}
