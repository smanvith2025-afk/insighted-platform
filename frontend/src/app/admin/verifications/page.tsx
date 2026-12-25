"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import {
  ApiError,
  decideAdminVerificationApi,
  fetchAdminVerificationDocumentBlob,
  listAdminVerificationsApi,
  type AdminVerificationItem,
} from "@/lib/auth-api";

export default function AdminVerificationsPage() {
  const { user, loading: authLoading } = useAuth();
  const [items, setItems] = useState<AdminVerificationItem[]>([]);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewMime, setPreviewMime] = useState<string | null>(null);

  const isAdmin = user?.role === "college_admin" || user?.role === "platform_admin";

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setItems(await listAdminVerificationsApi(statusFilter));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load verification queue.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    if (!authLoading && isAdmin) {
      void loadQueue();
    } else if (!authLoading) {
      setLoading(false);
    }
  }, [authLoading, isAdmin, loadQueue]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const handlePreview = async (requestId: string) => {
    setError(null);
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
    }
    try {
      const blob = await fetchAdminVerificationDocumentBlob(requestId);
      setPreviewMime(blob.type);
      setPreviewUrl(URL.createObjectURL(blob));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not load verification document.");
    }
  };

  const handleDecide = async (requestId: string, decision: "approved" | "rejected") => {
    setError(null);
    setNotice(null);
    try {
      await decideAdminVerificationApi(requestId, decision);
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
        setPreviewUrl(null);
      }
      setNotice(`Request ${decision}. Encrypted ID document was purged immediately.`);
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to record decision.");
    }
  };

  if (authLoading || loading) {
    return (
      <main id="main-content" className="mx-auto max-w-5xl px-6 py-12">
        <p className="text-sm text-[var(--text-secondary)]">Loading verification queue…</p>
      </main>
    );
  }

  if (!user || !isAdmin) {
    return (
      <main id="main-content" className="mx-auto max-w-md px-6 py-16 text-center">
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8">
          <h1 className="text-xl font-semibold text-[var(--text-primary)]">Admin access required</h1>
          <p className="mt-2 text-xs text-[var(--text-secondary)]">
            This queue is restricted to college and platform administrators.
          </p>
          <Link
            href="/profile"
            className="mt-5 inline-block rounded-lg border border-[var(--border-subtle)] px-4 py-2 text-xs text-[var(--text-primary)]"
          >
            Back to profile
          </Link>
        </div>
      </main>
    );
  }

  return (
    <main id="main-content" className="mx-auto max-w-5xl space-y-6 px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-6">
        <div>
          <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
            DPDP Moderated Queue
          </p>
          <h1 className="mt-1 text-2xl font-semibold text-[var(--text-primary)]">
            Student ID Verification Review
          </h1>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            Every document preview is audit-logged. Approving or rejecting deletes the encrypted
            file immediately.
          </p>
        </div>
        <select
          aria-label="Filter verification status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs text-[var(--text-primary)]"
        >
          <option value="pending">Pending</option>
          <option value="approved">Approved</option>
          <option value="rejected">Rejected</option>
          <option value="expired">Expired</option>
          <option value="all">All</option>
        </select>
      </header>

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

      {items.length === 0 ? (
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-10 text-center text-xs text-[var(--text-secondary)]">
          No verification requests found for status &ldquo;{statusFilter}&rdquo;.
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <div
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5"
            >
              <div className="space-y-1 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-[var(--text-primary)]">
                    {item.user_full_name || item.user_email}
                  </span>
                  <StatusBadge
                    label={item.status}
                    tone={
                      item.status === "approved"
                        ? "ok"
                        : item.status === "rejected"
                          ? "error"
                          : "neutral"
                    }
                  />
                </div>
                <p className="text-[var(--text-secondary)]">{item.user_email}</p>
                <p className="font-mono text-[11px] text-[var(--text-secondary)]">
                  College: {item.college_id} · File retained:{" "}
                  {item.document_retained ? "yes (encrypted)" : "purged"}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {item.document_retained && (
                  <button
                    type="button"
                    onClick={() => handlePreview(item.id)}
                    className="rounded border border-[var(--border-subtle)] bg-[#171d2a] px-3 py-1.5 text-xs text-[var(--accent)]"
                  >
                    Preview document
                  </button>
                )}
                {item.status === "pending" && (
                  <>
                    <button
                      type="button"
                      onClick={() => handleDecide(item.id, "approved")}
                      className="rounded bg-emerald-500/20 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30"
                    >
                      Approve &amp; purge
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDecide(item.id, "rejected")}
                      className="rounded bg-red-500/20 px-3 py-1.5 text-xs font-semibold text-red-200 hover:bg-red-500/30"
                    >
                      Reject &amp; purge
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {previewUrl && (
        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-xs font-medium text-[var(--text-primary)]">
              Ephemeral decrypted preview (no-store)
            </span>
            <button
              type="button"
              onClick={() => {
                URL.revokeObjectURL(previewUrl);
                setPreviewUrl(null);
              }}
              className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              Close preview
            </button>
          </div>
          {previewMime === "application/pdf" ? (
            <iframe
              src={previewUrl}
              title="Student ID PDF preview"
              className="h-96 w-full rounded border border-[var(--border-subtle)]"
            />
          ) : (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={previewUrl}
              alt="Student ID verification preview"
              className="max-h-96 rounded border border-[var(--border-subtle)] object-contain"
            />
          )}
        </section>
      )}
    </main>
  );
}
