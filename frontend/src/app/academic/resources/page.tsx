"use client";

import { useCallback, useEffect, useState } from "react";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import { PaginationControls } from "@/components/pagination-controls";
import { StatusBadge } from "@/components/status-badge";
import {
  listBranchesApi,
  listResourcesApi,
  type AcademicResourceItem,
  type BranchItem,
} from "@/lib/academic-api";
import { ApiError } from "@/lib/auth-api";

export default function ResourcesPage() {
  const [resources, setResources] = useState<AcademicResourceItem[]>([]);
  const [branches, setBranches] = useState<BranchItem[]>([]);

  const [q, setQ] = useState("");
  const [resourceCategory, setResourceCategory] = useState("");
  const [reqLevel, setReqLevel] = useState("");
  const [branchId, setBranchId] = useState("");
  const [semesterNo, setSemesterNo] = useState("");

  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listBranchesApi({ page_size: 100 })
      .then((b) => setBranches(b.data))
      .catch(() => null);
  }, []);

  const loadResources = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listResourcesApi({
        q: q.trim() || undefined,
        resource_category: resourceCategory || undefined,
        requirement_level: reqLevel || undefined,
        branch_id: branchId || undefined,
        semester_number: semesterNo || undefined,
        page,
        page_size: 15,
      });
      setResources(res.data);
      setTotal(res.meta.total ?? res.data.length);
      setTotalPages(res.meta.total_pages ?? 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load academic resources.");
    } finally {
      setLoading(false);
    }
  }, [q, resourceCategory, reqLevel, branchId, semesterNo, page]);

  useEffect(() => {
    void loadResources();
  }, [loadResources]);

  const hasDemo = resources.some((r) => r.is_demo_seed);

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-6 px-6 py-10">
      <header className="border-b border-[var(--border-subtle)] pb-6">
        <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
          Academic Resource Catalogue
        </p>
        <h1 className="mt-1 text-2xl font-semibold text-[var(--text-primary)]">
          Equipment &amp; Resource Requirements
        </h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Categorized textbooks, kits, tools, calculators, software, and lab safety gear with
          explicit academic rationale. (Product &amp; live pricing links arrive in Phase 4.)
        </p>
      </header>

      {hasDemo && <DemoDataBanner />}

      <div className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:grid-cols-2 lg:grid-cols-5">
        <input
          aria-label="Search resources"
          placeholder="Search resources…"
          value={q}
          onChange={(e) => {
            setPage(1);
            setQ(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        />
        <select
          aria-label="Filter by resource category"
          value={resourceCategory}
          onChange={(e) => {
            setPage(1);
            setResourceCategory(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All resource types</option>
          <option value="textbook">Textbook</option>
          <option value="computing">Computing</option>
          <option value="electronics_kit">Electronics Kit</option>
          <option value="tool">Tool</option>
          <option value="safety_gear">Safety Gear</option>
          <option value="software">Software</option>
          <option value="lab_manual">Lab Manual</option>
          <option value="calculator">Calculator</option>
          <option value="general">General</option>
        </select>
        <select
          aria-label="Filter by requirement level"
          value={reqLevel}
          onChange={(e) => {
            setPage(1);
            setReqLevel(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All priority levels</option>
          <option value="mandatory">Mandatory</option>
          <option value="recommended">Recommended</option>
          <option value="optional">Optional</option>
        </select>
        <select
          aria-label="Filter by branch"
          value={branchId}
          onChange={(e) => {
            setPage(1);
            setBranchId(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All branches</option>
          {branches.map((b) => (
            <option key={b.id} value={b.id}>
              {b.code} — {b.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by semester"
          value={semesterNo}
          onChange={(e) => {
            setPage(1);
            setSemesterNo(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All semesters</option>
          {Array.from({ length: 10 }, (_, idx) => idx + 1).map((n) => (
            <option key={n} value={n}>
              Semester {n}
            </option>
          ))}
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
        <p className="text-sm text-[var(--text-secondary)]">Loading resources…</p>
      ) : resources.length === 0 ? (
        <EmptyState
          title="No academic resources matched"
          description="Clear a filter or search with a broader engineering keyword."
        />
      ) : (
        <div className="space-y-3">
          {resources.map((item) => (
            <article
              key={item.id}
              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge
                    label={item.requirement_level}
                    tone={item.requirement_level === "mandatory" ? "ok" : "neutral"}
                  />
                  <span className="rounded bg-[#171d2a] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">
                    {item.resource_category.replace(/_/g, " ")}
                  </span>
                  {item.is_demo_seed && <DemoDataBanner compact />}
                </div>
                <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                  {item.branch_code} · Sem {item.semester_number} · {item.subject_code}
                </span>
              </div>
              <h2 className="mt-2.5 text-sm font-semibold text-[var(--text-primary)]">{item.title}</h2>
              <p className="mt-1 text-[var(--text-secondary)]">{item.academic_rationale}</p>
              <p className="mt-2 text-[11px] text-[var(--text-secondary)]">
                {item.college_name} · {item.subject_title}
              </p>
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
    </main>
  );
}
