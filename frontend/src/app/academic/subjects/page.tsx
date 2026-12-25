"use client";

import { useCallback, useEffect, useState } from "react";
import { DemoDataBanner } from "@/components/demo-data-banner";
import { EmptyState } from "@/components/empty-state";
import { PaginationControls } from "@/components/pagination-controls";
import {
  listBranchesApi,
  listCollegesApi,
  listSubjectsApi,
  type BranchItem,
  type CollegeSummary,
  type SubjectItem,
} from "@/lib/academic-api";
import { ApiError } from "@/lib/auth-api";

export default function SubjectsPage() {
  const [subjects, setSubjects] = useState<SubjectItem[]>([]);
  const [colleges, setColleges] = useState<CollegeSummary[]>([]);
  const [branches, setBranches] = useState<BranchItem[]>([]);

  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [collegeId, setCollegeId] = useState("");
  const [branchId, setBranchId] = useState("");
  const [semesterNo, setSemesterNo] = useState("");

  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([listCollegesApi({ page_size: 100 }), listBranchesApi({ page_size: 100 })])
      .then(([c, b]) => {
        setColleges(c.data);
        setBranches(b.data);
      })
      .catch(() => null);
  }, []);

  const loadSubjects = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listSubjectsApi({
        q: q.trim() || undefined,
        category: category || undefined,
        college_id: collegeId || undefined,
        branch_id: branchId || undefined,
        semester_number: semesterNo || undefined,
        page,
        page_size: 15,
      });
      setSubjects(res.data);
      setTotal(res.meta.total ?? res.data.length);
      setTotalPages(res.meta.total_pages ?? 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load subjects.");
    } finally {
      setLoading(false);
    }
  }, [q, category, collegeId, branchId, semesterNo, page]);

  useEffect(() => {
    void loadSubjects();
  }, [loadSubjects]);

  const hasDemo = subjects.some((s) => s.is_demo_seed);

  return (
    <main id="main-content" className="mx-auto max-w-6xl space-y-6 px-6 py-10">
      <header className="border-b border-[var(--border-subtle)] pb-6">
        <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
          Subject Catalogue
        </p>
        <h1 className="mt-1 text-2xl font-semibold text-[var(--text-primary)]">Browse Subjects &amp; Labs</h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Trigram fuzzy search across theory, laboratory, project, and elective subjects.
        </p>
      </header>

      {hasDemo && <DemoDataBanner />}

      <div className="grid gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:grid-cols-2 lg:grid-cols-5">
        <input
          aria-label="Search subjects"
          placeholder="Search title or code…"
          value={q}
          onChange={(e) => {
            setPage(1);
            setQ(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        />
        <select
          aria-label="Filter by category"
          value={category}
          onChange={(e) => {
            setPage(1);
            setCategory(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All categories</option>
          <option value="theory">Theory</option>
          <option value="lab">Lab</option>
          <option value="project">Project</option>
          <option value="elective">Elective</option>
        </select>
        <select
          aria-label="Filter by college"
          value={collegeId}
          onChange={(e) => {
            setPage(1);
            setCollegeId(e.target.value);
          }}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">All colleges</option>
          {colleges.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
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
        <p className="text-sm text-[var(--text-secondary)]">Searching subjects…</p>
      ) : subjects.length === 0 ? (
        <EmptyState
          title="No subjects found"
          description="Try broadening your search keyword or clearing college/branch filters."
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)] uppercase">
              <tr>
                <th className="px-4 py-3">Code</th>
                <th className="px-4 py-3">Subject Title</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Credits</th>
                <th className="px-4 py-3">Provenance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]">
              {subjects.map((s) => (
                <tr key={s.id} className="hover:bg-[#171d2a]/60">
                  <td className="px-4 py-3 font-mono text-[var(--accent)]">{s.code}</td>
                  <td className="px-4 py-3 font-medium text-[var(--text-primary)]">{s.title}</td>
                  <td className="px-4 py-3 capitalize text-[var(--text-secondary)]">{s.category}</td>
                  <td className="px-4 py-3 font-mono text-[var(--text-secondary)]">{s.credits ?? "—"}</td>
                  <td className="px-4 py-3">
                    {s.is_demo_seed ? (
                      <DemoDataBanner compact />
                    ) : (
                      <span className="text-emerald-300">Curated</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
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
