"use client";

import React from "react";

interface BrandLogoProps {
  /** When true, plays a single restrained specular highlight pass across the IE badge. */
  sheen?: boolean;
  className?: string;
}

export function BrandLogo({ sheen = false, className }: BrandLogoProps) {
  return (
    <span
      className={`inline-flex items-center gap-2.5 whitespace-nowrap text-[14px] font-semibold tracking-tight text-[var(--text-primary)]${
        className ? ` ${className}` : ""
      }`}
    >
      <span
        aria-hidden="true"
        className="relative inline-flex h-6 w-6 items-center justify-center overflow-hidden rounded-[6px] border border-[var(--border-strong)] bg-[var(--btn-primary-bg)] font-mono text-[10px] font-semibold text-[var(--btn-primary-ink)]"
      >
        <span className="relative z-10">IE</span>
        {sheen && (
          <span
            aria-hidden="true"
            className="ie-logo-sheen pointer-events-none absolute inset-0 z-20"
          />
        )}
      </span>
      <span>InsightEd</span>
    </span>
  );
}
