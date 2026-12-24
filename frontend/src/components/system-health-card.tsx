"use client";

import React, { useEffect, useState } from "react";
import { RefreshCw, Server, Database, Layers } from "lucide-react";
import {
  fetchModules,
  fetchReadiness,
  type ModuleItem,
  type ReadinessResponse,
} from "@/lib/api";
import { StatusBadge } from "@/components/status-badge";

export function SystemHealthDashboard() {
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [modules, setModules] = useState<ModuleItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  async function loadStatus() {
    setLoading(true);
    setError(null);
    try {
      const [readyData, modData] = await Promise.all([fetchReadiness(), fetchModules()]);
      setReadiness(readyData);
      setModules(modData.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backend API unreachable");
      setReadiness(null);
      setModules([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadStatus();
  }, []);

  const overallTone =
    readiness?.status === "ready" ? "ok" : error ? "error" : loading ? "neutral" : "warn";
  const overallLabel = loading
    ? "Checking…"
    : readiness?.status === "ready"
      ? "System Ready"
      : error
        ? "API Offline"
        : "Degraded";

  return (
    <div className="space-y-8">
      <section
        aria-label="Live infrastructure readiness"
        className="rounded-lg border border-[#232b3b] bg-[#121721] p-5"
      >
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Server className="h-4 w-4 text-[#38bdf8]" aria-hidden="true" />
            <h2 className="text-sm font-semibold tracking-wide text-[#e6ecf5] uppercase">
              Infrastructure Readiness
            </h2>
            <StatusBadge label={overallLabel} tone={overallTone} />
          </div>
          <button
            type="button"
            onClick={() => void loadStatus()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232b3b] bg-[#171d2a] px-3 py-1.5 text-xs font-medium text-[#e6ecf5] transition-colors hover:border-[#38bdf8]/50 hover:text-[#38bdf8] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            Refresh
          </button>
        </div>

        {error && (
          <p className="mb-4 rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 font-mono text-xs text-rose-300">
            Live probe error: {error}
          </p>
        )}

        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-md border border-[#232b3b] bg-[#0b0e14]/70 p-3.5">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs text-[#98a4b8]">
                <Database className="h-3.5 w-3.5" aria-hidden="true" /> PostgreSQL 16
              </span>
              <StatusBadge
                label={readiness?.checks.postgres.status ?? (loading ? "…" : "unknown")}
                tone={readiness?.checks.postgres.status === "ok" ? "ok" : error ? "error" : "neutral"}
              />
            </div>
            <p className="mt-2 font-mono text-[11px] text-[#98a4b8]">
              Revision: {readiness?.checks.postgres.alembic_revision ?? "—"}
            </p>
          </div>

          <div className="rounded-md border border-[#232b3b] bg-[#0b0e14]/70 p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-xs text-[#98a4b8]">Redis 7</span>
              <StatusBadge
                label={readiness?.checks.redis.status ?? (loading ? "…" : "unknown")}
                tone={readiness?.checks.redis.status === "ok" ? "ok" : error ? "error" : "neutral"}
              />
            </div>
            <p className="mt-2 font-mono text-[11px] text-[#98a4b8]">Cache &amp; broker store</p>
          </div>

          <div className="rounded-md border border-[#232b3b] bg-[#0b0e14]/70 p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-xs text-[#98a4b8]">Celery Broker</span>
              <StatusBadge
                label={readiness?.checks.celery_broker.status ?? (loading ? "…" : "unknown")}
                tone={
                  readiness?.checks.celery_broker.status === "ok" ? "ok" : error ? "error" : "neutral"
                }
              />
            </div>
            <p className="mt-2 font-mono text-[11px] text-[#98a4b8]">Worker + Beat queue</p>
          </div>
        </div>
      </section>

      <section
        aria-label="Registered modular monolith boundaries"
        className="rounded-lg border border-[#232b3b] bg-[#121721] p-5"
      >
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Layers className="h-4 w-4 text-[#38bdf8]" aria-hidden="true" />
            <h2 className="text-sm font-semibold tracking-wide text-[#e6ecf5] uppercase">
              Registered Domain Modules
            </h2>
          </div>
          <StatusBadge label={`${modules.length} / 13`} tone={modules.length === 13 ? "ok" : "neutral"} />
        </div>

        {modules.length === 0 ? (
          <p className="text-sm text-[#98a4b8]">
            {loading
              ? "Loading module registry from backend…"
              : "No modules loaded. Ensure the FastAPI backend is running on port 8000."}
          </p>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {modules.map((mod) => (
              <article
                key={mod.code}
                className="rounded-md border border-[#232b3b] bg-[#0b0e14]/70 p-3.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-[#38bdf8]">{mod.code}</span>
                  <StatusBadge label={`Phase ${mod.target_phase} · ${mod.status}`} tone="neutral" />
                </div>
                <h3 className="mt-1.5 text-sm font-medium text-[#e6ecf5]">{mod.name}</h3>
                <p className="mt-1 text-xs leading-relaxed text-[#98a4b8]">{mod.summary}</p>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
