"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth-provider";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import {
  listAcademicYearsApi,
  listBranchesApi,
  listCollegesApi,
  listDegreesApi,
  listSemestersApi,
  syncChecklistApi,
  type AcademicYear,
  type BranchItem,
  type CollegeSummary,
  type DegreeProgramme,
  type SemesterItem,
} from "@/lib/academic-api";
import { ApiError, getProfileApi, updateProfileApi } from "@/lib/auth-api";

export default function OnboardingPage() {
  const router = useRouter();
  const { user, loading: authLoading, setUser } = useAuth();

  const [colleges, setColleges] = useState<CollegeSummary[]>([]);
  const [branches, setBranches] = useState<BranchItem[]>([]);
  const [degrees, setDegrees] = useState<DegreeProgramme[]>([]);
  const [years, setYears] = useState<AcademicYear[]>([]);
  const [semesters, setSemesters] = useState<SemesterItem[]>([]);

  const [collegeId, setCollegeId] = useState("");
  const [branchId, setBranchId] = useState("");
  const [degreeId, setDegreeId] = useState("");
  const [yearId, setYearId] = useState("");
  const [semesterNo, setSemesterNo] = useState("");
  const [budgetInr, setBudgetInr] = useState("10000.00");

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    if (authLoading) return;
    if (!user) {
      setLoading(false);
      return;
    }
    let active = true;
    (async () => {
      setLoading(true);
      try {
        const [colRes, degRes, yrRes, semRes, profRes] = await Promise.all([
          listCollegesApi({ page_size: 100 }),
          listDegreesApi(),
          listAcademicYearsApi(),
          listSemestersApi(),
          getProfileApi(),
        ]);
        if (!active) return;
        setColleges(colRes.data);
        setDegrees(degRes);
        setYears(yrRes);
        setSemesters(semRes);

        const p = profRes.profile;
        setCollegeId(p.college_id ?? "");
        setBranchId(p.branch_id ?? "");
        setDegreeId(p.degree_programme_id ?? "");
        setYearId(p.academic_year_id ?? "");
        setSemesterNo(p.current_semester ? String(p.current_semester) : "");
        setBudgetInr(p.semester_budget_inr ?? "10000.00");
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.detail : "Failed to load onboarding data.");
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [authLoading, user]);

  useEffect(() => {
    if (!collegeId) {
      setBranches([]);
      return;
    }
    let active = true;
    listBranchesApi({ college_id: collegeId, page_size: 100 })
      .then((res) => {
        if (!active) return;
        setBranches(res.data);
        if (branchId && !res.data.some((b) => b.id === branchId)) {
          setBranchId("");
        }
      })
      .catch(() => {
        if (active) setBranches([]);
      });
    return () => {
      active = false;
    };
  }, [collegeId, branchId]);

  const selectedCollege = colleges.find((c) => c.id === collegeId);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (!collegeId || !branchId || !semesterNo) {
      setError("Please select your college, branch, and current semester.");
      return;
    }

    setSaving(true);
    try {
      const updated = await updateProfileApi({
        college_id: collegeId,
        branch_id: branchId,
        degree_programme_id: degreeId || null,
        academic_year_id: yearId || null,
        current_semester: Number(semesterNo),
        semester_budget_inr: budgetInr || "0.00",
        complete_onboarding: true,
      });
      setUser(updated.user);
      const syncRes = await syncChecklistApi();
      setSuccess(
        `Academic profile saved and checklist synced (${syncRes.added} new item(s), ${syncRes.total} total). Redirecting…`,
      );
      setTimeout(() => router.push("/dashboard"), 900);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not complete onboarding.");
    } finally {
      setSaving(false);
    }
  };

  if (authLoading || loading) {
    return (
      <main id="main-content" className="mx-auto max-w-2xl px-6 py-12">
        <p className="text-sm text-[var(--text-secondary)]">Loading onboarding options…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main id="main-content" className="mx-auto max-w-lg px-6 py-16">
        <EmptyState
          title="Sign in required"
          description="Sign in to configure your college, branch, semester, and personalized checklist."
          actionLabel="Sign in"
          actionHref="/login"
        />
      </main>
    );
  }

  return (
    <main id="main-content" className="mx-auto max-w-2xl space-y-6 px-6 py-10">
      <header className="border-b border-[var(--border-subtle)] pb-6">
        <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
          Academic Onboarding
        </p>
        <h1 className="mt-2 text-2xl font-semibold text-[var(--text-primary)]">
          Set up your engineering context
        </h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Select your college, branch, degree, and current semester to automatically sync your
          semester equipment checklist.
        </p>
      </header>

      {selectedCollege?.is_demo_seed && <DemoDataBanner />}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
        >
          {error}
        </div>
      )}
      {success && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200"
        >
          {success}
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6"
      >
        <div>
          <label htmlFor="onbCollege" className="block text-xs font-medium text-[var(--text-primary)]">
            College / Institute
          </label>
          <select
            id="onbCollege"
            value={collegeId}
            onChange={(e) => setCollegeId(e.target.value)}
            required
            className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
          >
            <option value="">Select a college…</option>
            {colleges.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.city}){c.is_demo_seed ? " [Demo]" : ""}
              </option>
            ))}
          </select>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="onbBranch" className="block text-xs font-medium text-[var(--text-primary)]">
              Engineering Branch
            </label>
            <select
              id="onbBranch"
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
              required
              disabled={!collegeId}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] disabled:opacity-50"
            >
              <option value="">
                {collegeId ? "Select branch…" : "Select a college first"}
              </option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.code} — {b.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="onbSemester" className="block text-xs font-medium text-[var(--text-primary)]">
              Current Semester
            </label>
            <select
              id="onbSemester"
              value={semesterNo}
              onChange={(e) => setSemesterNo(e.target.value)}
              required
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            >
              <option value="">Select semester…</option>
              {semesters.map((s) => (
                <option key={s.number} value={s.number}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="onbDegree" className="block text-xs font-medium text-[var(--text-primary)]">
              Degree Programme
            </label>
            <select
              id="onbDegree"
              value={degreeId}
              onChange={(e) => setDegreeId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            >
              <option value="">Optional…</option>
              {degrees.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.code} — {d.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="onbYear" className="block text-xs font-medium text-[var(--text-primary)]">
              Academic Year
            </label>
            <select
              id="onbYear"
              value={yearId}
              onChange={(e) => setYearId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            >
              <option value="">Optional…</option>
              {years.map((y) => (
                <option key={y.id} value={y.id}>
                  {y.label}
                  {y.is_current ? " (Current)" : ""}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <label htmlFor="onbBudget" className="block text-xs font-medium text-[var(--text-primary)]">
            Semester Equipment Budget (INR)
          </label>
          <input
            id="onbBudget"
            type="number"
            min="0"
            step="100"
            value={budgetInr}
            onChange={(e) => setBudgetInr(e.target.value)}
            className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          <Link href="/dashboard" className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
            Back to dashboard
          </Link>
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-[var(--btn-primary-bg)] px-5 py-2.5 text-xs font-semibold text-[var(--btn-primary-ink)] disabled:opacity-60"
          >
            {saving ? "Saving & syncing…" : "Save profile & sync checklist"}
          </button>
        </div>
      </form>
    </main>
  );
}
