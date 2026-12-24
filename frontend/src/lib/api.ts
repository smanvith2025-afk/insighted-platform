/** Typed client for InsightEd FastAPI backend health & module discovery. */

export interface DependencyCheck {
  status: "ok" | "error";
  error: string | null;
  alembic_revision?: string | null;
}

export interface ReadinessResponse {
  status: "ready" | "degraded";
  service: string;
  environment: string;
  timestamp: string;
  checks: {
    postgres: DependencyCheck;
    redis: DependencyCheck;
    celery_broker: DependencyCheck;
  };
}

export interface ModuleItem {
  code: string;
  name: string;
  package: string;
  target_phase: number;
  status: string;
  summary: string;
}

export interface ModulesResponse {
  data: ModuleItem[];
  meta: {
    total_modules: number;
    currency: string;
    generated_at: string;
  };
}

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

export async function fetchReadiness(): Promise<ReadinessResponse> {
  const res = await fetch(`${API_BASE_URL}/health/ready`, {
    cache: "no-store",
  });
  return (await res.json()) as ReadinessResponse;
}

export async function fetchModules(): Promise<ModulesResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/modules`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`Failed to load modules: HTTP ${res.status}`);
  }
  return (await res.json()) as ModulesResponse;
}
