/** Typed S2 Academic Intelligence, Checklist & Admin Academic API client. */

import { API_BASE_URL } from "@/lib/api";
import { ApiError, getAccessToken } from "@/lib/auth-api";

export interface PageMeta {
  request_id?: string | null;
  currency?: string;
  generated_at?: string;
  page?: number;
  page_size?: number;
  total?: number;
  total_pages?: number;
}

export interface PagedResult<T> {
  data: T[];
  meta: PageMeta;
}

export interface DegreeProgramme {
  id: string;
  code: string;
  name: string;
  duration_years: number;
  total_semesters: number;
  description: string | null;
  is_active: boolean;
}

export interface AcademicYear {
  id: string;
  label: string;
  start_year: number;
  end_year: number;
  is_current: boolean;
}

export interface SemesterItem {
  number: number;
  label: string;
}

export interface BranchItem {
  id: string;
  code: string;
  name: string;
  department_name: string | null;
  description: string | null;
}

export interface CollegeSummary {
  id: string;
  name: string;
  email_domain: string | null;
  university_system: string | null;
  curriculum_version: string;
  city: string;
  state: string | null;
  college_type: string | null;
  is_verified: boolean;
  is_demo_seed: boolean;
  branch_count: number;
  created_at: string;
}

export interface CollegeDetail extends CollegeSummary {
  branches: BranchItem[];
  degree_programmes: DegreeProgramme[];
  curriculum_versions: string[];
}

export interface SubjectItem {
  id: string;
  code: string;
  title: string;
  category: string;
  credits: string | null;
  description: string | null;
  is_demo_seed: boolean;
}

export interface AcademicResourceItem {
  id: string;
  course_id: string;
  subject_code: string | null;
  subject_title: string | null;
  college_id: string | null;
  college_name: string | null;
  branch_id: string | null;
  branch_code: string | null;
  semester_number: number | null;
  product_id: string | null;
  category_id: string | null;
  title: string;
  description: string | null;
  resource_category: string;
  requirement_level: "mandatory" | "recommended" | "optional" | string;
  academic_rationale: string;
  metadata_json: Record<string, unknown>;
  is_demo_seed: boolean;
}

export interface RequirementsGroup {
  college_id: string | null;
  branch_id: string | null;
  semester_number: number | null;
  has_demo_items: boolean;
  mandatory: AcademicResourceItem[];
  recommended: AcademicResourceItem[];
  optional: AcademicResourceItem[];
  total_resources: number;
}

export type ChecklistStatus = "needed" | "owned" | "planned" | "rented" | "purchased" | "skipped";

export interface ChecklistItem {
  id: string;
  academic_resource_id: string;
  status: ChecklistStatus;
  updated_at: string;
  course_id: string;
  subject_code: string;
  subject_title: string;
  semester_number: number;
  title: string;
  description: string | null;
  resource_category: string;
  requirement_level: string;
  academic_rationale: string;
  is_demo_seed: boolean;
}

export interface ChecklistCourseGroup {
  course_id: string;
  subject_code: string;
  subject_title: string;
  semester_number: number;
  has_demo_items: boolean;
  items: ChecklistItem[];
}

export interface ChecklistCounts {
  total: number;
  needed: number;
  owned: number;
  planned: number;
  rented: number;
  purchased: number;
  skipped: number;
  mandatory_total: number;
  mandatory_ready: number;
  readiness_pct: number;
}

export interface ChecklistResponse {
  counts: ChecklistCounts;
  has_demo_items: boolean;
  groups: ChecklistCourseGroup[];
}

export interface ChecklistSyncResult {
  added: number;
  total: number;
  has_demo_items: boolean;
}

export interface CurriculumImportResult {
  dry_run: boolean;
  college_id: string;
  curriculum_version: string;
  subjects_created: number;
  courses_created: number;
  resources_created: number;
  errors: Array<{ entry_index?: number; field?: string; message: string }>;
}

async function fetchEnvelope<T>(
  path: string,
  init: RequestInit = {},
  requireAuth = false,
): Promise<{ data: T; meta: PageMeta }> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = getAccessToken();
  if (requireAuth && token) {
    headers.set("Authorization", `Bearer ${token}`);
  } else if (!requireAuth && token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: "include",
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = `Request failed (HTTP ${res.status})`;
    let fieldErrors: Array<{ field: string; code: string; message: string }> = [];
    try {
      const body = (await res.json()) as {
        detail?: string;
        title?: string;
        errors?: Array<{ field?: string; code?: string; message: string; entry_index?: number }>;
      };
      detail = body.detail || body.title || detail;
      if (Array.isArray(body.errors)) {
        fieldErrors = body.errors.map((e) => ({
          field: e.field ?? (e.entry_index !== undefined ? `entry[${e.entry_index}]` : ""),
          code: e.code ?? "validation_error",
          message: e.message,
        }));
      }
    } catch {
      // keep fallback detail
    }
    throw new ApiError({ status: res.status, title: res.statusText, detail, errors: fieldErrors });
  }
  return (await res.json()) as { data: T; meta: PageMeta };
}

function toQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export async function listCollegesApi(params: {
  q?: string;
  city?: string;
  state?: string;
  college_type?: string;
  include_demo?: boolean;
  page?: number;
  page_size?: number;
}): Promise<PagedResult<CollegeSummary>> {
  return fetchEnvelope<CollegeSummary[]>(`/api/v1/academic/colleges${toQuery(params)}`);
}

export async function getCollegeDetailApi(collegeId: string): Promise<CollegeDetail> {
  const res = await fetchEnvelope<CollegeDetail>(
    `/api/v1/academic/colleges/${encodeURIComponent(collegeId)}`,
  );
  return res.data;
}

export async function listBranchesApi(params: {
  college_id?: string;
  q?: string;
  page?: number;
  page_size?: number;
}): Promise<PagedResult<BranchItem>> {
  return fetchEnvelope<BranchItem[]>(`/api/v1/academic/branches${toQuery(params)}`);
}

export async function listDegreesApi(): Promise<DegreeProgramme[]> {
  const res = await fetchEnvelope<DegreeProgramme[]>("/api/v1/academic/degrees?is_active=true");
  return res.data;
}

export async function listAcademicYearsApi(): Promise<AcademicYear[]> {
  const res = await fetchEnvelope<AcademicYear[]>("/api/v1/academic/years");
  return res.data;
}

export async function listSemestersApi(): Promise<SemesterItem[]> {
  const res = await fetchEnvelope<SemesterItem[]>("/api/v1/academic/semesters");
  return res.data;
}

export async function listSubjectsApi(params: {
  q?: string;
  category?: string;
  college_id?: string;
  branch_id?: string;
  semester_number?: number | string;
  page?: number;
  page_size?: number;
}): Promise<PagedResult<SubjectItem>> {
  return fetchEnvelope<SubjectItem[]>(`/api/v1/academic/subjects${toQuery(params)}`);
}

export async function listResourcesApi(params: {
  q?: string;
  resource_category?: string;
  requirement_level?: string;
  college_id?: string;
  branch_id?: string;
  semester_number?: number | string;
  page?: number;
  page_size?: number;
}): Promise<PagedResult<AcademicResourceItem>> {
  return fetchEnvelope<AcademicResourceItem[]>(`/api/v1/academic/resources${toQuery(params)}`);
}

export async function getRequirementsApi(params: {
  college_id?: string;
  branch_id?: string;
  semester_number?: number | string;
}): Promise<RequirementsGroup> {
  const res = await fetchEnvelope<RequirementsGroup>(
    `/api/v1/academic/requirements${toQuery(params)}`,
  );
  return res.data;
}

export async function getChecklistApi(): Promise<ChecklistResponse> {
  const res = await fetchEnvelope<ChecklistResponse>("/api/v1/checklist", {}, true);
  return res.data;
}

export async function syncChecklistApi(): Promise<ChecklistSyncResult> {
  const res = await fetchEnvelope<ChecklistSyncResult>(
    "/api/v1/checklist/sync",
    { method: "POST" },
    true,
  );
  return res.data;
}

export async function updateChecklistItemApi(
  itemId: string,
  status: ChecklistStatus,
): Promise<ChecklistItem> {
  const res = await fetchEnvelope<ChecklistItem>(
    `/api/v1/checklist/items/${encodeURIComponent(itemId)}`,
    { method: "PATCH", body: JSON.stringify({ status }) },
    true,
  );
  return res.data;
}

export async function adminCreateCollegeApi(payload: {
  name: string;
  city: string;
  state?: string;
  college_type?: string;
  email_domain?: string;
  university_system?: string;
  curriculum_version?: string;
  is_demo_seed?: boolean;
}): Promise<CollegeSummary> {
  const res = await fetchEnvelope<CollegeSummary>(
    "/api/v1/admin/academic/colleges",
    { method: "POST", body: JSON.stringify(payload) },
    true,
  );
  return res.data;
}

export async function adminImportCurriculumApi(
  payload: unknown,
  dryRun: boolean,
): Promise<CurriculumImportResult> {
  const res = await fetchEnvelope<CurriculumImportResult>(
    `/api/v1/academic/curricula/import?dry_run=${dryRun ? "true" : "false"}`,
    { method: "POST", body: JSON.stringify(payload) },
    true,
  );
  return res.data;
}
