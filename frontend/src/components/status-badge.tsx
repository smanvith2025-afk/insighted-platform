import React from "react";

export type BadgeTone = "ok" | "warn" | "error" | "neutral";

interface StatusBadgeProps {
  label: string;
  tone?: BadgeTone;
}

const TONE_STYLES: Record<BadgeTone, React.CSSProperties> = {
  ok: {
    backgroundColor: "var(--ok-bg)",
    borderColor: "var(--ok-border)",
    color: "var(--ok-text)",
  },
  warn: {
    backgroundColor: "var(--warn-bg)",
    borderColor: "var(--warn-border)",
    color: "var(--warn-text)",
  },
  error: {
    backgroundColor: "var(--error-bg)",
    borderColor: "var(--error-border)",
    color: "var(--error-text)",
  },
  neutral: {
    backgroundColor: "var(--bg-elevated)",
    borderColor: "var(--border-subtle)",
    color: "var(--text-secondary)",
  },
};

export function StatusBadge({ label, tone = "neutral" }: StatusBadgeProps) {
  return (
    <span
      style={TONE_STYLES[tone]}
      className="inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium leading-tight tracking-tight"
    >
      {label}
    </span>
  );
}
