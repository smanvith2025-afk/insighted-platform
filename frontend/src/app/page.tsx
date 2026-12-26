"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, ChevronDown, Search } from "lucide-react";
import {
  FeaturePreferencePicker,
  JARGON_EXPLAINERS,
  OptionalBudgetInput,
  QUICK_START_CHIPS,
} from "@/components/discovery/discovery-controls";
import { HeroLaptopStage } from "@/components/home/hero-laptop-stage";
import { useIntro } from "@/components/intro/intro-provider";
import { ExpandableSection, FadeIn } from "@/components/motion/motion-primitives";

export default function HomePage() {
  const router = useRouter();
  const { revealReady } = useIntro();
  const [query, setQuery] = useState("");
  const [budgetMax, setBudgetMax] = useState("");
  const [budgetMin, setBudgetMin] = useState("");
  const [features, setFeatures] = useState<string[]>([]);
  const [showBudget, setShowBudget] = useState(false);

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
    <main id="main-content" className="mx-auto max-w-6xl space-y-16 overflow-x-clip px-5 pt-7 pb-20 sm:pt-9">
      {/* Opening Studio Hero */}
      <section className="space-y-6 text-center">
        <FadeIn ready={revealReady} delay={0.02} y={12} duration={0.62} className="mx-auto max-w-3xl space-y-3">
          <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-[11px] font-medium tracking-wide text-[var(--text-secondary)]">
            <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" aria-hidden="true" />
            Evidence-Backed Product Intelligence
          </div>
          <h1 className="text-3xl font-semibold leading-[1.08] tracking-[-0.03em] text-[var(--text-primary)] sm:text-5xl">
            Find the right tech for everything you&apos;re building.
          </h1>
          <p className="mx-auto max-w-xl text-sm leading-relaxed text-[var(--text-secondary)] sm:text-[15px]">
            Independent open-world research across verified specs, benchmarks, owner reports, and real seller pricing — without bias.
          </p>
        </FadeIn>

        {/* Central Laptop Studio Visual */}
        <HeroLaptopStage ready={revealReady} />

        {/* Command-Style Natural-Language Search */}
        <FadeIn ready={revealReady} delay={0.22} y={12} duration={0.62} className="mx-auto max-w-3xl space-y-3.5">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              navigateDiscover();
            }}
            className="ie-surface space-y-3 rounded-2xl p-3 text-left transition-all duration-200 focus-within:border-[var(--border-strong)] sm:p-3.5"
          >
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <div className="relative flex flex-1 items-center">
                <Search
                  className="pointer-events-none absolute left-3.5 h-4 w-4 text-[var(--text-muted)]"
                  aria-hidden="true"
                />
                <input
                  type="text"
                  aria-label="Describe the product you are looking for"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Best laptop under ₹90,000 for programming and light video editing"
                  className="w-full rounded-xl bg-transparent py-2.5 pr-3 pl-10 text-[15px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
                />
              </div>
              <button
                type="submit"
                className="ie-btn-primary inline-flex items-center justify-center gap-1.5 rounded-xl px-5 py-2.5 text-sm whitespace-nowrap"
              >
                Search
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] px-1 pt-2.5">
              <p className="text-xs text-[var(--text-muted)]">
                Explore without a budget. Add one whenever you&apos;re ready.
              </p>
              <button
                type="button"
                aria-expanded={showBudget}
                onClick={() => setShowBudget((v) => !v)}
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
              >
                {showBudget || budgetMax || budgetMin ? "Hide budget" : "Set budget"}
                <ChevronDown
                  className={`h-3 w-3 transition-transform duration-200 ${showBudget ? "rotate-180" : ""}`}
                  aria-hidden="true"
                />
              </button>
            </div>

            <div className={showBudget || budgetMax || budgetMin ? "block border-t border-[var(--border-subtle)] px-1 pt-3" : "sr-only"}>
              <OptionalBudgetInput
                budgetMax={budgetMax}
                onChangeMax={(val) => {
                  setBudgetMax(val);
                  if (val && !showBudget) setShowBudget(true);
                }}
                budgetMin={budgetMin}
                onChangeMin={setBudgetMin}
              />
            </div>
          </form>

          {/* Subtle Quick-Start Chips */}
          <div className="flex flex-wrap justify-center gap-1.5 pt-1">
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
                className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]"
              >
                {chip.label}
              </button>
            ))}
          </div>
        </FadeIn>
      </section>

      {/* Feature-Based Exploration */}
      <section className="space-y-6 border-t border-[var(--border-subtle)] pt-14">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1.5">
            <h2 className="text-xl font-semibold tracking-tight text-[var(--text-primary)] sm:text-2xl">
              What matters to you?
            </h2>
            <p className="text-sm text-[var(--text-secondary)]">
              Priorities gently shape ranking order — missing data is never disguised as poor quality.
            </p>
          </div>
          <ExpandableSection isOpen={features.length > 0}>
            <button
              type="button"
              onClick={() => navigateDiscover()}
              className="ie-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs"
            >
              Explore with {features.length} priorit{features.length === 1 ? "y" : "ies"}
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </ExpandableSection>
        </div>

        <FeaturePreferencePicker selected={features} onToggle={toggleFeature} />

        {/* Quiet technical explainers */}
        <div className="grid gap-3 pt-2 sm:grid-cols-2 lg:grid-cols-4">
          {JARGON_EXPLAINERS.map((item) => (
            <div
              key={item.term}
              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 text-xs leading-relaxed"
            >
              <span className="font-medium text-[var(--text-primary)]">{item.term}</span>
              <span className="mx-1.5 text-[var(--border-strong)]">—</span>
              <span className="text-[var(--text-muted)]">{item.meaning}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Minimal 3-pillar workflow strip */}
      <section className="grid gap-4 border-t border-[var(--border-subtle)] pt-12 md:grid-cols-3">
        <Link
          href="/compare"
          className="group ie-surface flex flex-col justify-between rounded-xl p-6 transition-all hover:border-[var(--border-strong)]"
        >
          <div>
            <h3 className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
              Compare side by side
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
              Align specs horizontally, separate measured benchmarks from claims, and weigh real trade-offs symmetrically.
            </p>
          </div>
          <span className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)]">
            Open workspace
            <ArrowRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
          </span>
        </Link>
        <Link
          href="/compatibility"
          className="group ie-surface flex flex-col justify-between rounded-xl p-6 transition-all hover:border-[var(--border-strong)]"
        >
          <div>
            <h3 className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
              Software compatibility
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
              Verify MATLAB, SolidWorks, PyTorch, and AutoCAD hardware readiness with deterministic rules before buying.
            </p>
          </div>
          <span className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)]">
            Check software fit
            <ArrowRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
          </span>
        </Link>
        <Link
          href="/marketplace"
          className="group ie-surface flex flex-col justify-between rounded-xl p-6 transition-all hover:border-[var(--border-strong)]"
        >
          <div>
            <h3 className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
              Student ecosystem
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
              Trade used gear safely, rent exam calculators and kits, book lab equipment, or coordinate group buys.
            </p>
          </div>
          <span className="mt-4 inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)]">
            Explore campus gear
            <ArrowRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
          </span>
        </Link>
      </section>
    </main>
  );
}
