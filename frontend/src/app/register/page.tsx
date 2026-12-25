"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ApiError, registerApi } from "@/lib/auth-api";

export default function RegisterPage() {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [dpdpConsent, setDpdpConsent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (fullName.trim().length < 2) {
      setError("Please enter your full name (at least 2 characters).");
      return;
    }
    if (password.length < 10) {
      setError("Password must be at least 10 characters long.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    if (!dpdpConsent) {
      setError("Explicit DPDP Act privacy consent is required to register.");
      return;
    }

    setSubmitting(true);
    try {
      await registerApi({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        dpdp_consent: true,
      });
      setSuccess("Account created successfully. Redirecting to sign in…");
      setTimeout(() => router.push("/login"), 800);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Unable to create account right now.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main id="main-content" className="mx-auto max-w-md px-6 py-14">
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-7">
        <p className="font-mono text-xs font-semibold tracking-widest text-[var(--accent)] uppercase">
          Student Account
        </p>
        <h1 className="mt-2 text-2xl font-semibold text-[var(--text-primary)]">Create your InsightEd account</h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Privacy-first registration under DPDP Act 2023. No phone number or Aadhaar required.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-5 rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
          >
            {error}
          </div>
        )}
        {success && (
          <div
            role="status"
            className="mt-5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200"
          >
            {success}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
          <div>
            <label htmlFor="fullName" className="block text-xs font-medium text-[var(--text-primary)]">
              Full name
            </label>
            <input
              id="fullName"
              name="fullName"
              type="text"
              autoComplete="name"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
              placeholder="Aarav Sharma"
            />
          </div>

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

          <div>
            <label htmlFor="password" className="block text-xs font-medium text-[var(--text-primary)]">
              Password
            </label>
            <input
              id="password"
              name="password"
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
              placeholder="At least 10 characters"
            />
          </div>

          <div>
            <label htmlFor="confirmPassword" className="block text-xs font-medium text-[var(--text-primary)]">
              Confirm password
            </label>
            <input
              id="confirmPassword"
              name="confirmPassword"
              type="password"
              autoComplete="new-password"
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
              placeholder="Re-enter password"
            />
          </div>

          <label className="flex cursor-pointer items-start gap-2.5 pt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
            <input
              id="dpdpConsent"
              name="dpdpConsent"
              type="checkbox"
              checked={dpdpConsent}
              onChange={(e) => setDpdpConsent(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-[var(--border-subtle)] bg-[var(--bg-canvas)] accent-[var(--accent)]"
            />
            <span>
              I consent to InsightEd processing my account details solely for academic resource
              recommendations and verification under the DPDP Act 2023. I may erase my data at any
              time from Profile settings.
            </span>
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2.5 text-sm font-semibold text-[var(--btn-primary-ink)] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Creating account…" : "Create account"}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-[var(--text-secondary)]">
          Already have an account?{" "}
          <Link href="/login" className="font-medium text-[var(--accent)] hover:underline">
            Sign in
          </Link>
        </p>
      </div>
    </main>
  );
}
