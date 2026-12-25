"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ApiError, requestPasswordResetApi } from "@/lib/auth-api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    if (!email.trim()) {
      setError("Please enter your email address.");
      return;
    }

    setSubmitting(true);
    try {
      const data = await requestPasswordResetApi(email.trim());
      setMessage(data.message);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Unable to process request right now.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main id="main-content" className="mx-auto max-w-md px-6 py-14">
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-7">
        <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
          Account Recovery
        </p>
        <h1 className="mt-2 text-2xl font-semibold text-[var(--text-primary)]">Reset your password</h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Enter your email address. For your privacy, we return the same confirmation whether or not
          an account exists.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-5 rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
          >
            {error}
          </div>
        )}
        {message && (
          <div
            role="status"
            className="mt-5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200"
          >
            {message}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
          <div>
            <label htmlFor="email" className="block text-xs font-medium text-[var(--text-primary)]">
              Email address
            </label>
            <input
              id="email"
              name="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
              placeholder="student@college.ac.in"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2.5 text-sm font-semibold text-[var(--btn-primary-ink)] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Sending…" : "Send reset link"}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-[var(--text-secondary)]">
          Remembered your password?{" "}
          <Link href="/login" className="font-medium text-[var(--accent)] hover:underline">
            Back to sign in
          </Link>
        </p>
      </div>
    </main>
  );
}
