"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { EmptyState } from "@/components/empty-state";
import { PriceFreshnessBadge } from "@/components/pricing/price-freshness-badge";
import { StatusBadge } from "@/components/status-badge";
import {
  deletePriceAlert,
  listNotifications,
  listPriceAlerts,
  listWatchlist,
  markAllNotificationsRead,
  markNotificationRead,
  removeWatchlistItem,
  updatePriceAlert,
  type NotificationItem,
  type PriceAlert,
  type WatchlistItem,
} from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

export default function WatchlistPage() {
  const { user, loading: authLoading } = useAuth();
  const [underTargetOnly, setUnderTargetOnly] = useState(false);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [alerts, setAlerts] = useState<PriceAlert[]>([]);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const [wRes, aRes, nRes] = await Promise.all([
        listWatchlist(underTargetOnly),
        listPriceAlerts(),
        listNotifications(false),
      ]);
      setWatchlist(wRes.data);
      setAlerts(aRes.data);
      setNotifications(nRes.data.items);
      setUnreadCount(nRes.data.unread_count);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load watchlist data.");
    } finally {
      setLoading(false);
    }
  }, [user, underTargetOnly]);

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
          title="Sign in to manage your Watchlist & Alerts"
          description="Track exact product variants, set INR target budgets, pause price alerts, and read your in-app notifications."
          actionLabel="Sign in"
          actionHref="/login"
        />
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-[var(--text-primary)]">Watchlist &amp; Price Alerts</h1>
          <p className="text-sm text-[var(--text-secondary)]">
            Private student tracking for exact product variants, target prices, and notifications.
          </p>
        </div>
        <StatusBadge label={`${unreadCount} unread`} tone={unreadCount > 0 ? "ok" : "neutral"} />
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Watched Variants ({watchlist.length})
          </h2>
          <label className="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={underTargetOnly}
              onChange={(e) => setUnderTargetOnly(e.target.checked)}
            />
            Under target budget only
          </label>
        </div>

        {loading ? (
          <p className="text-xs text-[var(--text-secondary)]">Loading watchlist…</p>
        ) : watchlist.length === 0 ? (
          <EmptyState
            title="No watched variants yet"
            description="Open any product in Discover and click Watch to track its verified price."
            actionLabel="Browse products"
            actionHref="/discover"
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {watchlist.map((item) => (
              <div
                key={item.id}
                className="flex flex-col justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4"
              >
                <div className="space-y-1">
                  <Link
                    href={`/products/${encodeURIComponent(item.product_id)}?variant=${encodeURIComponent(item.variant_id)}`}
                    className="text-sm font-medium text-[var(--text-primary)] hover:text-[var(--accent)]"
                  >
                    {item.product_title}
                  </Link>
                  <p className="text-xs text-[var(--text-secondary)]">{item.variant_label}</p>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2.5 text-xs">
                  <div className="space-y-1">
                    {item.price_state && (
                      <PriceFreshnessBadge
                        priceState={item.price_state}
                        freshnessTier={item.freshness_tier}
                      />
                    )}
                    <div className="font-mono text-[var(--text-primary)]">
                      {item.comparable_total_inr
                        ? formatINR(Number(item.comparable_total_inr))
                        : item.base_known_cost_inr
                          ? `${formatINR(Number(item.base_known_cost_inr))} (ship unknown)`
                          : "No active offer"}
                    </div>
                    {item.target_budget_inr && (
                      <div className="text-[11px] text-[var(--text-secondary)]">
                        Target: {formatINR(Number(item.target_budget_inr))}
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      await removeWatchlistItem(item.variant_id);
                      void loadAll();
                    }}
                    className="rounded-md border border-rose-500/40 px-2.5 py-1 text-[11px] text-rose-300 hover:bg-rose-500/10"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <h2 className="text-base font-semibold text-[var(--text-primary)]">Price Alerts ({alerts.length})</h2>
        {alerts.length === 0 ? (
          <p className="text-xs text-[var(--text-secondary)]">
            No price alerts configured yet. Set a target price on any product page.
          </p>
        ) : (
          <div className="space-y-2">
            {alerts.map((alert) => (
              <div
                key={alert.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-4 py-3 text-xs"
              >
                <div>
                  <div className="font-medium text-[var(--text-primary)]">
                    {alert.product_title} · {alert.variant_label}
                  </div>
                  <div className="mt-0.5 font-mono text-[11px] text-[var(--text-secondary)]">
                    Target:{" "}
                    {alert.target_price_inr ? formatINR(Number(alert.target_price_inr)) : "—"}{" "}
                    · Cooldown: {alert.cooldown_hours}h · Triggered: {alert.trigger_count}x
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge
                    label={alert.is_active ? "Active" : "Paused"}
                    tone={alert.is_active ? "ok" : "warn"}
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      await updatePriceAlert(alert.id, { is_active: !alert.is_active });
                      void loadAll();
                    }}
                    className="rounded-md border border-[var(--border-subtle)] px-2.5 py-1 text-[11px] text-[var(--text-primary)]"
                  >
                    {alert.is_active ? "Pause" : "Resume"}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await deletePriceAlert(alert.id);
                      void loadAll();
                    }}
                    className="rounded-md border border-rose-500/40 px-2.5 py-1 text-[11px] text-rose-300"
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-[var(--text-primary)]">Notification Inbox</h2>
          {unreadCount > 0 && (
            <button
              type="button"
              onClick={async () => {
                await markAllNotificationsRead();
                void loadAll();
              }}
              className="text-xs text-[var(--accent)] hover:underline"
            >
              Mark all read
            </button>
          )}
        </div>
        {notifications.length === 0 ? (
          <p className="text-xs text-[var(--text-secondary)]">Your inbox is clear.</p>
        ) : (
          <div className="space-y-2">
            {notifications.map((n) => (
              <div
                key={n.id}
                className={`flex flex-wrap items-start justify-between gap-3 rounded-lg border px-4 py-3 text-xs ${
                  n.read_at
                    ? "border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[var(--text-secondary)]"
                    : "border-[var(--accent)]/40 bg-[#171d2a] text-[var(--text-primary)]"
                }`}
              >
                <div>
                  <div className="font-semibold">{n.title}</div>
                  <p className="mt-0.5 text-[11px] opacity-90">{n.body}</p>
                </div>
                {!n.read_at && (
                  <button
                    type="button"
                    onClick={async () => {
                      await markNotificationRead(n.id);
                      void loadAll();
                    }}
                    className="text-[11px] text-[var(--accent)] hover:underline"
                  >
                    Mark read
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}
