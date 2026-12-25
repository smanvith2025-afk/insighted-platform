"use client";

import React from "react";

export interface QuickChip {
  label: string;
  query: string;
  category?: string;
  features?: string[];
}

export const QUICK_START_CHIPS: QuickChip[] = [
  { label: "Gaming laptops", query: "gaming laptop", category: "laptops-workstations", features: ["gaming_graphics"] },
  { label: "Programming laptops", query: "programming laptop", category: "laptops-workstations", features: ["programming"] },
  { label: "Student laptops", query: "student laptop", category: "laptops-workstations", features: ["long_battery", "programming"] },
  { label: "Creator laptops", query: "creator laptop video editing", category: "laptops-workstations", features: ["video_editing", "good_display"] },
  { label: "OLED laptops", query: "laptop with OLED display", category: "laptops-workstations", features: ["good_display"] },
  { label: "RTX laptops", query: "RTX laptop", category: "laptops-workstations", features: ["gaming_graphics"] },
  { label: "Engineering workstations", query: "engineering workstation laptop CAD", category: "laptops-workstations", features: ["powerful_performance"] },
  { label: "Monitors", query: "monitor IPS 144Hz" },
  { label: "Keyboards", query: "mechanical keyboard" },
  { label: "Headphones", query: "headphones ANC" },
  { label: "Components", query: "Arduino ESP32 multimeter", category: "microcontrollers-dev-boards" },
  { label: "Calculators", query: "scientific calculator", category: "scientific-calculators" },
  { label: "Drafting & calipers", query: "digital caliper", category: "mechanical-drafting-tools" },
];

export interface FeatureOption {
  key: string;
  label: string;
  summary: string;
}

export const FEATURE_OPTIONS: FeatureOption[] = [
  { key: "good_display", label: "Beautiful display", summary: "Sharp, vivid screens (OLED, high contrast)" },
  { key: "lightweight", label: "Lightweight & portable", summary: "Easy to carry across lectures & labs" },
  { key: "long_battery", label: "Long battery life", summary: "More unplugged hours between charges" },
  { key: "powerful_performance", label: "Powerful performance", summary: "Smooth compiling, VMs & simulations" },
  { key: "gaming_graphics", label: "Gaming graphics", summary: "Dedicated GPUs for gaming & 3D" },
  { key: "programming", label: "Good for programming", summary: "Comfortable keyboard & multitasking RAM" },
  { key: "ai_ml", label: "AI/ML workloads", summary: "CUDA-capable GPU & headroom for models" },
  { key: "video_editing", label: "Video editing", summary: "Colour accuracy & rendering speed" },
  { key: "upgradeable_ram", label: "Upgradeable RAM", summary: "Room to expand memory later" },
  { key: "quiet_cool", label: "Quiet & cool operation", summary: "Lower fan noise during study sessions" },
];

export const JARGON_EXPLAINERS: Array<{ term: string; meaning: string }> = [
  { term: "OLED", meaning: "Rich contrast and deep blacks for crisp visuals." },
  { term: "32GB RAM", meaning: "Useful for heavier dev environments, VMs and multitasking." },
  { term: "Dedicated GPU", meaning: "Helpful for gaming, GPU workloads and creative apps." },
  { term: "High colour coverage", meaning: "Important for colour-sensitive creative and design work." },
];

export const BUDGET_PRESETS: Array<{ label: string; min?: string; max?: string }> = [
  { label: "No budget limit", min: "", max: "" },
  { label: "Under ₹50,000", min: "", max: "50000" },
  { label: "₹50,000–₹80,000", min: "50000", max: "80000" },
  { label: "₹80,000–₹1.2 lakh", min: "80000", max: "120000" },
  { label: "₹1.2–₹1.6 lakh", min: "120000", max: "160000" },
  { label: "₹1.6–₹2 lakh", min: "160000", max: "200000" },
];

export function formatIndianCurrencyInput(raw: string): string | null {
  const cleaned = raw.replace(/[₹,\s]/g, "");
  if (!cleaned) return null;
  const num = Number(cleaned);
  if (!Number.isFinite(num) || num <= 0) return null;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(num);
}

interface OptionalBudgetInputProps {
  budgetMax: string;
  onChangeMax: (val: string) => void;
  budgetMin?: string;
  onChangeMin?: (val: string) => void;
  compact?: boolean;
}

export function OptionalBudgetInput({
  budgetMax,
  onChangeMax,
  budgetMin = "",
  onChangeMin,
  compact = false,
}: OptionalBudgetInputProps) {
  const formatted = formatIndianCurrencyInput(budgetMax);

  return (
    <div className={compact ? "space-y-2" : "space-y-3"}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label
          htmlFor={compact ? "discover-budget-max" : "home-budget-max"}
          className="text-xs font-medium text-[var(--text-secondary)]"
        >
          What&apos;s your budget? <span className="font-normal text-[var(--text-muted)]">(Optional)</span>
        </label>
        {(budgetMax || budgetMin) && (
          <button
            type="button"
            onClick={() => {
              onChangeMax("");
              onChangeMin?.("");
            }}
            className="text-xs font-medium text-[var(--accent)] hover:underline"
          >
            Clear budget
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[200px] flex-1">
          <span
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-sm text-[var(--text-muted)]"
          >
            ₹
          </span>
          <input
            id={compact ? "discover-budget-max" : "home-budget-max"}
            type="text"
            inputMode="numeric"
            value={budgetMax}
            onChange={(e) => onChangeMax(e.target.value.replace(/[^0-9,]/g, ""))}
            placeholder="e.g. 90,000 or 1,50,000"
            className="ie-input tabular-nums w-full rounded-lg py-2 pr-3 pl-7 text-sm"
          />
        </div>
        {formatted && (
          <span className="tabular-nums rounded-md border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-2.5 py-1 font-mono text-xs font-medium text-[var(--accent)]">
            Max {formatted}
          </span>
        )}
      </div>

      <div className="flex flex-wrap gap-1.5">
        {BUDGET_PRESETS.map((preset) => {
          const isSelected = (preset.max ?? "") === budgetMax && (preset.min ?? "") === budgetMin;
          return (
            <button
              key={preset.label}
              type="button"
              onClick={() => {
                onChangeMin?.(preset.min ?? "");
                onChangeMax(preset.max ?? "");
              }}
              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                isSelected
                  ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              }`}
            >
              {preset.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

interface FeaturePreferencePickerProps {
  selected: string[];
  onToggle: (key: string) => void;
  compact?: boolean;
}

export function FeaturePreferencePicker({
  selected,
  onToggle,
  compact = false,
}: FeaturePreferencePickerProps) {
  return (
    <div className={compact ? "flex flex-wrap gap-1.5" : "grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5"}>
      {FEATURE_OPTIONS.map((opt) => {
        const active = selected.includes(opt.key);
        if (compact) {
          return (
            <button
              key={opt.key}
              type="button"
              aria-pressed={active}
              onClick={() => onToggle(opt.key)}
              className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                active
                  ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              }`}
            >
              {opt.label}
            </button>
          );
        }
        return (
          <button
            key={opt.key}
            type="button"
            aria-pressed={active}
            onClick={() => onToggle(opt.key)}
            className={`group rounded-xl border p-3.5 text-left transition-all duration-150 ${
              active
                ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-elevated)]"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div
                className={`text-[13px] font-medium tracking-tight ${
                  active ? "text-[var(--accent)]" : "text-[var(--text-primary)]"
                }`}
              >
                {opt.label}
              </div>
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full transition-colors ${
                  active ? "bg-[var(--accent)]" : "bg-[var(--border-strong)] group-hover:bg-[var(--text-muted)]"
                }`}
              />
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-[var(--text-muted)]">
              {opt.summary}
            </div>
          </button>
        );
      })}
    </div>
  );
}
