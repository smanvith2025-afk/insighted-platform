"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import { EASE_APPLE } from "@/components/motion/motion-primitives";
import { useTheme } from "@/components/theme-provider";

const EASE_FIN_UNFOLD = [0.22, 1, 0.36, 1] as const;

/**
 * Architectural brushed-silver aero-fins flanking the central InsightEd studio emblem.
 * Matches Apple's anodized silver / satin titanium finish in both dark and light modes.
 */
function ArchitecturalHeroFins({
  side,
  ready,
  isLight,
}: {
  side: "left" | "right";
  ready: boolean;
  isLight: boolean;
}) {
  const isRight = side === "right";
  const gid = `ie-hero-fin-${side}`;

  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none absolute top-1/2 z-0 -translate-y-1/2 select-none ${
        isRight
          ? "-right-2 h-[72%] w-[72px] sm:-right-12 sm:h-[82%] sm:w-[128px] md:-right-[68px] md:w-[148px]"
          : "-left-2 h-[72%] w-[72px] sm:-left-12 sm:h-[82%] sm:w-[128px] md:-left-[68px] md:w-[148px]"
      }`}
    >
      <svg
        viewBox="0 0 160 240"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={`h-full w-full overflow-visible${isRight ? " -scale-x-100" : ""}`}
      >
        <defs>
          <linearGradient id={`${gid}-panel-top`} x1="156" y1="126" x2="10" y2="48" gradientUnits="userSpaceOnUse">
            {isLight ? (
              <>
                <stop offset="0%" stopColor="#CBD5E1" stopOpacity="0.88" />
                <stop offset="52%" stopColor="#F1F5F9" stopOpacity="0.95" />
                <stop offset="100%" stopColor="#94A3B8" stopOpacity="0.34" />
              </>
            ) : (
              <>
                <stop offset="0%" stopColor="#E2E8F0" stopOpacity="0.28" />
                <stop offset="50%" stopColor="#F8FAFC" stopOpacity="0.16" />
                <stop offset="100%" stopColor="#64748B" stopOpacity="0.04" />
              </>
            )}
          </linearGradient>

          <linearGradient id={`${gid}-panel-mid`} x1="156" y1="138" x2="24" y2="104" gradientUnits="userSpaceOnUse">
            {isLight ? (
              <>
                <stop offset="0%" stopColor="#B8C2D0" stopOpacity="0.78" />
                <stop offset="58%" stopColor="#E2E8F0" stopOpacity="0.86" />
                <stop offset="100%" stopColor="#94A3B8" stopOpacity="0.26" />
              </>
            ) : (
              <>
                <stop offset="0%" stopColor="#CBD5E1" stopOpacity="0.22" />
                <stop offset="56%" stopColor="#F1F5F9" stopOpacity="0.12" />
                <stop offset="100%" stopColor="#64748B" stopOpacity="0.03" />
              </>
            )}
          </linearGradient>

          <linearGradient id={`${gid}-edge`} x1="154" y1="128" x2="8" y2="46" gradientUnits="userSpaceOnUse">
            {isLight ? (
              <>
                <stop offset="0%" stopColor="#64748B" stopOpacity="0.58" />
                <stop offset="55%" stopColor="#94A3B8" stopOpacity="0.46" />
                <stop offset="100%" stopColor="#CBD5E1" stopOpacity="0.26" />
              </>
            ) : (
              <>
                <stop offset="0%" stopColor="#E2E8F0" stopOpacity="0.68" />
                <stop offset="52%" stopColor="#FFFFFF" stopOpacity="0.54" />
                <stop offset="100%" stopColor="#94A3B8" stopOpacity="0.24" />
              </>
            )}
          </linearGradient>

          <linearGradient id={`${gid}-accent`} x1="150" y1="124" x2="22" y2="62" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={isLight ? "#64748B" : "#E2E8F0"} stopOpacity={isLight ? "0.45" : "0.56"} />
            <stop offset="100%" stopColor={isLight ? "#CBD5E1" : "#64748B"} stopOpacity="0.08" />
          </linearGradient>
        </defs>

        {/* Tier 3 — Lower overlapping tapered architectural foil */}
        <motion.g
          style={{ transformOrigin: "156px 156px" }}
          initial={{ opacity: 0, x: 34, rotate: -10, scaleX: 0.72 }}
          animate={
            ready
              ? { opacity: 1, x: 0, rotate: 0, scaleX: 1 }
              : { opacity: 0, x: 34, rotate: -10, scaleX: 0.72 }
          }
          transition={{ duration: 0.98, delay: ready ? 0.34 : 0, ease: EASE_FIN_UNFOLD }}
        >
          <path
            d="M156 164 C118 158, 78 148, 44 134 C72 132, 114 136, 156 144 Z"
            fill={`url(#${gid}-panel-mid)`}
            stroke={`url(#${gid}-edge)`}
            strokeWidth="0.8"
          />
          <path d="M152 153 C114 147, 78 141, 49 134.5" stroke={`url(#${gid}-accent)`} strokeWidth="0.6" />
        </motion.g>

        {/* Tier 2 — Middle swept architectural aero-vane */}
        <motion.g
          style={{ transformOrigin: "156px 136px" }}
          initial={{ opacity: 0, x: 40, rotate: -12, scaleX: 0.68 }}
          animate={
            ready
              ? { opacity: 1, x: 0, rotate: 0, scaleX: 1 }
              : { opacity: 0, x: 40, rotate: -12, scaleX: 0.68 }
          }
          transition={{ duration: 1.04, delay: ready ? 0.24 : 0, ease: EASE_FIN_UNFOLD }}
        >
          <path
            d="M156 144 C110 130, 62 112, 22 92 C58 94, 108 106, 156 122 Z"
            fill={`url(#${gid}-panel-mid)`}
            stroke={`url(#${gid}-edge)`}
            strokeWidth="0.88"
          />
          <path d="M152 132 C106 118, 62 104, 27 93" stroke={`url(#${gid}-accent)`} strokeWidth="0.68" />
        </motion.g>

        {/* Tier 1 — Primary upper swept brushed-silver architectural blade */}
        <motion.g
          style={{ transformOrigin: "156px 116px" }}
          initial={{ opacity: 0, x: 46, rotate: -15, scaleX: 0.64 }}
          animate={
            ready
              ? { opacity: 1, x: 0, rotate: 0, scaleX: 1 }
              : { opacity: 0, x: 46, rotate: -15, scaleX: 0.64 }
          }
          transition={{ duration: 1.1, delay: ready ? 0.14 : 0, ease: EASE_FIN_UNFOLD }}
        >
          <path
            d="M156 124 C104 102, 50 76, 8 48 C48 54, 104 76, 156 100 Z"
            fill={`url(#${gid}-panel-top)`}
            stroke={`url(#${gid}-edge)`}
            strokeWidth="0.95"
          />
          <path d="M152 111 C100 89, 52 68, 14 49.5" stroke={`url(#${gid}-accent)`} strokeWidth="0.75" />
        </motion.g>
      </svg>
    </div>
  );
}

/** Precision Apple-silver InsightEd emblem vector fallback if logo image fails to load. */
function SilverLogoVectorFallback({ isLight }: { isLight: boolean }) {
  return (
    <div
      data-testid="hero-laptop-fallback"
      className="flex h-44 w-full items-center justify-center sm:h-52 md:h-56"
    >
      <svg
        viewBox="0 0 220 250"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        role="img"
        aria-label="InsightEd silver emblem"
        className="h-full w-auto"
      >
        <defs>
          <linearGradient id="ie-fb-cap" x1="60" y1="54" x2="128" y2="108" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={isLight ? "#8C929D" : "#FFFFFF"} />
            <stop offset="55%" stopColor={isLight ? "#636973" : "#D4D8E0"} />
            <stop offset="100%" stopColor={isLight ? "#4B505A" : "#9CA3AF"} />
          </linearGradient>
          <linearGradient id="ie-fb-ring" x1="40" y1="30" x2="180" y2="170" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={isLight ? "#8E8E93" : "#E5E7EB"} />
            <stop offset="100%" stopColor={isLight ? "#6E6E73" : "#9CA3AF"} />
          </linearGradient>
        </defs>
        <circle cx="110" cy="96" r="74" stroke="url(#ie-fb-ring)" strokeWidth="4.5" />
        <text
          x="110"
          y="122"
          textAnchor="middle"
          fontSize="68"
          fontWeight="700"
          letterSpacing="-3"
          fill="url(#ie-fb-ring)"
          fontFamily="system-ui, -apple-system, sans-serif"
        >
          IE
        </text>
        <path d="M58 76 L92 56 L124 72 L90 92 Z" fill="url(#ie-fb-cap)" />
        <path d="M72 82 L72 95 C72 100, 108 100, 108 95 L108 82" fill="url(#ie-fb-cap)" />
        <path d="M122 73 L128 100" stroke="url(#ie-fb-cap)" strokeWidth="2.5" strokeLinecap="round" />
        <circle cx="128" cy="102" r="3.5" fill="url(#ie-fb-cap)" />
        <text
          x="110"
          y="222"
          textAnchor="middle"
          fontSize="38"
          fontWeight="700"
          letterSpacing="-1"
          fontFamily="system-ui, -apple-system, sans-serif"
        >
          <tspan fill={isLight ? "#1D1D1F" : "#F5F5F7"}>Insight</tspan>
          <tspan fill={isLight ? "#6E6E73" : "#C4CAD4"}>Ed</tspan>
        </text>
      </svg>
    </div>
  );
}

export function HeroLaptopStage({ ready = true }: { ready?: boolean }) {
  const { theme } = useTheme();
  const [imgError, setImgError] = useState(false);
  const isLight = theme === "light";
  const logoSrc = isLight
    ? "/images/insighted-logo-silver-light.png"
    : "/images/insighted-logo-silver-dark.png";

  return (
    <motion.div
      data-testid="hero-laptop-stage"
      initial={{ opacity: 0, y: 18, scale: 0.978 }}
      animate={ready ? { opacity: 1, y: 0, scale: 1 } : { opacity: 0, y: 18, scale: 0.978 }}
      transition={{ duration: 0.72, delay: ready ? 0.1 : 0, ease: EASE_APPLE }}
      className="relative mx-auto w-full max-w-[560px] select-none overflow-visible py-4 sm:py-6"
    >
      {/* Subtle cool Apple-silver ambient studio halo behind emblem + fins */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -inset-x-10 -top-6 -bottom-4 overflow-hidden rounded-full opacity-80 blur-3xl"
        style={{
          background: isLight
            ? "radial-gradient(ellipse 64% 56% at 50% 50%, rgba(148, 163, 184, 0.16), rgba(203, 213, 225, 0.10) 48%, transparent 76%)"
            : "radial-gradient(ellipse 64% 56% at 50% 50%, rgba(226, 232, 240, 0.14), rgba(148, 163, 184, 0.06) 48%, transparent 76%)",
        }}
      />

      {/* Symmetrical brushed-silver architectural aero-fins */}
      <div data-testid="hero-laptop-wings" aria-hidden="true">
        <ArchitecturalHeroFins side="left" ready={ready} isLight={isLight} />
        <ArchitecturalHeroFins side="right" ready={ready} isLight={isLight} />
      </div>

      {/* Central transparent Apple-silver InsightEd emblem */}
      <div className="relative z-10 flex items-center justify-center px-6">
        {!imgError ? (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={logoSrc}
            alt="InsightEd"
            loading="eager"
            decoding="async"
            fetchPriority="high"
            onError={() => setImgError(true)}
            className="h-44 w-auto object-contain transition-transform duration-700 ease-out hover:scale-[1.02] sm:h-52 md:h-56"
            style={{
              filter: isLight
                ? "drop-shadow(0 12px 26px rgba(15, 23, 42, 0.12))"
                : "drop-shadow(0 18px 36px rgba(0, 0, 0, 0.65))",
            }}
          />
        ) : (
          <SilverLogoVectorFallback isLight={isLight} />
        )}
      </div>

      {/* Grounded hairline Apple-silver studio horizon */}
      <div
        aria-hidden="true"
        className="relative z-10 mx-auto mt-5 h-px w-2/3 opacity-75"
        style={{
          background: isLight
            ? "linear-gradient(90deg, transparent, rgba(100,116,139,0.28), transparent)"
            : "linear-gradient(90deg, transparent, rgba(226,232,240,0.32), transparent)",
        }}
      />
    </motion.div>
  );
}
