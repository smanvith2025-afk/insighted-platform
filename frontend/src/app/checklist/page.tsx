"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import { StatusBadge } from "@/components/status-badge";
import {
  getChecklistApi,
  syncChecklistApi,
  updateChecklistItemApi,
  type ChecklistResponse,
  type ChecklistStatus,
} from "@/lib/academic-api";
import { ApiError } from "@/lib/auth-api";

const STATUS_OPTIONS: ChecklistStatus[] = [
  "needed",
  "owned",
  "planned",
  "rented",
  "purchased",
  "skipped",
];

export default function ChecklistPage() {
  const { user, loading: authLoading } = useAuth();
  const [checklist, setChecklist] = useState<ChecklistResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadChecklist = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setChecklist(await getChecklistApi());
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load checklist.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!authLoading && user) {
      void loadChecklist();
    } else if (!authLoading) {
      setLoading(false);
    }
  }, [authLoading, user, loadChecklist]);

  const handleSync = async () => {
    setSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const res = await syncChecklistApi();
      setNotice(`Checklist synced (${res.added} new item(s) added, ${res.total} total).`);
      await loadChecklist();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not sync checklist.");
    } finally {
      setSyncing(false);
    }
  };

  const handleStatusChange = async (itemId: string, nextStatus: ChecklistStatus) => {
    setUpdatingId(itemId);
    setError(null);
    try {
      await updateChecklistItemApi(itemId, nextStatus);
      await loadChecklist();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to update checklist item.");
    } finally {
      setUpdatingId(null);
    }
  };

  if (authLoading || loading) {
    return (
      <main id="main-content" className="mx-auto max-w-5xl px-6 py-12">
        <p className="text-sm text-[#98a4b8]">Loading semester checklist…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main id="main-content" className="mx-auto max-w-lg px-6 py-16">
        <EmptyState
          title="Sign in required"
          description="Sign in to track mandatory and recommended equipment for your current semester."
          actionLabel="Sign in"
          actionHref="/login"
        />
      </main>
    );
  }

  return (
    <main id="main-content" className="mx-auto max-w-5xl space-y-6 px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[#232b3b] pb-6">
        <div>
          <p className="font-mono text-xs font-semibold tracking-widest text-[#38bdf8] uppercase">
            Semester Checklist
          </p>
          <h1 className="mt-1 text-2xl font-semibold text-[#e6ecf5]">
            Equipment &amp; Resource Readiness
          </h1>
          <p className="mt-1 text-xs text-[#98a4b8]">
            {checklist?.counts.readiness_pct ?? 0}% mandatory readiness ·{" "}
            {checklist?.counts.mandatory_ready ?? 0}/{checklist?.counts.mandatory_total ?? 0}{" "}
            mandatory items covered
          </p>
        </div>
        <button
          type="button"
          disabled={syncing}
          onClick={handleSync}
          className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14] disabled:opacity-60"
        >
          {syncing ? "Syncing…" : "Sync from profile"}
        </button>
      </header>

      {checklist?.has_demo_items && <DemoDataBanner />}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200"
        >
          {notice}
        </div>
      )}

      {!checklist || checklist.groups.length === 0 ? (
        <EmptyState
          title="Your checklist is empty"
          description="Complete academic onboarding (college, branch, semester) and click 'Sync from profile' to populate course requirements."
          actionLabel="Open onboarding"
          actionHref="/onboarding"
        />
      ) : (
        <div className="space-y-5">
          {checklist.groups.map((group) => (
            <section
              key={group.course_id}
              className="rounded-xl border border-[#232b3b] bg-[#121721] p-5"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[#232b3b] pb-3">
                <div>
                  <span className="font-mono text-xs text-[#38bdf8]">{group.subject_code}</span>
                  <h2 className="text-sm font-semibold text-[#e6ecf5]">{group.subject_title}</h2>
                </div>
                <div className="flex items-center gap-2">
                  {group.has_demo_items && <DemoDataBanner compact />}
                  <span className="font-mono text-[11px] text-[#98a4b8]">
                    Sem {group.semester_number}
                  </span>
                </div>
              </div>
              <ul className="divide-y divide-[#232b3b]">
                {group.items.map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs"
                  >
                    <div className="max-w-xl">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium text-[#e6ecf5]">{item.title}</span>
                        <StatusBadge
                          label={item.requirement_level}
                          tone={item.requirement_level === "mandatory" ? "ok" : "neutral"}
                        />
                      </div>
                      <p className="mt-1 text-[11px] text-[#98a4b8]">{item.academic_rationale}</p>
                    </div>
                    <select
                      aria-label={`Status for ${item.title}`}
                      disabled={updatingId === item.id}
                      value={item.status}
                      onChange={(e) =>
                        handleStatusChange(item.id, e.target.value as ChecklistStatus)
                      }
                      className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-1.5 text-xs capitalize text-[#e6ecf5]"
                    >
                      {STATUS_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </main>
  );
}
