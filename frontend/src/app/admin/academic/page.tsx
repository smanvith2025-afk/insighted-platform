"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth-provider";
import { adminCreateCollegeApi, adminImportCurriculumApi } from "@/lib/academic-api";
import { ApiError } from "@/lib/auth-api";

export default function AdminAcademicPage() {
  const { user, loading: authLoading } = useAuth();
  const isAdmin = user?.role === "college_admin" || user?.role === "platform_admin";
  const isPlatformAdmin = user?.role === "platform_admin";

  const [colName, setColName] = useState("");
  const [colCity, setColCity] = useState("");
  const [colState, setColState] = useState("");
  const [colType, setColType] = useState("autonomous");
  const [colDomain, setColDomain] = useState("");
  const [colDemo, setColDemo] = useState(false);

  const [importJson, setImportJson] = useState("");
  const [dryRun, setDryRun] = useState(true);

  const [error, setError] = useState<string | null>(null);
  const [errorDetails, setErrorDetails] = useState<
    Array<{ field: string; code: string; message: string }>
  >([]);
  const [notice, setNotice] = useState<string | null>(null);

  const handleCreateCollege = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setErrorDetails([]);
    setNotice(null);
    try {
      const created = await adminCreateCollegeApi({
        name: colName.trim(),
        city: colCity.trim(),
        state: colState.trim() || undefined,
        college_type: colType,
        email_domain: colDomain.trim() || undefined,
        is_demo_seed: colDemo,
      });
      setNotice(`College created: ${created.name} (ID: ${created.id}).`);
      setColName("");
      setColCity("");
      setColState("");
      setColDomain("");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not create college.");
    }
  };

  const handleImportCurriculum = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setErrorDetails([]);
    setNotice(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(importJson);
    } catch {
      setError("Invalid JSON syntax. Please check your curriculum payload.");
      return;
    }
    try {
      const res = await adminImportCurriculumApi(parsed, dryRun);
      setNotice(
        `${res.dry_run ? "Dry-run valid" : "Import committed"}: ` +
          `${res.subjects_created} subject(s), ${res.courses_created} course(s), ` +
          `${res.resources_created} resource(s).`,
      );
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
        setErrorDetails(err.fieldErrors);
      } else {
        setError("Curriculum import failed.");
      }
    }
  };

  if (authLoading) {
    return (
      <main id="main-content" className="mx-auto max-w-5xl px-6 py-12">
        <p className="text-sm text-[#98a4b8]">Checking permissions…</p>
      </main>
    );
  }

  if (!user || !isAdmin) {
    return (
      <main id="main-content" className="mx-auto max-w-md px-6 py-16 text-center">
        <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-8">
          <h1 className="text-xl font-semibold text-[#e6ecf5]">Admin access required</h1>
          <p className="mt-2 text-xs text-[#98a4b8]">
            Academic administration and curriculum import require college_admin or platform_admin
            privileges.
          </p>
          <Link
            href="/dashboard"
            className="mt-5 inline-block rounded-lg border border-[#232b3b] px-4 py-2 text-xs text-[#e6ecf5]"
          >
            Back to dashboard
          </Link>
        </div>
      </main>
    );
  }

  return (
    <main id="main-content" className="mx-auto max-w-5xl space-y-6 px-6 py-10">
      <header className="border-b border-[#232b3b] pb-6">
        <p className="font-mono text-xs font-semibold tracking-widest text-[#38bdf8] uppercase">
          Academic Administration
        </p>
        <h1 className="mt-1 text-2xl font-semibold text-[#e6ecf5]">
          Manage Colleges &amp; Curriculum Imports
        </h1>
        <p className="mt-1 text-xs text-[#98a4b8]">
          All writes are audit-logged. Curriculum imports run transactionally with dry-run support
          and rollback on any invalid entry.
        </p>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
        >
          <p>{error}</p>
          {errorDetails.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-[11px]">
              {errorDetails.map((d, idx) => (
                <li key={idx}>
                  <span className="font-mono">{d.field}</span>: {d.message}
                </li>
              ))}
            </ul>
          )}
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

      {isPlatformAdmin && (
        <section className="rounded-xl border border-[#232b3b] bg-[#121721] p-6">
          <h2 className="text-base font-semibold text-[#e6ecf5]">
            Add College (platform_admin only)
          </h2>
          <form onSubmit={handleCreateCollege} className="mt-4 grid gap-3 sm:grid-cols-2">
            <input
              required
              placeholder="College name"
              value={colName}
              onChange={(e) => setColName(e.target.value)}
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            />
            <input
              required
              placeholder="City"
              value={colCity}
              onChange={(e) => setColCity(e.target.value)}
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            />
            <input
              placeholder="State"
              value={colState}
              onChange={(e) => setColState(e.target.value)}
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            />
            <select
              value={colType}
              onChange={(e) => setColType(e.target.value)}
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            >
              <option value="autonomous">Autonomous</option>
              <option value="state_university">State University</option>
              <option value="national_institute">National Institute</option>
              <option value="private_university">Private University</option>
              <option value="deemed">Deemed</option>
              <option value="other">Other</option>
            </select>
            <input
              placeholder="Official email domain (e.g., college.ac.in)"
              value={colDomain}
              onChange={(e) => setColDomain(e.target.value)}
              className="rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            />
            <label className="flex items-center gap-2 text-xs text-[#98a4b8]">
              <input
                type="checkbox"
                checked={colDemo}
                onChange={(e) => setColDemo(e.target.checked)}
                className="accent-[#38bdf8]"
              />
              Mark as sample/demo seed (unverified)
            </label>
            <div className="sm:col-span-2">
              <button
                type="submit"
                className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14]"
              >
                Create college
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="rounded-xl border border-[#232b3b] bg-[#121721] p-6">
        <h2 className="text-base font-semibold text-[#e6ecf5]">
          Transactional JSON Curriculum Import
        </h2>
        <p className="mt-1 text-xs text-[#98a4b8]">
          Submit a JSON object containing <code>college_id</code>,{" "}
          <code>curriculum_version</code>, <code>is_demo_seed</code>, and <code>entries</code>.
          Dry-run validates every reference without writing rows.
        </p>
        <form onSubmit={handleImportCurriculum} className="mt-4 space-y-3">
          <textarea
            required
            rows={10}
            value={importJson}
            onChange={(e) => setImportJson(e.target.value)}
            placeholder='{"college_id":"...","curriculum_version":"2026-v1","is_demo_seed":false,"entries":[...]}'
            className="w-full rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3 font-mono text-xs text-[#e6ecf5]"
          />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs text-[#98a4b8]">
              <input
                type="checkbox"
                checked={dryRun}
                onChange={(e) => setDryRun(e.target.checked)}
                className="accent-[#38bdf8]"
              />
              Dry run (validate only, rollback without persisting)
            </label>
            <button
              type="submit"
              className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14]"
            >
              {dryRun ? "Validate JSON (dry run)" : "Import curriculum"}
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}
