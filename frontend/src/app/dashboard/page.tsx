"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import { StatusBadge } from "@/components/status-badge";
import {
  getChecklistApi,
  getRequirementsApi,
  type ChecklistResponse,
  type RequirementsGroup,
} from "@/lib/academic-api";
import { ApiError, getProfileApi, type ProfileBundle } from "@/lib/auth-api";

export default function DashboardPage() {
  const { user, loading: authLoading } = useAuth();
  const [profile, setProfile] = useState<ProfileBundle | null>(null);
  const [checklist, setChecklist] = useState<ChecklistResponse | null>(null);
  const [reqs, setReqs] = useState<RequirementsGroup | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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
        const [prof, cl, rq] = await Promise.all([
          getProfileApi(),
          getChecklistApi(),
          getRequirementsApi({}),
        ]);
        if (!active) return;
        setProfile(prof);
        setChecklist(cl);
        setReqs(rq);
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.detail : "Failed to load dashboard.");
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [authLoading, user]);

  if (authLoading || loading) {
    return (
      <main id="main-content" className="mx-auto max-w-6xl px-6 py-12">
        <p className="text-sm text-[#98a4b8]">Loading academic dashboard…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main id="main-content" className="mx-auto max-w-lg px-6 py-16">
        <EmptyState
          title="Sign in to view your dashboard"
          description="Your academic readiness, checklist gaps, and semester requirements appear here after sign-in."
          actionLabel="Sign in"
          actionHref="/login"
        />
      </main>
    );
  }

  const profileIncomplete =
    !profile?.profile.college_id ||
    !profile.profile.branch_id ||
    !profile.profile.current_semester;
  const hasDemo = Boolean(checklist?.has_demo_items || reqs?.has_demo_items);

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-6 px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[#232b3b] pb-6">
        <div>
          <p className="font-mono text-xs font-semibold tracking-widest text-[#38bdf8] uppercase">
            Student Dashboard
          </p>
          <h1 className="mt-1 text-2xl font-semibold text-[#e6ecf5]">
            Welcome{user.full_name ? `, ${user.full_name}` : ""}
          </h1>
          <p className="mt-1 text-xs text-[#98a4b8]">
            {profile?.profile.current_semester
              ? `Semester ${profile.profile.current_semester} · Budget cap ₹${profile.profile.semester_budget_inr}`
              : "Academic profile incomplete — finish onboarding to sync checklist requirements."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge
            label={user.verification_status.replace(/_/g, " ")}
            tone={
              user.verification_status === "email_verified" ||
              user.verification_status === "id_verified"
                ? "ok"
                : "neutral"
            }
          />
          <Link
            href="/onboarding"
            className="rounded-lg border border-[#232b3b] bg-[#121721] px-3 py-1.5 text-xs text-[#e6ecf5] hover:border-[#38bdf8]/60"
          >
            {profileIncomplete ? "Complete onboarding" : "Update academic context"}
          </Link>
        </div>
      </header>

      {hasDemo && <DemoDataBanner />}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
        >
          {error}
        </div>
      )}

      {profileIncomplete ? (
        <EmptyState
          title="No academic requirements mapped yet"
          description="Select your college, branch, and semester in onboarding to generate your personalized semester checklist from verified or clearly labeled sample curricula."
          actionLabel="Start onboarding"
          actionHref="/onboarding"
        />
      ) : (
        <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-5">
              <p className="text-xs text-[#98a4b8]">Mandatory Readiness</p>
              <p className="mt-2 font-mono text-3xl font-semibold text-[#38bdf8]">
                {checklist?.counts.readiness_pct ?? 0}%
              </p>
              <p className="mt-1 text-[11px] text-[#98a4b8]">
                {checklist?.counts.mandatory_ready ?? 0} of {checklist?.counts.mandatory_total ?? 0}{" "}
                mandatory items ready
              </p>
            </div>
            <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-5">
              <p className="text-xs text-[#98a4b8]">Items Still Needed</p>
              <p className="mt-2 font-mono text-3xl font-semibold text-[#e6ecf5]">
                {checklist?.counts.needed ?? 0}
              </p>
              <p className="mt-1 text-[11px] text-[#98a4b8]">
                Across {checklist?.groups.length ?? 0} mapped course(s)
              </p>
            </div>
            <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-5">
              <p className="text-xs text-[#98a4b8]">Owned / Purchased / Rented</p>
              <p className="mt-2 font-mono text-3xl font-semibold text-emerald-300">
                {(checklist?.counts.owned ?? 0) +
                  (checklist?.counts.purchased ?? 0) +
                  (checklist?.counts.rented ?? 0)}
              </p>
              <p className="mt-1 text-[11px] text-[#98a4b8]">Tracked inside your checklist</p>
            </div>
            <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-5">
              <p className="text-xs text-[#98a4b8]">Semester Requirements</p>
              <p className="mt-2 font-mono text-3xl font-semibold text-[#e6ecf5]">
                {reqs?.total_resources ?? 0}
              </p>
              <p className="mt-1 text-[11px] text-[#98a4b8]">
                {reqs?.mandatory.length ?? 0} mandatory · {reqs?.recommended.length ?? 0} rec ·{" "}
                {reqs?.optional.length ?? 0} opt
              </p>
            </div>
          </section>

          <section className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-6">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-[#e6ecf5]">Mandatory Requirements</h2>
                <Link href="/checklist" className="text-xs text-[#38bdf8] hover:underline">
                  Open checklist
                </Link>
              </div>
              {reqs && reqs.mandatory.length > 0 ? (
                <ul className="mt-4 space-y-3">
                  {reqs.mandatory.slice(0, 5).map((item) => (
                    <li
                      key={item.id}
                      className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-medium text-[#e6ecf5]">{item.title}</span>
                        {item.is_demo_seed && <DemoDataBanner compact />}
                      </div>
                      <p className="mt-1 text-[11px] text-[#98a4b8]">
                        {item.subject_code} · {item.resource_category.replace(/_/g, " ")}
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-xs text-[#98a4b8]">
                  No mandatory resources mapped for your current selection yet.
                </p>
              )}
            </div>

            <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-6">
              <h2 className="text-sm font-semibold text-[#e6ecf5]">Quick Academic Navigation</h2>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <Link
                  href="/academic/colleges"
                  className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs hover:border-[#38bdf8]/60"
                >
                  <p className="font-semibold text-[#e6ecf5]">Colleges</p>
                  <p className="mt-1 text-[#98a4b8]">Browse autonomous, state &amp; national models</p>
                </Link>
                <Link
                  href="/academic/subjects"
                  className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs hover:border-[#38bdf8]/60"
                >
                  <p className="font-semibold text-[#e6ecf5]">Subjects</p>
                  <p className="mt-1 text-[#98a4b8]">Search syllabus catalogue by branch &amp; sem</p>
                </Link>
                <Link
                  href="/academic/resources"
                  className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs hover:border-[#38bdf8]/60"
                >
                  <p className="font-semibold text-[#e6ecf5]">Resources</p>
                  <p className="mt-1 text-[#98a4b8]">Filter kits, textbooks, tools &amp; PPE</p>
                </Link>
                <Link
                  href="/checklist"
                  className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 text-xs hover:border-[#38bdf8]/60"
                >
                  <p className="font-semibold text-[#e6ecf5]">Checklist</p>
                  <p className="mt-1 text-[#98a4b8]">Track owned, rented &amp; needed items</p>
                </Link>
              </div>
            </div>
          </section>
        </>
      )}
    </main>
  );
}
