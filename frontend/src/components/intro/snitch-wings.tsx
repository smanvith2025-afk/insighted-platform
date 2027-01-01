"use client";

import React from "react";
import { motion } from "framer-motion";

export type WingStage = "hidden" | "unfolding" | "flutter" | "retracting";

interface SnitchWingsProps {
  stage: WingStage;
  compact?: boolean;
}

const EASE_UNFOLD = [0.4, 0.0, 0.2, 1] as const;
const EASE_RETRACT = [0.32, 0.0, 0.2, 1] as const;

/**
 * Layered horological metallic wings inspired by the mechanical elegance of the Golden Snitch.
 * Each wing renders a swept leading-edge spar and 7 individually contoured brushed Apple-silver / satin-titanium
 * feather blades with central rachis ribs and specular edge highlights, emerging symmetrically from
 * behind the left and right shoulders of the central InsightEd brand emblem.
 */
function SingleMetallicWing({
  side,
  stage,
  compact = false,
}: {
  side: "left" | "right";
  stage: WingStage;
  compact?: boolean;
}) {
  const gradPrefix = `ie-wing-${side}`;
  const isRight = side === "right";
  const shoulderPx = compact ? 42 : 44;
  const wingWidth = compact ? 64 : 106;
  const wingHeight = compact ? 29 : 47;

  // Main wing assembly kinematics (SVG extends leftward in local coordinates; right side mirrors via scaleX(-1)).
  const mainVariants = {
    hidden: {
      opacity: 0,
      scaleX: 0.14,
      scaleY: 0.52,
      rotate: -32,
    },
    unfolding: {
      opacity: 1,
      scaleX: 1,
      scaleY: 1,
      rotate: 0,
      transition: {
        duration: 0.92,
        ease: EASE_UNFOLD,
        opacity: { duration: 0.45, ease: "easeOut" as const },
      },
    },
    flutter: {
      opacity: 1,
      scaleX: [1, 0.985, 1.012, 0.994, 1],
      scaleY: [1, 0.955, 1.022, 0.982, 1],
      rotate: [0, 3.4, -2.1, 1.3, 0],
      transition: {
        duration: 0.72,
        ease: "easeInOut" as const,
        times: [0, 0.26, 0.54, 0.78, 1],
      },
    },
    retracting: {
      opacity: [1, 0.92, 0],
      scaleX: [1, 0.88, 0.16],
      scaleY: [1, 0.92, 0.48],
      rotate: [0, -4, -30],
      transition: {
        duration: 1.25,
        ease: EASE_RETRACT,
        times: [0, 0.36, 1],
      },
    },
  };

  // Subtle differential fanning of the outer, middle, and inner feather tiers
  const outerTierRotate =
    stage === "hidden"
      ? -14
      : stage === "retracting"
        ? -12
        : stage === "flutter"
          ? [0, 2.4, -1.5, 0.9, 0]
          : 0;

  const innerTierRotate =
    stage === "hidden"
      ? 10
      : stage === "retracting"
        ? 9
        : stage === "flutter"
          ? [0, -1.8, 1.2, -0.6, 0]
          : 0;

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute top-1/2 select-none"
      style={{
        // Anchor behind the left and right shoulders of the [IE] InsightEd lockup
        ...(isRight
          ? { left: `calc(50% + ${shoulderPx}px)`, transform: "translateY(-54%) scaleX(-1)" }
          : { right: `calc(50% + ${shoulderPx}px)`, transform: "translateY(-54%)" }),
        width: `${wingWidth}px`,
        height: `${wingHeight}px`,
      }}
    >
      <motion.svg
        viewBox="0 0 180 78"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="h-full w-full overflow-visible"
        style={{
          transformOrigin: "174px 44px",
          filter: "drop-shadow(0 6px 14px rgba(0, 0, 0, 0.55))",
        }}
        initial="hidden"
        animate={stage}
        variants={mainVariants}
      >
        <defs>
          {/* Brushed Apple-silver leading spar gradient */}
          <linearGradient id={`${gradPrefix}-spar`} x1="176" y1="44" x2="6" y2="12" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#B8C0CC" stopOpacity="0.95" />
            <stop offset="38%" stopColor="#F8FAFC" stopOpacity="0.98" />
            <stop offset="72%" stopColor="#D1D5DB" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.72" />
          </linearGradient>

          {/* Translucent metallic primary feather vane */}
          <linearGradient id={`${gradPrefix}-vane-hi`} x1="170" y1="36" x2="12" y2="20" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#CBD5E1" stopOpacity="0.34" />
            <stop offset="45%" stopColor="#F1F5F9" stopOpacity="0.28" />
            <stop offset="82%" stopColor="#E2E8F0" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.08" />
          </linearGradient>

          {/* Slightly deeper satin titanium secondary feather vane */}
          <linearGradient id={`${gradPrefix}-vane-mid`} x1="168" y1="44" x2="36" y2="48" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#9CA3AF" stopOpacity="0.28" />
            <stop offset="52%" stopColor="#E5E7EB" stopOpacity="0.2" />
            <stop offset="100%" stopColor="#94A3B8" stopOpacity="0.06" />
          </linearGradient>

          {/* Specular chamfer stroke along each feather blade */}
          <linearGradient id={`${gradPrefix}-edge`} x1="172" y1="40" x2="8" y2="14" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#CBD5E1" stopOpacity="0.75" />
            <stop offset="50%" stopColor="#FFFFFF" stopOpacity="0.82" />
            <stop offset="85%" stopColor="#D1D5DB" stopOpacity="0.48" />
            <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.22" />
          </linearGradient>

          {/* Fine brushed-silver internal rib / rachis */}
          <linearGradient id={`${gradPrefix}-rib`} x1="170" y1="44" x2="18" y2="22" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#E2E8F0" stopOpacity="0.62" />
            <stop offset="65%" stopColor="#F8FAFC" stopOpacity="0.42" />
            <stop offset="100%" stopColor="#CBD5E1" stopOpacity="0.1" />
          </linearGradient>
        </defs>

        {/* Inner covert / secondary feather tier (blades 5, 6, 7) */}
        <motion.g
          style={{ transformOrigin: "172px 45px" }}
          animate={{ rotate: innerTierRotate }}
          transition={{
            duration: stage === "flutter" ? 0.72 : 0.96,
            delay: stage === "unfolding" ? 0.1 : 0,
            ease: stage === "flutter" ? "easeInOut" : EASE_UNFOLD,
          }}
        >
          {/* Blade 7 — innermost delicate covert */}
          <path
            d="M172 46 C154 53, 132 61, 110 66 C122 57, 145 48, 170 44 Z"
            fill={`url(#${gradPrefix}-vane-mid)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.55"
          />
          <path d="M170 45 C148 53, 128 60, 113 65" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.4" />

          {/* Blade 6 — lower secondary feather */}
          <path
            d="M172 45 C148 51, 116 58, 86 62 C102 52, 138 44, 170 42 Z"
            fill={`url(#${gradPrefix}-vane-mid)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.55"
          />
          <path d="M170 43.5 C142 49, 112 56, 90 60.5" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.42" />

          {/* Blade 5 — mid-inner secondary feather */}
          <path
            d="M172 44 C140 47, 102 52, 66 54 C86 44, 130 39, 170 41 Z"
            fill={`url(#${gradPrefix}-vane-mid)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.6"
          />
          <path d="M170 42.5 C136 45, 98 49, 70 52.5" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.45" />
        </motion.g>

        {/* Middle primary feather tier (blades 3 & 4) */}
        <g>
          {/* Blade 4 — central structural feather */}
          <path
            d="M173 43 C134 42, 86 43, 46 44 C68 35, 122 34, 171 39.5 Z"
            fill={`url(#${gradPrefix}-vane-hi)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.62"
          />
          <path d="M171 41 C130 39.5, 84 40.5, 50 43" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.48" />
          {/* Micro filigree barbules */}
          <path
            d="M132 39.5 L122 36.8 M112 39.8 L101 37 M92 40.5 L81 37.8 M72 41.4 L62 39"
            stroke="#F4F4F5"
            strokeOpacity="0.22"
            strokeWidth="0.35"
          />

          {/* Blade 3 — long upper-mid primary feather */}
          <path
            d="M173 42 C128 36, 72 33, 28 33 C52 25, 114 28, 171 38 Z"
            fill={`url(#${gradPrefix}-vane-hi)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.65"
          />
          <path d="M171 39.8 C124 33, 70 30.5, 32 32" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.5" />
          <path
            d="M136 34.5 L124 31.2 M114 32.8 L102 29.6 M92 31.6 L80 28.6 M68 31 L57 28.4"
            stroke="#F4F4F5"
            strokeOpacity="0.25"
            strokeWidth="0.35"
          />
        </g>

        {/* Outer primary wingtip tier + leading architectural spar (blades 1 & 2) */}
        <motion.g
          style={{ transformOrigin: "173px 41px" }}
          animate={{ rotate: outerTierRotate }}
          transition={{
            duration: stage === "flutter" ? 0.72 : 0.88,
            delay: stage === "unfolding" ? 0.04 : 0,
            ease: stage === "flutter" ? "easeInOut" : EASE_UNFOLD,
          }}
        >
          {/* Blade 2 — sub-leading long primary */}
          <path
            d="M174 41 C124 30, 62 23, 14 21 C40 15.5, 108 21, 172 36.5 Z"
            fill={`url(#${gradPrefix}-vane-hi)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.68"
          />
          <path d="M172 38.5 C120 27, 60 20.5, 18 20.2" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.52" />
          <path
            d="M138 29.5 L125 25.8 M114 25.6 L101 22.2 M90 22.6 L77 19.6 M64 20.4 L52 17.8 M40 19.6 L30 17.6"
            stroke="#F8FAFC"
            strokeOpacity="0.28"
            strokeWidth="0.36"
          />

          {/* Blade 1 — outermost razor-tapered primary wingtip */}
          <path
            d="M174 40 C122 24, 56 13, 3 9.5 C30 6.5, 102 15, 173 35.5 Z"
            fill={`url(#${gradPrefix}-vane-hi)`}
            stroke={`url(#${gradPrefix}-edge)`}
            strokeWidth="0.72"
          />
          <path d="M173 37.5 C118 21.5, 54 11.5, 7 9.5" stroke={`url(#${gradPrefix}-rib)`} strokeWidth="0.55" />

          {/* Swept horological leading-edge metallic spar */}
          <path
            d="M175 39.5 C132 23.5, 68 11, 3 9.5"
            stroke={`url(#${gradPrefix}-spar)`}
            strokeWidth="1.15"
            strokeLinecap="round"
          />

          {/* Subtle articulated hinge collar tucked right behind the logo edge */}
          <circle
            cx="174.5"
            cy="41.5"
            r="2.2"
            fill="#E2E8F0"
            fillOpacity="0.88"
            stroke="#FFFFFF"
            strokeOpacity="0.7"
            strokeWidth="0.5"
          />
        </motion.g>
      </motion.svg>
    </div>
  );
}

export function SnitchWings({ stage, compact = false }: SnitchWingsProps) {
  return (
    <div
      data-testid="intro-snitch-wings"
      data-wing-stage={stage}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 z-0 flex items-center justify-center overflow-visible"
    >
      <SingleMetallicWing side="left" stage={stage} compact={compact} />
      <SingleMetallicWing side="right" stage={stage} compact={compact} />
    </div>
  );
}
