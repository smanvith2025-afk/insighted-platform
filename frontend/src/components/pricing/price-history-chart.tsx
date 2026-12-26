"use client";

import React from "react";
import type { PriceHistoryResponse, PricePoint } from "@/lib/discovery-pricing-api";
import { formatINR } from "@/lib/format";

function buildSegments(
  points: Array<{ x: number; y: number; point: PricePoint }>,
): Array<Array<{ x: number; y: number; point: PricePoint }>> {
  const segments: Array<Array<{ x: number; y: number; point: PricePoint }>> = [];
  let current: Array<{ x: number; y: number; point: PricePoint }> = [];
  for (const item of points) {
    current.push(item);
    if (item.point.gap_after) {
      segments.push(current);
      current = [];
    }
  }
  if (current.length > 0) {
    segments.push(current);
  }
  return segments;
}

export function PriceHistoryChart({ history }: { history: PriceHistoryResponse }) {
  const activePoints = history.series.filter((p) => p.effective_status !== "retracted" && p.record_kind !== "retraction");
  const { summary } = history;

  const latestPoint = activePoints[activePoints.length - 1] ?? null;
  const isIntlRefSeries = history.notices.some((n) => n.toLowerCase().includes("international reference"));

  if (!history.has_sufficient_data || activePoints.length < 2) {
    return (
      <div className="space-y-3">
        {activePoints.length > 0 && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">
                {isIntlRefSeries ? "Latest Intl. Ref." : "Latest Observed"}
              </div>
              <div className="mt-1 font-mono text-sm font-semibold text-[var(--text-primary)]">
                {latestPoint ? formatINR(Number(latestPoint.amount_inr)) : "—"}
              </div>
            </div>
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Min Observed</div>
              <div className="mt-1 font-mono text-sm font-semibold text-emerald-300">
                {summary.min_observed_inr ? formatINR(Number(summary.min_observed_inr)) : "—"}
              </div>
            </div>
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Max Observed</div>
              <div className="mt-1 font-mono text-sm font-semibold text-amber-300">
                {summary.max_observed_inr ? formatINR(Number(summary.max_observed_inr)) : "—"}
              </div>
            </div>
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
              <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Observed Period</div>
              <div className="mt-1 font-mono text-xs font-semibold text-[var(--text-primary)]">
                {summary.first_observed_at
                  ? new Date(summary.first_observed_at).toLocaleDateString("en-IN")
                  : "—"}
              </div>
            </div>
          </div>
        )}
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-center">
          <p className="text-sm font-medium text-[var(--text-primary)]">
            {activePoints.length > 0
              ? isIntlRefSeries
                ? "Single international reference snapshot recorded"
                : "Early price history snapshot recorded"
              : "Insufficient verified price history"}
          </p>
          <p className="mt-1.5 text-xs text-[var(--text-secondary)]">
            {summary.insufficient_data_reason ??
              "At least three distinct observation days are required before rendering a trend line. InsightEd never fabricates historical prices."}
          </p>
          <p className="mt-2 font-mono text-[11px] text-[var(--text-secondary)]">
            Observed points: {summary.observation_count} · Distinct days: {summary.distinct_days}
          </p>
          {history.notices.length > 0 && (
            <p className="mt-2 text-[11px] text-[var(--text-muted)]">{history.notices.join(" ")}</p>
          )}
        </div>
      </div>
    );
  }

  const values = activePoints.map((p) => Number(p.amount_inr)).filter((n) => Number.isFinite(n));
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const spanVal = maxVal - minVal || 1;

  const times = activePoints.map((p) => new Date(p.observed_at).getTime());
  const minT = Math.min(...times);
  const maxT = Math.max(...times);
  const spanT = maxT - minT || 1;

  const width = 640;
  const height = 200;
  const padX = 48;
  const padY = 20;

  const plotted = activePoints.map((point, idx) => {
    const val = Number(point.amount_inr);
    const t = times[idx] ?? minT;
    const x = padX + ((t - minT) / spanT) * (width - padX * 2);
    const y = height - padY - ((val - minVal) / spanVal) * (height - padY * 2);
    return { x, y, point };
  });

  const segments = buildSegments(plotted);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Min Observed</div>
          <div className="mt-1 font-mono text-sm font-semibold text-emerald-300">
            {summary.min_observed_inr ? formatINR(Number(summary.min_observed_inr)) : "—"}
          </div>
        </div>
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Median</div>
          <div className="mt-1 font-mono text-sm font-semibold text-[var(--text-primary)]">
            {summary.median_observed_inr ? formatINR(Number(summary.median_observed_inr)) : "—"}
          </div>
        </div>
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Max Observed</div>
          <div className="mt-1 font-mono text-sm font-semibold text-amber-300">
            {summary.max_observed_inr ? formatINR(Number(summary.max_observed_inr)) : "—"}
          </div>
        </div>
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3">
          <div className="text-[10px] uppercase tracking-wider text-[var(--text-secondary)]">Trend</div>
          <div className="mt-1 font-mono text-sm font-semibold capitalize text-[var(--accent)]">
            {summary.trend_direction ?? "Unknown"} ({summary.distinct_days}d)
          </div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label="Observed price history chart"
          className="h-48 w-full min-w-[320px]"
        >
          <line x1={padX} y1={padY} x2={width - padX} y2={padY} stroke="var(--border-subtle)" strokeDasharray="3 3" />
          <line
            x1={padX}
            y1={height - padY}
            x2={width - padX}
            y2={height - padY}
            stroke="var(--border-subtle)"
          />
          <text x={4} y={padY + 4} fill="var(--text-muted)" fontSize="10" fontFamily="monospace">
            {formatINR(maxVal)}
          </text>
          <text x={4} y={height - padY + 4} fill="var(--text-muted)" fontSize="10" fontFamily="monospace">
            {formatINR(minVal)}
          </text>
          {segments.map((seg, sIdx) =>
            seg.length > 1 ? (
              <polyline
                key={`seg-${sIdx}`}
                data-segment-index={sIdx}
                fill="none"
                stroke="var(--accent)"
                strokeWidth="2"
                points={seg.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ")}
              />
            ) : null,
          )}
          {plotted.map((item) => (
            <circle
              key={item.point.id}
              cx={item.x}
              cy={item.y}
              r={3.5}
              fill="var(--accent)"
              stroke="var(--bg-canvas)"
              strokeWidth="1.5"
            >
              <title>
                {new Date(item.point.observed_at).toLocaleDateString("en-IN")}:{" "}
                {formatINR(Number(item.point.amount_inr))} ({item.point.price_state})
              </title>
            </circle>
          ))}
        </svg>
        {history.gap_notice && (
          <p className="mt-2 text-[11px] text-amber-300">{history.gap_notice}</p>
        )}
      </div>
    </div>
  );
}
