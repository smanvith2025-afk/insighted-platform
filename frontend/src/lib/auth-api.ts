/**
 * Typed S1 Auth, Profile & Verification API client.
 *
 * Security invariants:
 * - Access JWT and CSRF token are held STRICTLY in memory (never localStorage/sessionStorage).
 * - Refresh token stays in an HttpOnly cookie scoped to /api/v1/auth.
 * - Cookie-authenticated mutations (/refresh, /logout) echo X-CSRF-Token alongside Origin.
 */

import { API_BASE_URL } from "@/lib/api";

export interface UserSummary {
  id: string;
  email: string;
  full_name: string | null;
  role: string;
  verification_status: "unverified" | "email_verified" | "id_verified" | "expired" | string;
  institutional_email: string | null;
  verification_expires_at: string | null;
  dpdp_consent_at: string | null;
  onboarding_completed: boolean;
  created_at: string;
}

export interface StudentProfile {
  college_id: string | null;
  branch_id: string | null;
  degree_programme_id: string | null;
  academic_year_id: string | null;
  current_semester: number | null;
  graduation_year: number | null;
  semester_budget_inr: string;
  bio: string | null;
  interests: Record<string, unknown>;
  ranking_preferences: Record<string, unknown>;
  existing_equipment: string[];
  onboarding_completed_at: string | null;
  updated_at: string;
}

export interface ProfileBundle {
  user: UserSummary;
  profile: StudentProfile;
}

export interface SessionItem {
  id: string;
  user_agent: string | null;
  created_at: string;
  expires_at: string;
  is_current: boolean;
}

export interface VerificationRequestSummary {
  id: string;
  college_id: string;
  status: "pending" | "approved" | "rejected" | "expired" | string;
  created_at: string;
  decided_at: string | null;
  expires_at: string | null;
  document_retained: boolean;
}

export interface VerificationStatus {
  verification_status: string;
  institutional_email: string | null;
  verification_expires_at: string | null;
  latest_id_request: VerificationRequestSummary | null;
}

export interface AdminVerificationItem {
  id: string;
  user_id: string;
  user_email: string;
  user_full_name: string | null;
  college_id: string;
  status: string;
  created_at: string;
  decided_at: string | null;
  expires_at: string | null;
  document_retained: boolean;
}

export interface ProblemDetailsError {
  status: number;
  title: string;
  detail: string;
  errors?: Array<{ field: string; code: string; message: string }>;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly fieldErrors: Array<{ field: string; code: string; message: string }>;

  constructor(problem: ProblemDetailsError) {
    super(problem.detail || problem.title || `HTTP ${problem.status}`);
    this.name = "ApiError";
    this.status = problem.status;
    this.detail = problem.detail || problem.title || `HTTP ${problem.status}`;
    this.fieldErrors = problem.errors ?? [];
  }
}

interface Envelope<T> {
  data: T;
  meta: Record<string, unknown>;
}

export interface LoginPayload {
  access_token: string;
  csrf_token: string;
  token_type: string;
  expires_in: number;
  user: UserSummary;
}

// Strict in-memory token store (zero Web Storage persistence)
let inMemoryAccessToken: string | null = null;
let inMemoryCsrfToken: string | null = null;

export function setAuthMemoryTokens(accessToken: string | null, csrfToken: string | null): void {
  inMemoryAccessToken = accessToken;
  inMemoryCsrfToken = csrfToken;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken;
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as Partial<ProblemDetailsError>;
    return new ApiError({
      status: res.status,
      title: body.title ?? res.statusText,
      detail: body.detail ?? `Request failed with status ${res.status}.`,
      errors: body.errors,
    });
  } catch {
    return new ApiError({
      status: res.status,
      title: res.statusText,
      detail: `Request failed with status ${res.status}.`,
    });
  }
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  options: { requireAuth?: boolean; includeCsrf?: boolean; skipRefreshRetry?: boolean } = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (options.requireAuth && inMemoryAccessToken) {
    headers.set("Authorization", `Bearer ${inMemoryAccessToken}`);
  }
  if (options.includeCsrf && inMemoryCsrfToken) {
    headers.set("X-CSRF-Token", inMemoryCsrfToken);
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: "include",
    cache: "no-store",
  });

  if (
    res.status === 401 &&
    options.requireAuth &&
    !options.skipRefreshRetry &&
    inMemoryCsrfToken
  ) {
    try {
      const refreshed = await refreshSessionApi();
      setAuthMemoryTokens(refreshed.access_token, refreshed.csrf_token);
      return requestJson<T>(path, init, { ...options, skipRefreshRetry: true });
    } catch {
      setAuthMemoryTokens(null, null);
    }
  }

  if (!res.ok) {
    throw await parseError(res);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  const envelope = (await res.json()) as Envelope<T>;
  return envelope.data;
}

export async function syncCsrfTokenApi(): Promise<string | null> {
  const data = await requestJson<{ csrf_token: string | null }>("/api/v1/auth/csrf");
  inMemoryCsrfToken = data.csrf_token;
  return data.csrf_token;
}

export async function registerApi(input: {
  email: string;
  password: string;
  full_name: string;
  dpdp_consent: boolean;
}): Promise<{ user: UserSummary }> {
  return requestJson<{ user: UserSummary }>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function loginApi(input: { email: string; password: string }): Promise<LoginPayload> {
  const data = await requestJson<LoginPayload>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
  });
  setAuthMemoryTokens(data.access_token, data.csrf_token);
  return data;
}

export async function refreshSessionApi(): Promise<LoginPayload> {
  if (!inMemoryCsrfToken) {
    await syncCsrfTokenApi();
  }
  if (!inMemoryCsrfToken) {
    throw new ApiError({ status: 401, title: "No session", detail: "No active session cookie." });
  }
  const data = await requestJson<LoginPayload>(
    "/api/v1/auth/refresh",
    { method: "POST" },
    { includeCsrf: true, skipRefreshRetry: true },
  );
  setAuthMemoryTokens(data.access_token, data.csrf_token);
  return data;
}

export async function logoutApi(): Promise<void> {
  if (!inMemoryCsrfToken) {
    await syncCsrfTokenApi().catch(() => null);
  }
  try {
    if (inMemoryCsrfToken) {
      await requestJson<void>(
        "/api/v1/auth/logout",
        { method: "POST" },
        { includeCsrf: true, skipRefreshRetry: true },
      );
    }
  } finally {
    setAuthMemoryTokens(null, null);
  }
}

export async function logoutAllApi(): Promise<void> {
  await requestJson<void>("/api/v1/auth/logout-all", { method: "POST" }, { requireAuth: true });
  setAuthMemoryTokens(null, null);
}

export async function requestPasswordResetApi(email: string): Promise<{ message: string }> {
  return requestJson<{ message: string }>("/api/v1/auth/password-reset/request", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function confirmPasswordResetApi(
  token: string,
  newPassword: string,
): Promise<{ message: string }> {
  return requestJson<{ message: string }>("/api/v1/auth/password-reset/confirm", {
    method: "POST",
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

export async function changePasswordApi(
  currentPassword: string,
  newPassword: string,
): Promise<{ message: string }> {
  return requestJson<{ message: string }>(
    "/api/v1/auth/change-password",
    {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    },
    { requireAuth: true },
  );
}

export async function getSessionsApi(): Promise<SessionItem[]> {
  return requestJson<SessionItem[]>("/api/v1/auth/sessions", {}, { requireAuth: true });
}

export async function revokeSessionApi(sessionId: string): Promise<void> {
  return requestJson<void>(
    `/api/v1/auth/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" },
    { requireAuth: true },
  );
}

export async function getProfileApi(): Promise<ProfileBundle> {
  return requestJson<ProfileBundle>("/api/v1/profile", {}, { requireAuth: true });
}

export async function updateProfileApi(
  payload: Partial<{
    full_name: string;
    college_id: string | null;
    branch_id: string | null;
    degree_programme_id: string | null;
    academic_year_id: string | null;
    current_semester: number | null;
    graduation_year: number | null;
    semester_budget_inr: string;
    bio: string | null;
    existing_equipment: string[];
    complete_onboarding: boolean;
  }>,
): Promise<ProfileBundle> {
  return requestJson<ProfileBundle>(
    "/api/v1/profile",
    { method: "PATCH", body: JSON.stringify(payload) },
    { requireAuth: true },
  );
}

export async function deleteProfileApi(password: string): Promise<{ message: string }> {
  const data = await requestJson<{ message: string }>(
    "/api/v1/profile",
    {
      method: "DELETE",
      body: JSON.stringify({ confirm_delete: true, password }),
    },
    { requireAuth: true },
  );
  setAuthMemoryTokens(null, null);
  return data;
}

export async function getVerificationStatusApi(): Promise<VerificationStatus> {
  return requestJson<VerificationStatus>("/api/v1/verification/status", {}, { requireAuth: true });
}

export async function requestEmailOtpApi(
  collegeId: string,
  institutionalEmail: string,
): Promise<{ message: string }> {
  return requestJson<{ message: string }>(
    "/api/v1/verification/email/request",
    {
      method: "POST",
      body: JSON.stringify({ college_id: collegeId, institutional_email: institutionalEmail }),
    },
    { requireAuth: true },
  );
}

export async function confirmEmailOtpApi(otp: string): Promise<VerificationStatus> {
  return requestJson<VerificationStatus>(
    "/api/v1/verification/email/confirm",
    { method: "POST", body: JSON.stringify({ otp }) },
    { requireAuth: true },
  );
}

export async function uploadIdVerificationApi(input: {
  collegeId: string;
  idNumber: string;
  file: File;
}): Promise<VerificationRequestSummary> {
  const form = new FormData();
  form.append("college_id", input.collegeId);
  form.append("id_number", input.idNumber);
  form.append("document", input.file);
  return requestJson<VerificationRequestSummary>(
    "/api/v1/verification/id-upload",
    { method: "POST", body: form },
    { requireAuth: true },
  );
}

export async function listAdminVerificationsApi(
  statusFilter = "pending",
): Promise<AdminVerificationItem[]> {
  return requestJson<AdminVerificationItem[]>(
    `/api/v1/admin/verifications?status=${encodeURIComponent(statusFilter)}&page=1&page_size=50`,
    {},
    { requireAuth: true },
  );
}

export async function fetchAdminVerificationDocumentBlob(requestId: string): Promise<Blob> {
  const headers = new Headers();
  if (inMemoryAccessToken) {
    headers.set("Authorization", `Bearer ${inMemoryAccessToken}`);
  }
  const res = await fetch(
    `${API_BASE_URL}/api/v1/admin/verifications/${encodeURIComponent(requestId)}/document`,
    { headers, credentials: "include", cache: "no-store" },
  );
  if (!res.ok) {
    throw await parseError(res);
  }
  return res.blob();
}

export async function decideAdminVerificationApi(
  requestId: string,
  decision: "approved" | "rejected",
  reason?: string,
): Promise<VerificationRequestSummary> {
  return requestJson<VerificationRequestSummary>(
    `/api/v1/admin/verifications/${encodeURIComponent(requestId)}/decision`,
    { method: "POST", body: JSON.stringify({ decision, reason: reason || null }) },
    { requireAuth: true },
  );
}
