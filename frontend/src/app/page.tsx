"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  FeaturePreferencePicker,
  JARGON_EXPLAINERS,
  OptionalBudgetInput,
  QUICK_START_CHIPS,
} from "@/components/discovery/discovery-controls";

export default function HomePage() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [budgetMax, setBudgetMax] = useState("");
  const [budgetMin, setBudgetMin] = useState("");
  const [features, setFeatures] = useState<string[]>([]);

  const toggleFeature = (key: string) => {
    setFeatures((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const navigateDiscover = (overrides?: {
    q?: string;
    category?: string;
    feats?: string[];
    maxB?: string;
    minB?: string;
  }) => {
    const sp = new URLSearchParams();
    const finalQ = (overrides?.q ?? query).trim();
    const finalCat = overrides?.category ?? "";
    const finalFeats = overrides?.feats ?? features;
    const finalMax = (overrides?.maxB ?? budgetMax).replace(/[₹,\s]/g, "");
    const finalMin = (overrides?.minB ?? budgetMin).replace(/[₹,\s]/g, "");
    if (finalQ) sp.set("q", finalQ);
    if (finalCat) sp.set("category", finalCat);
    if (finalFeats.length > 0) sp.set("features", finalFeats.join(","));
    if (finalMax) sp.set("budgetMax", finalMax);
    if (finalMin) sp.set("budgetMin", finalMin);
    router.push(`/discover${sp.toString() ? `?${sp.toString()}` : ""}`);
  };

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-14 px-5 py-12 sm:py-16">
      {/* Hero */}
      <section className="mx-auto max-w-3xl space-y-6 text-center">
        <div className="space-y-3">
          <h1 className="text-4xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-5xl">
            Find the right tech for everything you&apos;re building.
          </h1>
          <p className="mx-auto max-w-2xl text-base leading-relaxed text-[var(--text-secondary)]">
            Discover, compare and choose smarter — with evidence-backed recommendations.
          </p>
        </div>

        {/* Prominent Natural-Language Search */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            navigateDiscover();
          }}
          className="ie-surface space-y-4 rounded-2xl p-4 text-left sm:p-5"
        >
          <div className="flex flex-col gap-2.5 sm:flex-row">
            <input
              type="text"
              aria-label="Describe the product you are looking for"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Describe what you're looking for... e.g. lightweight gaming laptop for coding"
              className="ie-input flex-1 rounded-xl px-4 py-3 text-sm sm:text-base"
            />
            <button
              type="submit"
              className="ie-btn-primary rounded-xl px-6 py-3 text-sm whitespace-nowrap"
            >
              Search
            </button>
          </div>
          <p className="text-xs text-[var(--text-muted)]">
            Explore without a budget. Add one whenever you&apos;re ready.
          </p>

          <div className="border-t border-[var(--border-subtle)] pt-4">
            <OptionalBudgetInput
              budgetMax={budgetMax}
              onChangeMax={setBudgetMax}
              budgetMin={budgetMin}
              onChangeMin={setBudgetMin}
            />
          </div>
        </form>

        {/* Quick-Start Chips */}
        <div className="flex flex-wrap justify-center gap-2">
          {QUICK_START_CHIPS.map((chip) => (
            <button
              key={chip.label}
              type="button"
              onClick={() =>
                navigateDiscover({
                  q: chip.query,
                  category: chip.category,
                  feats: chip.features ?? [],
                })
              }
              className="ie-btn-secondary rounded-full px-3.5 py-1.5 text-xs font-medium"
            >
              {chip.label}
            </button>
          ))}
        </div>
      </section>

      {/* Feature-Based Exploration */}
      <section className="space-y-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-1">
            <h2 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
              What matters to you?
            </h2>
            <p className="text-sm text-[var(--text-secondary)]">
              Pick one or more priorities. We use them to rank results — never to hide great options.
            </p>
          </div>
          {features.length > 0 && (
            <button
              type="button"
              onClick={() => navigateDiscover()}
              className="ie-btn-primary rounded-xl px-4 py-2 text-xs"
            >
              Explore with {features.length} priorit{features.length === 1 ? "y" : "ies"} →
            </button>
          )}
        </div>

        <FeaturePreferencePicker selected={features} onToggle={toggleFeature} />

        {/* Plain-language explainers */}
        <div className="grid gap-3 pt-2 sm:grid-cols-2 lg:grid-cols-4">
          {JARGON_EXPLAINERS.map((item) => (
            <div
              key={item.term}
              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 text-xs"
            >
              <span className="font-semibold text-[var(--text-primary)]">{item.term}:</span>{" "}
              <span className="text-[var(--text-muted)]">{item.meaning}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Subtle 3-pillar student workflow strip */}
      <section className="grid gap-4 border-t border-[var(--border-subtle)] pt-10 md:grid-cols-3">
        <Link
          href="/compare"
          className="ie-surface rounded-2xl p-5 transition-all hover:border-[var(--accent)]"
        >
          <h3 className="text-base font-semibold text-[var(--text-primary)]">Compare side by side</h3>
          <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
            Spot real spec differences, verified prices, and honest trade-offs across configurations.
          </p>
        </Link>
        <Link
          href="/compatibility"
          className="ie-surface rounded-2xl p-5 transition-all hover:border-[var(--accent)]"
        >
          <h3 className="text-base font-semibold text-[var(--text-primary)]">Software Compatibility</h3>
          <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
            Check MATLAB, SolidWorks, PyTorch, and AutoCAD hardware readiness before you buy.
          </p>
        </Link>
        <Link
          href="/marketplace"
          className="ie-surface rounded-2xl p-5 transition-all hover:border-[var(--accent)]"
        >
          <h3 className="text-base font-semibold text-[var(--text-primary)]">Student Ecosystem</h3>
          <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
            Buy used safely, rent gear for exams, book college lab instruments, or start a group buy.
          </p>
        </Link>
      </section>
    </main>
  );
}
