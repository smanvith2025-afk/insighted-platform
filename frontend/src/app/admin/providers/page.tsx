"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { EmptyState } from "@/components/empty-state";
import { StatusBadge } from "@/components/status-badge";
import {
  adminListProviders,
  adminListSyncRuns,
  adminUpdateProvider,
  listDiscoverySources,
  type DiscoverySourceDTO,
  type ProviderConfigAdmin,
  type ProviderSyncRun,
} from "@/lib/discovery-pricing-api";

export default function AdminProvidersPage() {
  const { user, loading: authLoading } = useAuth();
  const [providers, setProviders] = useState<ProviderConfigAdmin[]>([]);
  const [sources, setSources] = useState<DiscoverySourceDTO[]>([]);
  const [syncRuns, setSyncRuns] = useState<ProviderSyncRun[]>([]);
  const [tierFilter, setTierFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!user || user.role !== "platform_admin") return;
    setLoading(true);
    setError(null);
    try {
      const [pRes, sRes, rRes] = await Promise.all([
        adminListProviders({ provider_tier: tierFilter || undefined }),
        listDiscoverySources(),
        adminListSyncRuns(),
      ]);
      setProviders(pRes.data);
      setSources(sRes.data);
      setSyncRuns(rRes.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load provider configurations.");
    } finally {
      setLoading(false);
    }
  }, [user, tierFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (authLoading) {
    return (
      <main className="mx-auto max-w-6xl px-6 py-10 text-xs text-[var(--text-secondary)]">Checking session…</main>
    );
  }

  if (!user) {
    return (
      <main className="mx-auto max-w-4xl px-6 py-12">
        <EmptyState
          title="Platform Administrator sign-in required"
          description="Sign in with a platform_admin account to inspect provider health and authorization states."
          actionLabel="Sign in"
          actionHref="/login"
        />
      </main>
    );
  }

  if (user.role !== "platform_admin") {
    return (
      <main className="mx-auto max-w-4xl px-6 py-12">
        <EmptyState
          title="Access restricted"
          description="Provider administration is strictly limited to platform_admin accounts."
          actionLabel="Back to Discover"
          actionHref="/discover"
        />
      </main>
    );
  }

  const handleToggleEnabled = async (p: ProviderConfigAdmin) => {
    setActionMsg(null);
    setError(null);
    try {
      const res = await adminUpdateProvider(p.provider_key, { is_enabled: !p.is_enabled });
      setActionMsg(
        `${res.data.display_name} is now ${res.data.is_enabled ? "enabled" : "disabled"}.`,
      );
      void loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Provider update rejected by backend.");
    }
  };

  const handleResetCircuit = async (p: ProviderConfigAdmin) => {
    setActionMsg(null);
    setError(null);
    try {
      await adminUpdateProvider(p.provider_key, { reset_circuit_breaker: true });
      setActionMsg(`Circuit breaker reset requested for ${p.display_name}.`);
      void loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Circuit reset failed.");
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Provider Administration</h1>
        <p className="text-sm text-[var(--text-secondary)]">
          Authorization, quota, and health status for pricing providers and Open-World discovery
          sources. Credentials and API keys are never exposed to the browser.
        </p>
      </div>

      {actionMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
          {actionMsg}
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {/* Legacy & Tiered Pricing Providers */}
      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Pricing &amp; Catalog Providers ({providers.length})
          </h2>
          <select
            aria-label="Filter provider tier"
            value={tierFilter}
            onChange={(e) => setTierFilter(e.target.value)}
            className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
          >
            <option value="">All tiers</option>
            <option value="tier1_free">Tier 1 (Free)</option>
            <option value="tier2_affiliate">Tier 2 (Affiliate)</option>
            <option value="tier3_paid">Tier 3 (Paid Approval Required)</option>
          </select>
        </div>

        {loading ? (
          <p className="text-xs text-[var(--text-secondary)]">Loading providers…</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border-subtle)] text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                <tr>
                  <th className="py-2 pr-4">Provider</th>
                  <th className="py-2 pr-4">Tier / Source</th>
                  <th className="py-2 pr-4">Auth / State</th>
                  <th className="py-2 pr-4">Circuit / Quota</th>
                  <th className="py-2 pr-4">Last Success / Error</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]/60">
                {providers.map((p) => (
                  <tr key={p.id}>
                    <td className="py-2.5 pr-4">
                      <div className="font-medium text-[var(--text-primary)]">{p.display_name}</div>
                      <div className="font-mono text-[10px] text-[var(--text-secondary)]">{p.provider_key}</div>
                    </td>
                    <td className="py-2.5 pr-4 text-[var(--text-secondary)]">
                      <div>{p.provider_tier}</div>
                      <div className="font-mono text-[10px]">{p.source_type}</div>
                    </td>
                    <td className="space-y-1 py-2.5 pr-4">
                      <StatusBadge
                        label={p.is_enabled ? "Enabled" : "Disabled"}
                        tone={p.is_enabled ? "ok" : "neutral"}
                      />
                      <div className="text-[10px] text-[var(--text-secondary)]">
                        Creds: {p.credentials_configured ? "Configured" : "Not set"}
                        {p.requires_paid_approval ? " · Paid approval req." : ""}
                      </div>
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-[11px] text-[var(--text-secondary)]">
                      <div>Circuit: {p.circuit_state}</div>
                      <div>
                        Daily: {p.daily_quota_used}/{p.daily_quota_cap ?? p.daily_quota_limit ?? "—"}
                      </div>
                    </td>
                    <td className="py-2.5 pr-4 text-[11px] text-[var(--text-secondary)]">
                      <div>
                        OK: {p.last_success_at ? new Date(p.last_success_at).toLocaleString() : "Never"}
                      </div>
                      {p.last_error_code && (
                        <div className="text-rose-300">Err: {p.last_error_code}</div>
                      )}
                    </td>
                    <td className="space-x-2 py-2.5 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => handleToggleEnabled(p)}
                        className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1 text-[11px] text-[var(--text-primary)] hover:border-[var(--accent)]"
                      >
                        {p.is_enabled ? "Disable" : "Enable"}
                      </button>
                      {p.circuit_state !== "closed" && (
                        <button
                          type="button"
                          onClick={() => handleResetCircuit(p)}
                          className="rounded-md border border-amber-500/40 px-2.5 py-1 text-[11px] text-amber-300"
                        >
                          Reset circuit
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Open-World Discovery Sources */}
      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">
          Open-World Discovery Sources ({sources.length})
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[var(--border-subtle)] text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
              <tr>
                <th className="py-2 pr-4">Source</th>
                <th className="py-2 pr-4">Category</th>
                <th className="py-2 pr-4">Permission</th>
                <th className="py-2 pr-4">Activation</th>
                <th className="py-2">Allowed Hosts</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]/60">
              {sources.map((s) => (
                <tr key={s.source_key}>
                  <td className="py-2 pr-4">
                    <div className="font-medium text-[var(--text-primary)]">{s.display_name}</div>
                    <div className="font-mono text-[10px] text-[var(--text-secondary)]">{s.source_key}</div>
                  </td>
                  <td className="py-2 pr-4 text-[var(--text-secondary)]">{s.source_category}</td>
                  <td className="py-2 pr-4">
                    <StatusBadge
                      label={s.permission_status}
                      tone={s.permission_status === "permitted" ? "ok" : "warn"}
                    />
                  </td>
                  <td className="py-2 pr-4">
                    <StatusBadge
                      label={s.activation_status}
                      tone={s.activation_status === "enabled" ? "ok" : "neutral"}
                    />
                  </td>
                  <td className="py-2 font-mono text-[10px] text-[var(--text-secondary)]">
                    {s.allowed_hosts.length > 0 ? s.allowed_hosts.join(", ") : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Recent Sync Runs */}
      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">Recent Sync Runs</h2>
        {syncRuns.length === 0 ? (
          <p className="text-xs text-[var(--text-secondary)]">No provider sync runs have been executed yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border-subtle)] text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                <tr>
                  <th className="py-2 pr-4">Provider</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Fetched / Matched / Quar.</th>
                  <th className="py-2">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]/60">
                {syncRuns.map((r) => (
                  <tr key={r.id}>
                    <td className="py-2 pr-4 font-mono text-[var(--text-primary)]">{r.provider_key}</td>
                    <td className="py-2 pr-4">
                      <StatusBadge
                        label={r.status}
                        tone={r.status === "succeeded" ? "ok" : r.status === "failed" ? "error" : "warn"}
                      />
                    </td>
                    <td className="py-2 pr-4 font-mono text-[var(--text-secondary)]">
                      {r.items_fetched} / {r.items_exact_matched} / {r.items_quarantined}
                    </td>
                    <td className="py-2 text-[var(--text-secondary)]">
                      {new Date(r.started_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}
