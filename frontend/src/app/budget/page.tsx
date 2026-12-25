"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import {
  calculateEmi,
  getShoppingPlan,
  upsertSemesterBudget,
  type EmiCalculationResponse,
  type ShoppingPlanResponse,
} from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

export default function BudgetPage() {
  const { user } = useAuth();

  // Stateless EMI Calculator state
  const [itemPrice, setItemPrice] = useState("65000");
  const [downPayment, setDownPayment] = useState("5000");
  const [annualRate, setAnnualRate] = useState("14");
  const [tenureMonths, setTenureMonths] = useState(12);
  const [processingFee, setProcessingFee] = useState("499");
  const [feeGst, setFeeGst] = useState("18");
  const [emiResult, setEmiResult] = useState<EmiCalculationResponse | null>(null);
  const [emiLoading, setEmiLoading] = useState(false);
  const [emiError, setEmiError] = useState<string | null>(null);

  // Semester Budget & 4-Bucket Planner state
  const [semester, setSemester] = useState(1);
  const [budgetCapInput, setBudgetCapInput] = useState("");
  const [plan, setPlan] = useState<ShoppingPlanResponse | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [planMsg, setPlanMsg] = useState<string | null>(null);

  const handleCalculateEmi = async (e: React.FormEvent) => {
    e.preventDefault();
    setEmiLoading(true);
    setEmiError(null);
    try {
      const res = await calculateEmi({
        item_price_inr: itemPrice,
        down_payment_inr: downPayment || "0",
        annual_rate_pct: annualRate || "0",
        tenure_months: tenureMonths,
        processing_fee_inr: processingFee || "0",
        fee_gst_pct: feeGst || "18",
      });
      setEmiResult(res.data);
    } catch (err) {
      setEmiError(err instanceof Error ? err.message : "Could not calculate EMI.");
    } finally {
      setEmiLoading(false);
    }
  };

  const loadPlan = useCallback(async () => {
    if (!user) return;
    setPlanError(null);
    try {
      const res = await getShoppingPlan(semester);
      setPlan(res.data);
      if (res.data.budget_cap_inr) {
        setBudgetCapInput(res.data.budget_cap_inr);
      }
    } catch (err) {
      setPlanError(err instanceof Error ? err.message : "Could not load shopping plan.");
    }
  }, [user, semester]);

  useEffect(() => {
    void loadPlan();
  }, [loadPlan]);

  const handleSaveBudget = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!budgetCapInput.trim()) return;
    setPlanMsg(null);
    setPlanError(null);
    try {
      await upsertSemesterBudget(semester, budgetCapInput.trim());
      setPlanMsg(`Semester ${semester} budget updated.`);
      void loadPlan();
    } catch (err) {
      setPlanError(err instanceof Error ? err.message : "Could not save semester budget.");
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-8 px-6 py-8">
      <div>
        <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Budget &amp; EMI Planner</h1>
        <p className="text-sm text-[var(--text-secondary)]">
          Exact Decimal INR EMI calculations with GST-adjusted processing fees and semester
          checklist shopping intelligence.
        </p>
      </div>

      {/* EMI Calculator */}
      <section className="space-y-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">EMI Calculator</h2>
        <form onSubmit={handleCalculateEmi} className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <span>Item price (₹)</span>
            <input
              type="number"
              min="1"
              step="0.01"
              required
              value={itemPrice}
              onChange={(e) => setItemPrice(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-sm text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <span>Down payment (₹)</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={downPayment}
              onChange={(e) => setDownPayment(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-sm text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <span>Annual rate (%)</span>
            <input
              type="number"
              min="0"
              max="60"
              step="0.01"
              value={annualRate}
              onChange={(e) => setAnnualRate(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-sm text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <span>Tenure (months)</span>
            <input
              type="number"
              min="1"
              max="60"
              required
              value={tenureMonths}
              onChange={(e) => setTenureMonths(Number(e.target.value))}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-sm text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <span>Processing fee (₹)</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={processingFee}
              onChange={(e) => setProcessingFee(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-sm text-[var(--text-primary)]"
            />
          </label>
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <span>Fee GST (%)</span>
            <input
              type="number"
              min="0"
              max="28"
              step="0.01"
              value={feeGst}
              onChange={(e) => setFeeGst(e.target.value)}
              className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-sm text-[var(--text-primary)]"
            />
          </label>
          <div className="sm:col-span-3 lg:col-span-6">
            <button
              type="submit"
              disabled={emiLoading}
              className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 text-xs font-semibold text-[var(--btn-primary-ink)] disabled:opacity-50"
            >
              {emiLoading ? "Calculating…" : "Calculate EMI"}
            </button>
          </div>
        </form>

        {emiError && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
            {emiError}
          </div>
        )}

        {emiResult && (
          <div className="space-y-4 border-t border-[var(--border-subtle)] pt-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                  Monthly EMI
                </div>
                <div className="mt-1 font-mono text-lg font-semibold text-[var(--accent)]">
                  {formatINR(Number(emiResult.monthly_emi_inr))}
                </div>
              </div>
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                  Total Interest
                </div>
                <div className="mt-1 font-mono text-lg font-semibold text-amber-300">
                  {formatINR(Number(emiResult.total_interest_inr))}
                </div>
              </div>
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                  Fees + GST
                </div>
                <div className="mt-1 font-mono text-lg font-semibold text-[var(--text-primary)]">
                  {formatINR(Number(emiResult.total_fees_with_gst_inr))}
                </div>
              </div>
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                  Total Payable
                </div>
                <div className="mt-1 font-mono text-lg font-semibold text-emerald-300">
                  {formatINR(Number(emiResult.total_payable_inr))}
                </div>
              </div>
            </div>

            <p className="text-[11px] text-[var(--text-secondary)]">{emiResult.disclaimer}</p>
          </div>
        )}
      </section>

      {/* Semester Budget & Shopping Planner */}
      <section className="space-y-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Semester Shopping Planner
          </h2>
          {user && (
            <select
              aria-label="Semester selector"
              value={semester}
              onChange={(e) => setSemester(Number(e.target.value))}
              className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
            >
              {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => (
                <option key={n} value={n}>
                  Semester {n}
                </option>
              ))}
            </select>
          )}
        </div>

        {!user ? (
          <p className="text-xs text-[var(--text-secondary)]">
            <Link href="/login" className="text-[var(--accent)] hover:underline">
              Sign in
            </Link>{" "}
            to set semester budgets and generate a 4-bucket shopping plan from your checklist.
          </p>
        ) : (
          <>
            <form onSubmit={handleSaveBudget} className="flex flex-wrap items-center gap-3">
              <input
                type="number"
                min="0"
                step="0.01"
                value={budgetCapInput}
                onChange={(e) => setBudgetCapInput(e.target.value)}
                placeholder="Semester budget cap (INR)"
                className="w-56 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
              />
              <button
                type="submit"
                className="rounded-md border border-[var(--accent)]/50 bg-[#171d2a] px-3 py-1.5 text-xs font-medium text-[var(--accent)]"
              >
                Save Semester {semester} Budget
              </button>
            </form>

            {planMsg && <p className="text-xs text-emerald-300">{planMsg}</p>}
            {planError && <p className="text-xs text-rose-300">{planError}</p>}

            {plan && (
              <div className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-4">
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                    <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                      Confirmed TAC
                    </div>
                    <div className="mt-1 font-mono text-sm font-semibold text-[var(--text-primary)]">
                      {formatINR(Number(plan.total_confirmed_tac_inr))}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                    <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                      Unconfirmed Ship Base
                    </div>
                    <div className="mt-1 font-mono text-sm font-semibold text-amber-300">
                      {formatINR(Number(plan.total_unconfirmed_shipping_base_inr))}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                    <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                      Remaining Budget
                    </div>
                    <div className="mt-1 font-mono text-sm font-semibold text-[var(--accent)]">
                      {plan.remaining_budget_inr !== null
                        ? formatINR(Number(plan.remaining_budget_inr))
                        : "Unset"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
                    <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                      Status
                    </div>
                    <div className="mt-1">
                      <StatusBadge
                        label={plan.over_budget ? "Over Budget" : "Within Budget"}
                        tone={plan.over_budget ? "error" : "ok"}
                      />
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-4 text-xs text-[var(--text-secondary)]">
                  <span>Priced: {plan.items_priced.length}</span>
                  <span>Unpriced: {plan.items_unpriced.length}</span>
                  <span>Unlinked: {plan.items_unlinked_to_catalog.length}</span>
                  <span>Owned excluded: {plan.items_owned_excluded}</span>
                </div>

                {plan.warnings.length > 0 && (
                  <ul className="list-disc space-y-1 pl-5 text-xs text-amber-300">
                    {plan.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </section>
    </main>
  );
}
