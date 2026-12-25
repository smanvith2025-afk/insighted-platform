"use client";

import { useCallback, useEffect, useState } from "react";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import { PaginationControls } from "@/components/pagination-controls";
import { StatusBadge } from "@/components/status-badge";
import {
  getCollegeDetailApi,
  listCollegesApi,
  type CollegeDetail,
  type CollegeSummary,
} from "@/lib/academic-api";
import { ApiError } from "@/lib/auth-api";

export default function CollegesPage() {
  const [colleges, setColleges] = useState<CollegeSummary[]>([]);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);

  const [q, setQ] = useState("");
  const [collegeType, setCollegeType] = useState("");
  const [stateFilter, setStateFilter] = useState("");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<CollegeDetail | null>(null);

  const loadColleges = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listCollegesApi({
        q: q.trim() || undefined,
        college_type: collegeType || undefined,
        state: stateFilter.trim() || undefined,
        page,
        page_size: 12,
      });
      setColleges(res.data);
      setTotal(res.meta.total ?? res.data.length);
      setTotalPages(res.meta.total_pages ?? 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load college catalogue.");
    } finally {
      setLoading(false);
    }
  }, [q, collegeType, stateFilter, page]);

  useEffect(() => {
    void loadColleges();
  }, [loadColleges]);

  const handleInspect = async (collegeId: string) => {
    try {
      setSelected(await getCollegeDetailApi(collegeId));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not load college details.");
    }
  };

  const hasDemo = colleges.some((c) => c.is_demo_seed);

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-6 px-6 py-10">
      <header className="border-b border-[var(--border-subtle)] pb-6">
        <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
          Academic Catalogue
        </p>
        <h1 className="mt-1 text-2xl font-semibold text-[var(--text-primary)]">
          Supported Engineering Colleges
        </h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Configurable multi-college architecture supporting autonomous, state university, and
          national institute curriculum models across India.
        </p>
      </header>

      {hasDemo && <DemoDataBanner />}

      <div className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:grid-cols-3">
        <input
          aria-label="Search colleges"
          placeholder="Search name, city, or system…"
          value={q}
          onChange={(e) => {
            setPage(1);
            setQ(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        />
        <input
          aria-label="Filter by state"
          placeholder="Filter by state (e.g., Karnataka)"
          value={stateFilter}
          onChange={(e) => {
            setPage(1);
            setStateFilter(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        />
        <select
          aria-label="Filter by college type"
          value={collegeType}
          onChange={(e) => {
            setPage(1);
            setCollegeType(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All college types</option>
          <option value="autonomous">Autonomous</option>
          <option value="state_university">State University</option>
          <option value="national_institute">National Institute</option>
          <option value="private_university">Private University</option>
          <option value="deemed">Deemed</option>
        </select>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
        >
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-[var(--text-secondary)]">Loading colleges…</p>
      ) : colleges.length === 0 ? (
        <EmptyState
          title="No colleges match your filters"
          description="Try clearing search filters or seeding the sample college archetypes."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {colleges.map((c) => (
            <article
              key={c.id}
              className="flex flex-col justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  {c.is_demo_seed && <DemoDataBanner compact />}
                  <StatusBadge
                    label={c.is_verified ? "Verified" : "Unverified"}
                    tone={c.is_verified ? "ok" : "neutral"}
                  />
                </div>
                <h2 className="mt-3 text-sm font-semibold text-[var(--text-primary)]">{c.name}</h2>
                <p className="mt-1 text-xs text-[var(--text-secondary)]">
                  {c.city}
                  {c.state ? `, ${c.state}` : ""} ·{" "}
                  {c.college_type ? c.college_type.replace(/_/g, " ") : "other"}
                </p>
                <p className="mt-2 font-mono text-[11px] text-[var(--text-secondary)]">
                  Version: {c.curriculum_version} · {c.branch_count} branches
                </p>
              </div>
              <button
                type="button"
                onClick={() => handleInspect(c.id)}
                className="mt-4 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] py-2 text-xs font-medium text-[var(--accent)] hover:border-[var(--accent)]/60"
              >
                View branches &amp; degrees
              </button>
            </article>
          ))}
        </div>
      )}

      <PaginationControls
        page={page}
        totalPages={totalPages}
        total={total}
        onPageChange={setPage}
      />

      {selected && (
        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-[var(--text-primary)]">{selected.name}</h2>
                {selected.is_demo_seed && <DemoDataBanner compact />}
              </div>
              <p className="mt-1 text-xs text-[var(--text-secondary)]">
                {selected.university_system || "Custom university structure"} · Domain:{" "}
                <span className="font-mono">{selected.email_domain || "—"}</span>
              </p>
            </div>
            <button
              type="button"
              onClick={() => setSelected(null)}
              className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              Close
            </button>
          </div>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div>
              <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                Mapped Branches ({selected.branches.length})
              </h3>
              <ul className="mt-2 space-y-1.5 text-xs text-[var(--text-secondary)]">
                {selected.branches.map((b) => (
                  <li key={b.id}>
                    <span className="font-mono text-[var(--accent)]">{b.code}</span> — {b.name}
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                Degree Programmes &amp; Versions
              </h3>
              <p className="mt-2 text-xs text-[var(--text-secondary)]">
                Degrees:{" "}
                {selected.degree_programmes.map((d) => d.code).join(", ") || "Not mapped yet"}
              </p>
              <p className="mt-1 font-mono text-[11px] text-[var(--text-secondary)]">
                Versions: {selected.curriculum_versions.join(", ") || selected.curriculum_version}
              </p>
            </div>
          </div>
        </section>
      )}
    </main>
  );
}
