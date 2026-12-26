"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import { EASE_APPLE } from "@/components/motion/motion-primitives";
import { useTheme } from "@/components/theme-provider";

const EASE_FIN_UNFOLD = [0.22, 1, 0.36, 1] as const;

/**
 * Architectural metallic aero-fins flanking the studio laptop hero.
 * Shares the champagne-silver / satin-titanium + mineral-teal visual DNA of the brand intro wings
 * while remaining structurally distinct: clean faceted industrial louvers rather than curved feathers.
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
          ? "-right-3 h-[74%] w-[72px] sm:-right-14 sm:h-[82%] sm:w-[128px] md:-right-[74px] md:w-[148px]"
          : "-left-3 h-[74%] w-[72px] sm:-left-14 sm:h-[82%] sm:w-[128px] md:-left-[74px] md:w-[148px]"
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
                <stop offset="0%" stopColor="#D6B98C" stopOpacity="0.86" />
                <stop offset="52%" stopColor="#EFE3CE" stopOpacity="0.94" />
                <stop offset="100%" stopColor="#C9A26B" stopOpacity="0.34" />
              </>
            ) : (
              <>
                <stop offset="0%" stopColor="#E6B265" stopOpacity="0.32" />
                <stop offset="50%" stopColor="#F8DFB4" stopOpacity="0.20" />
                <stop offset="100%" stopColor="#B87D32" stopOpacity="0.04" />
              </>
            )}
          </linearGradient>

          <linearGradient id={`${gid}-panel-mid`} x1="156" y1="138" x2="24" y2="104" gradientUnits="userSpaceOnUse">
            {isLight ? (
              <>
                <stop offset="0%" stopColor="#CCA978" stopOpacity="0.78" />
                <stop offset="58%" stopColor="#E7D7BE" stopOpacity="0.86" />
                <stop offset="100%" stopColor="#B9915A" stopOpacity="0.28" />
              </>
            ) : (
              <>
                <stop offset="0%" stopColor="#D19A4E" stopOpacity="0.24" />
                <stop offset="56%" stopColor="#F3D6A4" stopOpacity="0.14" />
                <stop offset="100%" stopColor="#8F6024" stopOpacity="0.03" />
              </>
            )}
          </linearGradient>

          <linearGradient id={`${gid}-edge`} x1="154" y1="128" x2="8" y2="46" gradientUnits="userSpaceOnUse">
            {isLight ? (
              <>
                <stop offset="0%" stopColor="#8F6834" stopOpacity="0.62" />
                <stop offset="55%" stopColor="#A67C44" stopOpacity="0.46" />
                <stop offset="100%" stopColor="#C49A5E" stopOpacity="0.28" />
              </>
            ) : (
              <>
                <stop offset="0%" stopColor="#F5CA82" stopOpacity="0.72" />
                <stop offset="52%" stopColor="#FFF0D2" stopOpacity="0.56" />
                <stop offset="100%" stopColor="#D49542" stopOpacity="0.26" />
              </>
            )}
          </linearGradient>

          <linearGradient id={`${gid}-accent`} x1="150" y1="124" x2="22" y2="62" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={isLight ? "#A67C44" : "#F3C376"} stopOpacity={isLight ? "0.48" : "0.62"} />
            <stop offset="100%" stopColor={isLight ? "#D6B98C" : "#B87D32"} stopOpacity="0.08" />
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

        {/* Tier 1 — Primary upper swept champagne-titanium architectural blade */}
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

/** Precision vector studio laptop fallback so the hero stage is never empty even if image loading fails. */
function StudioLaptopVectorFallback() {
  return (
    <div
      data-testid="hero-laptop-fallback"
      className="flex h-full w-full items-center justify-center bg-[#0a0a0b] p-6"
    >
      <svg
        viewBox="0 0 640 360"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        role="img"
        aria-label="Precision aluminum engineering laptop"
        className="h-full w-full max-w-[540px]"
      >
        <defs>
          <linearGradient id="fb-lid" x1="160" y1="40" x2="480" y2="235" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#D4D4D8" />
            <stop offset="50%" stopColor="#71717A" />
            <stop offset="100%" stopColor="#3F3F46" />
          </linearGradient>
          <linearGradient id="fb-screen" x1="175" y1="56" x2="465" y2="225" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#141619" />
            <stop offset="48%" stopColor="#1F292B" />
            <stop offset="100%" stopColor="#0E0F12" />
          </linearGradient>
          <linearGradient id="fb-wave" x1="180" y1="185" x2="465" y2="98" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#E5DBC8" stopOpacity="0.18" />
            <stop offset="52%" stopColor="#F4F4F5" stopOpacity="0.82" />
            <stop offset="100%" stopColor="#5EA8A7" stopOpacity="0.58" />
          </linearGradient>
          <linearGradient id="fb-deck" x1="110" y1="238" x2="530" y2="305" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#E4E4E7" />
            <stop offset="55%" stopColor="#A1A1AA" />
            <stop offset="100%" stopColor="#52525B" />
          </linearGradient>
        </defs>
        <rect x="168" y="44" width="304" height="194" rx="12" fill="#111114" stroke="url(#fb-lid)" strokeWidth="3" />
        <rect x="178" y="54" width="284" height="172" rx="6" fill="url(#fb-screen)" />
        <path
          d="M180 176 C248 188, 332 146, 460 102 L460 136 C344 172, 256 206, 180 198 Z"
          fill="url(#fb-wave)"
        />
        <path d="M168 240 L472 240 L534 294 C538 298, 534 304, 526 304 L114 304 C106 304, 102 298, 106 294 Z" fill="url(#fb-deck)" />
        <path d="M184 248 L456 248 L482 276 L158 276 Z" fill="#1F1F23" />
        <path d="M272 281 L368 281 L376 298 L264 298 Z" fill="#A1A1AA" fillOpacity="0.55" />
        <rect x="292" y="302" width="56" height="4" rx="2" fill="#F4F4F5" />
      </svg>
    </div>
  );
}

export function HeroLaptopStage({ ready = true }: { ready?: boolean }) {
  const { theme } = useTheme();
  const [imgError, setImgError] = useState(false);
  const isLight = theme === "light";

  return (
    <motion.div
      data-testid="hero-laptop-stage"
      initial={{ opacity: 0, y: 18, scale: 0.978 }}
      animate={ready ? { opacity: 1, y: 0, scale: 1 } : { opacity: 0, y: 18, scale: 0.978 }}
      transition={{ duration: 0.72, delay: ready ? 0.1 : 0, ease: EASE_APPLE }}
      className="relative mx-auto w-full max-w-[660px] select-none overflow-visible"
    >
      {/* Delicate ambient champagne-gold studio halo behind laptop + fins */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -inset-x-10 -top-8 -bottom-6 overflow-hidden rounded-full opacity-75 blur-3xl"
        style={{
          background: isLight
            ? "radial-gradient(ellipse 66% 54% at 50% 52%, rgba(196, 146, 74, 0.16), rgba(214, 185, 140, 0.12) 48%, transparent 76%)"
            : "radial-gradient(ellipse 68% 56% at 50% 54%, rgba(232, 174, 88, 0.18), rgba(247, 208, 142, 0.08) 48%, transparent 76%)",
        }}
      />

      {/* Symmetrical wing-inspired architectural fins matched to champagne-gold */}
      <div data-testid="hero-laptop-wings" aria-hidden="true">
        <ArchitecturalHeroFins side="left" ready={ready} isLight={isLight} />
        <ArchitecturalHeroFins side="right" ready={ready} isLight={isLight} />
      </div>

      {/* Seamless edge-feathered hero visual — melts into the stage without a pasted box border */}
      <div
        className={`relative z-10 overflow-hidden ${
          isLight
            ? "rounded-3xl bg-[#070605] shadow-[0_24px_60px_-20px_rgba(32,24,14,0.38)]"
            : ""
        }`}
        style={
          isLight
            ? undefined
            : {
                WebkitMaskImage:
                  "radial-gradient(ellipse 84% 82% at 50% 52%, #000 48%, rgba(0,0,0,0.62) 70%, rgba(0,0,0,0.12) 88%, transparent 98%)",
                maskImage:
                  "radial-gradient(ellipse 84% 82% at 50% 52%, #000 48%, rgba(0,0,0,0.62) 70%, rgba(0,0,0,0.12) 88%, transparent 98%)",
              }
        }
      >
        <div className="relative aspect-[16/9] w-full overflow-hidden">
          {!imgError ? (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              src="/images/hero-laptop.jpg"
              alt="InsightEd — Explore, Compare, Choose Smarter"
              loading="eager"
              decoding="async"
              fetchPriority="high"
              onError={() => setImgError(true)}
              className="block h-full w-full object-cover object-center transition-transform duration-700 ease-out hover:scale-[1.015]"
            />
          ) : (
            <StudioLaptopVectorFallback />
          )}

          {/* Soft peripheral blend vignette so edges fuse naturally into the surrounding canvas */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0"
            style={{
              background: isLight
                ? "radial-gradient(ellipse 94% 90% at 50% 50%, transparent 68%, rgba(7,6,5,0.45) 100%)"
                : "radial-gradient(ellipse 92% 88% at 50% 50%, transparent 62%, rgba(9,9,11,0.55) 86%, rgba(9,9,11,0.92) 100%)",
            }}
          />
        </div>
      </div>

      {/* Grounded hairline champagne-gold studio horizon */}
      <div
        aria-hidden="true"
        className="relative z-10 mx-auto mt-1 h-px w-2/3 opacity-75"
        style={{
          background: isLight
            ? "linear-gradient(90deg, transparent, rgba(166,124,68,0.34), transparent)"
            : "linear-gradient(90deg, transparent, rgba(243,195,118,0.36), transparent)",
        }}
      />
    </motion.div>
  );
}
