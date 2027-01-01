"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { BrandLogo } from "@/components/brand-logo";
import { SnitchWings, type WingStage } from "@/components/intro/snitch-wings";
import { EASE_APPLE } from "@/components/motion/motion-primitives";

export type IntroPhase = "idle" | "intro" | "traveling" | "done";

export const INTRO_STORAGE_KEY = "insighted_intro_seen";

// Slow, silky ease-in-out with a long natural deceleration tail for the 1.65s navbar journey
const EASE_JOURNEY = [0.24, 0.06, 0.16, 1] as const;

// Choreography milestones (approx 4.45s complete opening experience)
const T_WINGS_UNFOLD_MS = 1200; // 0–720ms appearance + 720–1200ms calm central hold
const T_WINGS_FLUTTER_MS = 2060; // 1200–2060ms unfold -> gentle 2-beat mechanical flutter
const T_JOURNEY_START_MS = 2480; // Logo begins slow graceful glide toward navbar
const T_WINGS_RETRACT_MS = 2820; // Brief winged glide, then wings fold inward behind emblem
const T_REVEAL_READY_MS = 3440; // Homepage hero & navbar chrome begin emerging smoothly
const T_FAILSAFE_MS = 5400; // Safety ceiling (settles normally at ~4130ms logo + ~4480ms hero)

let hasEnteredAppInMemory = false;

/** Test helper to reset the in-memory session guard between isolated unit tests. */
export function resetIntroMemoryGuardForTests() {
  hasEnteredAppInMemory = false;
}

interface MeasuredRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

interface FlipGeometry {
  targetRect: MeasuredRect;
  startX: number;
  startY: number;
  startScale: number;
  isCompact: boolean;
}

interface IntroContextValue {
  phase: IntroPhase;
  wingStage: WingStage;
  isLogoTraveling: boolean;
  revealReady: boolean;
  registerLogoAnchor: (el: HTMLElement | null) => void;
}

const IntroContext = createContext<IntroContextValue>({
  phase: "done",
  wingStage: "hidden",
  isLogoTraveling: false,
  revealReady: true,
  registerLogoAnchor: () => {},
});

const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

function readSessionSeen(): boolean {
  try {
    return window.sessionStorage.getItem(INTRO_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function writeSessionSeen(): void {
  try {
    window.sessionStorage.setItem(INTRO_STORAGE_KEY, "1");
  } catch {
    /* ignore storage errors */
  }
}

function prefersReducedMotion(): boolean {
  try {
    return (
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  } catch {
    return false;
  }
}

function clearRootIntroAttr(): void {
  if (typeof document !== "undefined") {
    delete document.documentElement.dataset.intro;
  }
}

function computeFlipGeometry(el: HTMLElement): FlipGeometry | null {
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) {
    return null;
  }
  const viewportW = window.innerWidth;
  const viewportH = window.innerHeight;
  const isCompact = viewportW < 640;
  // Sized so total unfolded wingspan fits comfortably with >=20px side margins on 390px mobile
  const startScale = isCompact ? 1.62 : viewportW < 960 ? 1.95 : 2.25;
  const startX = viewportW / 2 - (rect.left + rect.width / 2);
  const startY = viewportH / 2 - (rect.top + rect.height / 2);
  return {
    targetRect: {
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
    },
    startX,
    startY,
    startScale,
    isCompact,
  };
}

export function IntroProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const logoAnchorRef = useRef<HTMLElement | null>(null);
  const initializedRef = useRef(false);
  const timersRef = useRef<number[]>([]);
  const phaseRef = useRef<IntroPhase>("done");

  const [phase, setPhase] = useState<IntroPhase>("done");
  const [wingStage, setWingStage] = useState<WingStage>("hidden");
  const [revealReady, setRevealReady] = useState(true);
  const [geometry, setGeometry] = useState<FlipGeometry | null>(null);

  phaseRef.current = phase;

  const clearTimers = useCallback(() => {
    for (const id of timersRef.current) {
      window.clearTimeout(id);
    }
    timersRef.current = [];
  }, []);

  const finishIntro = useCallback(() => {
    clearTimers();
    phaseRef.current = "done";
    setPhase("done");
    setWingStage("hidden");
    setRevealReady(true);
    clearRootIntroAttr();
  }, [clearTimers]);

  const registerLogoAnchor = useCallback((el: HTMLElement | null) => {
    logoAnchorRef.current = el;
  }, []);

  useIsomorphicLayoutEffect(() => {
    if (initializedRef.current) {
      return;
    }
    initializedRef.current = true;

    const isHome = pathname === "/";
    const reduced = prefersReducedMotion();
    const seen = readSessionSeen();
    const preHydrationPending = document.documentElement.dataset.intro === "pending";

    if (!isHome) {
      hasEnteredAppInMemory = true;
      writeSessionSeen();
      clearRootIntroAttr();
      setPhase("done");
      setRevealReady(true);
      return;
    }

    if (reduced || seen || hasEnteredAppInMemory || !preHydrationPending) {
      hasEnteredAppInMemory = true;
      if (!seen) {
        writeSessionSeen();
      }
      clearRootIntroAttr();
      setPhase("done");
      setRevealReady(true);
      return;
    }

    hasEnteredAppInMemory = true;
    writeSessionSeen();

    const anchorEl = logoAnchorRef.current;
    const measured = anchorEl ? computeFlipGeometry(anchorEl) : null;
    if (!measured) {
      clearRootIntroAttr();
      setPhase("done");
      setRevealReady(true);
      return;
    }

    document.documentElement.dataset.intro = "active";
    setGeometry(measured);
    setRevealReady(false);
    setWingStage("hidden");
    phaseRef.current = "intro";
    setPhase("intro");

    const tUnfold = window.setTimeout(() => {
      if (phaseRef.current === "intro") {
        setWingStage("unfolding");
      }
    }, T_WINGS_UNFOLD_MS);

    const tFlutter = window.setTimeout(() => {
      if (phaseRef.current === "intro") {
        setWingStage("flutter");
      }
    }, T_WINGS_FLUTTER_MS);

    const tTravel = window.setTimeout(() => {
      if (phaseRef.current === "intro") {
        phaseRef.current = "traveling";
        setPhase("traveling");
      }
    }, T_JOURNEY_START_MS);

    const tRetract = window.setTimeout(() => {
      if (phaseRef.current !== "done") {
        setWingStage("retracting");
      }
    }, T_WINGS_RETRACT_MS);

    const tReveal = window.setTimeout(() => {
      setRevealReady(true);
    }, T_REVEAL_READY_MS);

    const tFailsafe = window.setTimeout(() => {
      finishIntro();
    }, T_FAILSAFE_MS);

    timersRef.current = [tUnfold, tFlutter, tTravel, tRetract, tReveal, tFailsafe];
  }, [finishIntro, pathname]);

  useEffect(() => {
    return () => {
      clearTimers();
    };
  }, [clearTimers]);

  // Allow keyboard Escape to skip calmly without trapping keyboard users
  useEffect(() => {
    if (phase !== "intro" && phase !== "traveling") {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        finishIntro();
      }
    };
    const handleResize = () => {
      const anchorEl = logoAnchorRef.current;
      if (!anchorEl) return;
      const next = computeFlipGeometry(anchorEl);
      if (next) {
        setGeometry(next);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", handleResize);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", handleResize);
    };
  }, [finishIntro, phase]);

  const isLogoTraveling = (phase === "intro" || phase === "traveling") && geometry !== null;

  return (
    <IntroContext.Provider
      value={{
        phase,
        wingStage,
        isLogoTraveling,
        revealReady,
        registerLogoAnchor,
      }}
    >
      {children}
      {isLogoTraveling && geometry && (
        <>
          {/* Obsidian studio backdrop */}
          <motion.div
            data-testid="intro-backdrop"
            aria-hidden="true"
            className="fixed inset-0 z-50 bg-[#0a0a0b]"
            style={{ pointerEvents: phase === "intro" ? "auto" : "none" }}
            initial={{ opacity: 1 }}
            animate={{ opacity: phase === "intro" ? 1 : 0 }}
            transition={{
              duration: 1.12,
              delay: phase === "traveling" ? 0.36 : 0,
              ease: EASE_APPLE,
            }}
          >
            <motion.div
              className="pointer-events-none absolute inset-0"
              initial={{ opacity: 0 }}
              animate={{
                opacity:
                  phase === "intro"
                    ? wingStage === "hidden"
                      ? 0.72
                      : 1
                    : 0,
              }}
              transition={{ duration: 0.9, ease: EASE_APPLE }}
              style={{
                background:
                  "radial-gradient(ellipse 46% 34% at 50% 50%, rgba(226, 232, 240, 0.10), rgba(148, 163, 184, 0.07) 42%, transparent 72%)",
              }}
            />
          </motion.div>

          {/* Single continuous shared-element-style traveling logo + attached horological wings */}
          <motion.div
            data-testid="intro-traveling-logo"
            data-theme={revealReady ? undefined : "dark"}
            aria-hidden="true"
            className="pointer-events-none fixed z-[51] flex items-center justify-center overflow-visible select-none"
            style={{
              left: geometry.targetRect.left,
              top: geometry.targetRect.top,
              width: geometry.targetRect.width,
              height: geometry.targetRect.height,
              transformOrigin: "center center",
              willChange: "transform, opacity",
            }}
            initial={{
              x: geometry.startX,
              y: geometry.startY,
              scale: geometry.startScale * 0.94,
              opacity: 0,
            }}
            animate={
              phase === "intro"
                ? {
                    x: geometry.startX,
                    y: geometry.startY,
                    scale: geometry.startScale,
                    opacity: 1,
                  }
                : {
                    x: 0,
                    y: 0,
                    scale: 1,
                    opacity: 1,
                  }
            }
            transition={
              phase === "intro"
                ? { duration: 0.72, ease: EASE_APPLE }
                : { duration: 1.65, ease: EASE_JOURNEY }
            }
            onAnimationComplete={() => {
              if (phaseRef.current === "traveling") {
                finishIntro();
              }
            }}
          >
            <SnitchWings stage={wingStage} compact={geometry.isCompact} />
            <div className="relative z-10 inline-flex items-center">
              <BrandLogo sheen={phase === "intro"} />
            </div>
          </motion.div>
        </>
      )}
    </IntroContext.Provider>
  );
}

export function useIntro() {
  return useContext(IntroContext);
}
