"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";
import { listCollegesApi, type CollegeSummary } from "@/lib/academic-api";
import {
  ApiError,
  changePasswordApi,
  confirmEmailOtpApi,
  deleteProfileApi,
  getProfileApi,
  getSessionsApi,
  getVerificationStatusApi,
  requestEmailOtpApi,
  revokeSessionApi,
  updateProfileApi,
  uploadIdVerificationApi,
  type ProfileBundle,
  type SessionItem,
  type VerificationStatus,
} from "@/lib/auth-api";

export default function ProfilePage() {
  const router = useRouter();
  const { user, loading: authLoading, setUser, logoutAll } = useAuth();

  const [bundle, setBundle] = useState<ProfileBundle | null>(null);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [verifStatus, setVerifStatus] = useState<VerificationStatus | null>(null);
  const [colleges, setColleges] = useState<CollegeSummary[]>([]);
  const [loadingData, setLoadingData] = useState(true);
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  // Profile form fields
  const [fullName, setFullName] = useState("");
  const [semester, setSemester] = useState("");
  const [gradYear, setGradYear] = useState("");
  const [budgetInr, setBudgetInr] = useState("0.00");
  const [bio, setBio] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);

  // Password change fields
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [changingPwd, setChangingPwd] = useState(false);

  // Email OTP fields
  const [collegeId, setCollegeId] = useState("");
  const [instEmail, setInstEmail] = useState("");
  const [otpCode, setOtpCode] = useState("");

  // ID upload fields
  const [idCollegeId, setIdCollegeId] = useState("");
  const [idNumber, setIdNumber] = useState("");
  const [idFile, setIdFile] = useState<File | null>(null);

  // DPDP erasure fields
  const [deletePassword, setDeletePassword] = useState("");
  const [confirmDeleteChecked, setConfirmDeleteChecked] = useState(false);

  const loadAll = useCallback(async () => {
    setLoadingData(true);
    try {
      const [prof, sess, verif, colList] = await Promise.all([
        getProfileApi(),
        getSessionsApi(),
        getVerificationStatusApi(),
        listCollegesApi({ page_size: 100 }).catch(() => ({ data: [], meta: {} })),
      ]);
      setBundle(prof);
      setUser(prof.user);
      setSessions(sess);
      setVerifStatus(verif);
      setColleges(colList.data);

      setFullName(prof.user.full_name ?? "");
      setSemester(prof.profile.current_semester ? String(prof.profile.current_semester) : "");
      setGradYear(prof.profile.graduation_year ? String(prof.profile.graduation_year) : "");
      setBudgetInr(prof.profile.semester_budget_inr ?? "0.00");
      setBio(prof.profile.bio ?? "");
      if (prof.profile.college_id) {
        setCollegeId(prof.profile.college_id);
        setIdCollegeId(prof.profile.college_id);
      }
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Failed to load profile information.",
      });
    } finally {
      setLoadingData(false);
    }
  }, [setUser]);

  useEffect(() => {
    if (!authLoading && user) {
      void loadAll();
    } else if (!authLoading && !user) {
      setLoadingData(false);
    }
  }, [authLoading, user, loadAll]);

  const handleSaveProfile = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    setSavingProfile(true);
    try {
      const updated = await updateProfileApi({
        full_name: fullName.trim() || undefined,
        current_semester: semester ? Number(semester) : null,
        graduation_year: gradYear ? Number(gradYear) : null,
        semester_budget_inr: budgetInr || "0.00",
        bio: bio.trim() || null,
      });
      setBundle(updated);
      setUser(updated.user);
      setNotice({ tone: "ok", text: "Profile updated successfully." });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Could not update profile.",
      });
    } finally {
      setSavingProfile(false);
    }
  };

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    setChangingPwd(true);
    try {
      const res = await changePasswordApi(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setNotice({ tone: "ok", text: res.message });
      setSessions(await getSessionsApi());
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Could not update password.",
      });
    } finally {
      setChangingPwd(false);
    }
  };

  const handleRevokeSession = async (sessionId: string) => {
    setNotice(null);
    try {
      await revokeSessionApi(sessionId);
      setSessions(await getSessionsApi());
      setNotice({ tone: "ok", text: "Session revoked." });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Could not revoke session.",
      });
    }
  };

  const handleRequestOtp = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    try {
      const res = await requestEmailOtpApi(collegeId.trim(), instEmail.trim());
      setNotice({ tone: "ok", text: res.message });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Could not send verification OTP.",
      });
    }
  };

  const handleConfirmOtp = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    try {
      const status = await confirmEmailOtpApi(otpCode.trim());
      setVerifStatus(status);
      setOtpCode("");
      await loadAll();
      setNotice({ tone: "ok", text: "Institutional email verified!" });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Invalid verification OTP.",
      });
    }
  };

  const handleUploadId = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    if (!idFile) {
      setNotice({ tone: "err", text: "Select a JPEG, PNG, or PDF ID file (max 5 MB)." });
      return;
    }
    try {
      await uploadIdVerificationApi({
        collegeId: idCollegeId.trim(),
        idNumber: idNumber.trim(),
        file: idFile,
      });
      setIdNumber("");
      setIdFile(null);
      setVerifStatus(await getVerificationStatusApi());
      setNotice({
        tone: "ok",
        text: "Encrypted ID submitted for review. File will be purged immediately after decision.",
      });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "ID upload failed.",
      });
    }
  };

  const handleEraseAccount = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    if (!confirmDeleteChecked || !deletePassword) {
      setNotice({
        tone: "err",
        text: "Check the confirmation box and enter your password to erase your account.",
      });
      return;
    }
    try {
      await deleteProfileApi(deletePassword);
      setUser(null);
      router.push("/login");
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof ApiError ? err.detail : "Could not erase account.",
      });
    }
  };

  if (authLoading || loadingData) {
    return (
      <main id="main-content" className="mx-auto max-w-4xl px-6 py-12">
        <p className="text-sm text-[var(--text-secondary)]">Loading profile…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main id="main-content" className="mx-auto max-w-md px-6 py-16 text-center">
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8">
          <h1 className="text-xl font-semibold text-[var(--text-primary)]">Sign in required</h1>
          <p className="mt-2 text-xs text-[var(--text-secondary)]">
            Please sign in to manage your profile, sessions, and student verification.
          </p>
          <Link
            href="/login"
            className="mt-5 inline-block rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 text-xs font-semibold text-[var(--btn-primary-ink)]"
          >
            Go to sign in
          </Link>
        </div>
      </main>
    );
  }

  return (
    <main id="main-content" className="mx-auto max-w-4xl space-y-6 px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-6">
        <div>
          <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Profile &amp; Account Security</h1>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            {user.email} · Role: <span className="font-mono text-[var(--text-primary)]">{user.role}</span>
          </p>
        </div>
        <StatusBadge
          label={user.verification_status.replace(/_/g, " ")}
          tone={
            user.verification_status === "email_verified" ||
            user.verification_status === "id_verified"
              ? "ok"
              : "neutral"
          }
        />
      </header>

      {notice && (
        <div
          role={notice.tone === "err" ? "alert" : "status"}
          className={`rounded-lg border px-4 py-3 text-xs ${
            notice.tone === "err"
              ? "border-red-500/40 bg-red-500/10 text-red-200"
              : "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* Profile Editor */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">Student Profile</h2>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Need to change college, branch, degree, or academic year?{" "}
          <Link href="/onboarding" className="text-[var(--accent)] hover:underline">
            Update academic onboarding
          </Link>
          .
        </p>
        <form onSubmit={handleSaveProfile} className="mt-4 grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="profFullName" className="block text-xs font-medium text-[var(--text-primary)]">
              Full name
            </label>
            <input
              id="profFullName"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            />
          </div>
          <div>
            <label htmlFor="profBudget" className="block text-xs font-medium text-[var(--text-primary)]">
              Semester budget (INR)
            </label>
            <input
              id="profBudget"
              type="number"
              min="0"
              step="0.01"
              value={budgetInr}
              onChange={(e) => setBudgetInr(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            />
          </div>
          <div>
            <label htmlFor="profSem" className="block text-xs font-medium text-[var(--text-primary)]">
              Current semester (1–10)
            </label>
            <input
              id="profSem"
              type="number"
              min="1"
              max="10"
              value={semester}
              onChange={(e) => setSemester(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            />
          </div>
          <div>
            <label htmlFor="profGrad" className="block text-xs font-medium text-[var(--text-primary)]">
              Expected graduation year
            </label>
            <input
              id="profGrad"
              type="number"
              min="2020"
              max="2040"
              value={gradYear}
              onChange={(e) => setGradYear(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            />
          </div>
          <div className="sm:col-span-2">
            <label htmlFor="profBio" className="block text-xs font-medium text-[var(--text-primary)]">
              Short bio / focus areas
            </label>
            <textarea
              id="profBio"
              rows={2}
              maxLength={500}
              value={bio}
              onChange={(e) => setBio(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            />
          </div>
          <div className="sm:col-span-2">
            <button
              type="submit"
              disabled={savingProfile}
              className="rounded-lg bg-[var(--btn-primary-bg)] px-4 py-2 text-xs font-semibold text-[var(--btn-primary-ink)] disabled:opacity-60"
            >
              {savingProfile ? "Saving…" : "Save profile"}
            </button>
          </div>
        </form>
        {bundle?.user.dpdp_consent_at && (
          <p className="mt-3 text-[11px] text-[var(--text-secondary)]">
            DPDP consent recorded: {new Date(bundle.user.dpdp_consent_at).toLocaleString()}
          </p>
        )}
      </section>

      {/* Verification */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">Student Verification</h2>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Current status:{" "}
          <span className="font-mono text-[var(--text-primary)]">
            {verifStatus?.verification_status ?? user.verification_status}
          </span>
          {verifStatus?.latest_id_request && (
            <>
              {" "}
              · Latest ID request:{" "}
              <span className="font-mono text-[var(--text-primary)]">
                {verifStatus.latest_id_request.status}
              </span>{" "}
              (file retained: {verifStatus.latest_id_request.document_retained ? "yes (max 7d)" : "purged"})
            </>
          )}
        </p>

        <div className="mt-5 grid gap-6 md:grid-cols-2">
          <form onSubmit={handleRequestOtp} className="space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4">
            <h3 className="text-xs font-semibold text-[var(--text-primary)]">Tier 1 · Institutional Email OTP</h3>
            <select
              aria-label="College for email verification"
              value={collegeId}
              onChange={(e) => setCollegeId(e.target.value)}
              className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
              required
            >
              <option value="">Select college…</option>
              {colleges.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.email_domain || "no domain"})
                </option>
              ))}
            </select>
            <input
              type="email"
              placeholder="you@college.ac.in"
              value={instEmail}
              onChange={(e) => setInstEmail(e.target.value)}
              className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
              required
            />
            <button
              type="submit"
              className="rounded bg-[#171d2a] px-3 py-1.5 text-xs font-medium text-[var(--accent)] hover:bg-[#1f283b]"
            >
              Send 6-digit OTP
            </button>
          </form>

          <form onSubmit={handleConfirmOtp} className="space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4">
            <h3 className="text-xs font-semibold text-[var(--text-primary)]">Confirm OTP Code</h3>
            <input
              placeholder="6-digit code"
              maxLength={6}
              value={otpCode}
              onChange={(e) => setOtpCode(e.target.value)}
              className="w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 font-mono text-xs text-[var(--text-primary)]"
              required
            />
            <button
              type="submit"
              className="rounded bg-[var(--btn-primary-bg)] px-3 py-1.5 text-xs font-semibold text-[var(--btn-primary-ink)]"
            >
              Verify email
            </button>
          </form>

          <form
            onSubmit={handleUploadId}
            className="space-y-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4 md:col-span-2"
          >
            <h3 className="text-xs font-semibold text-[var(--text-primary)]">
              Tier 2 · Ephemeral College ID Upload (AES-256-GCM encrypted, deleted after decision)
            </h3>
            <div className="grid gap-3 sm:grid-cols-3">
              <select
                aria-label="College for ID upload"
                value={idCollegeId}
                onChange={(e) => setIdCollegeId(e.target.value)}
                className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
                required
              >
                <option value="">Select college…</option>
                {colleges.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
              <input
                placeholder="ID reference number (hashed only)"
                value={idNumber}
                onChange={(e) => setIdNumber(e.target.value)}
                className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
                required
              />
              <input
                type="file"
                accept="image/jpeg,image/png,application/pdf"
                onChange={(e) => setIdFile(e.target.files?.[0] ?? null)}
                className="text-xs text-[var(--text-secondary)]"
                required
              />
            </div>
            <button
              type="submit"
              className="rounded bg-[#171d2a] px-3 py-1.5 text-xs font-medium text-[var(--accent)] hover:bg-[#1f283b]"
            >
              Submit encrypted ID for review
            </button>
          </form>
        </div>
      </section>

      {/* Active Sessions */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">Active Sessions</h2>
          <button
            type="button"
            onClick={async () => {
              await logoutAll();
              router.push("/login");
            }}
            className="rounded border border-[var(--border-subtle)] px-3 py-1 text-xs text-[var(--text-primary)] hover:border-red-400/60 hover:text-red-300"
          >
            Sign out all devices
          </button>
        </div>
        {sessions.length === 0 ? (
          <p className="mt-3 text-xs text-[var(--text-secondary)]">No active refresh sessions recorded.</p>
        ) : (
          <ul className="mt-4 divide-y divide-[var(--border-subtle)]">
            {sessions.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-xs">
                <div>
                  <p className="text-[var(--text-primary)]">
                    {s.user_agent || "Browser session"}{" "}
                    {s.is_current && (
                      <span className="ml-1 rounded bg-[var(--btn-primary-bg)]/15 px-1.5 py-0.5 text-[10px] text-[var(--accent)]">
                        Current
                      </span>
                    )}
                  </p>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    Started {new Date(s.created_at).toLocaleString()} · Expires{" "}
                    {new Date(s.expires_at).toLocaleDateString()}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => handleRevokeSession(s.id)}
                  className="rounded border border-[var(--border-subtle)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)] hover:border-red-400/60 hover:text-red-300"
                >
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Change Password */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">Change Password</h2>
        <form onSubmit={handleChangePassword} className="mt-4 grid gap-3 sm:grid-cols-2">
          <input
            type="password"
            placeholder="Current password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            required
          />
          <input
            type="password"
            placeholder="New password (min 10 chars)"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)]"
            required
          />
          <div className="sm:col-span-2">
            <button
              type="submit"
              disabled={changingPwd}
              className="rounded-lg bg-[#171d2a] px-4 py-2 text-xs font-medium text-[var(--accent)] disabled:opacity-60"
            >
              {changingPwd ? "Updating…" : "Update password"}
            </button>
          </div>
        </form>
      </section>

      {/* DPDP Erasure */}
      <section className="rounded-xl border border-red-500/30 bg-[var(--bg-surface)] p-6">
        <h2 className="text-base font-semibold text-red-200">
          Danger Zone · DPDP Right to Erasure
        </h2>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Irreversibly anonymizes your email, name, profile data, purges any pending verification
          files, and revokes all active sessions.
        </p>
        <form onSubmit={handleEraseAccount} className="mt-4 space-y-3">
          <label className="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={confirmDeleteChecked}
              onChange={(e) => setConfirmDeleteChecked(e.target.checked)}
              className="accent-red-500"
            />
            I understand this erasure is permanent and cannot be undone.
          </label>
          <div className="flex flex-wrap gap-3">
            <input
              type="password"
              placeholder="Confirm with current password"
              value={deletePassword}
              onChange={(e) => setDeletePassword(e.target.value)}
              className="w-64 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)]"
            />
            <button
              type="submit"
              className="rounded-lg border border-red-500/50 bg-red-500/15 px-4 py-2 text-xs font-semibold text-red-200 hover:bg-red-500/25"
            >
              Erase my account
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}
