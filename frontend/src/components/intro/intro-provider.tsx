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
import { EASE_APPLE, EASE_CINEMATIC } from "@/components/motion/motion-primitives";

export type IntroPhase = "idle" | "intro" | "traveling" | "done";

export const INTRO_STORAGE_KEY = "insighted_intro_seen";

// Module-level guard prevents replaying on internal client-side navigation
// even in environments where sessionStorage is unavailable.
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
}

interface IntroContextValue {
  phase: IntroPhase;
  isLogoTraveling: boolean;
  revealReady: boolean;
  registerLogoAnchor: (el: HTMLElement | null) => void;
}

const IntroContext = createContext<IntroContextValue>({
  phase: "done",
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
  const startScale = viewportW < 640 ? 1.85 : 2.25;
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
  };
}

export function IntroProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const logoAnchorRef = useRef<HTMLElement | null>(null);
  const initializedRef = useRef(false);
  const timersRef = useRef<number[]>([]);
  const phaseRef = useRef<IntroPhase>("done");

  const [phase, setPhase] = useState<IntroPhase>("done");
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

    // Mark as seen immediately so refresh or internal navigation never replays.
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

    // Hand off cleanly from pre-hydration CSS hiding to Framer Motion state.
    document.documentElement.dataset.intro = "active";
    setGeometry(measured);
    setRevealReady(false);
    phaseRef.current = "intro";
    setPhase("intro");

    const tTravel = window.setTimeout(() => {
      if (phaseRef.current === "intro") {
        phaseRef.current = "traveling";
        setPhase("traveling");
      }
    }, 620);

    const tReveal = window.setTimeout(() => {
      setRevealReady(true);
    }, 760);

    // Hard failsafe so backgrounded tabs or interrupted frames can never leave UI hidden.
    const tFailsafe = window.setTimeout(() => {
      finishIntro();
    }, 2100);

    timersRef.current = [tTravel, tReveal, tFailsafe];
  }, []);

  useEffect(() => {
    return () => {
      clearTimers();
    };
  }, [clearTimers]);

  // Keep destination geometry synchronized if viewport resizes mid-intro.
  useEffect(() => {
    if (phase !== "intro" && phase !== "traveling") {
      return;
    }
    const handleResize = () => {
      const anchorEl = logoAnchorRef.current;
      if (!anchorEl) return;
      const next = computeFlipGeometry(anchorEl);
      if (next) {
        setGeometry(next);
      }
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [phase]);

  const isLogoTraveling = (phase === "intro" || phase === "traveling") && geometry !== null;

  return (
    <IntroContext.Provider
      value={{
        phase,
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
              duration: 0.52,
              delay: phase === "traveling" ? 0.08 : 0,
              ease: EASE_APPLE,
            }}
          >
            <motion.div
              className="pointer-events-none absolute inset-0"
              initial={{ opacity: 0 }}
              animate={{ opacity: phase === "intro" ? 1 : 0 }}
              transition={{ duration: 0.56, ease: EASE_APPLE }}
              style={{
                background:
                  "radial-gradient(ellipse 44% 34% at 50% 50%, rgba(94, 168, 167, 0.12), rgba(244, 244, 245, 0.04) 46%, transparent 72%)",
              }}
            />
          </motion.div>

          {/* Single continuous shared-element-style traveling logo */}
          <motion.div
            data-testid="intro-traveling-logo"
            data-theme={revealReady ? undefined : "dark"}
            aria-hidden="true"
            className="pointer-events-none fixed z-[51] flex items-center justify-center select-none"
            style={{
              left: geometry.targetRect.left,
              top: geometry.targetRect.top,
              width: geometry.targetRect.width,
              height: geometry.targetRect.height,
              transformOrigin: "center center",
            }}
            initial={{
              x: geometry.startX,
              y: geometry.startY,
              scale: geometry.startScale * 0.92,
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
                ? { duration: 0.54, ease: EASE_APPLE }
                : { duration: 0.68, ease: EASE_CINEMATIC }
            }
            onAnimationComplete={() => {
              if (phaseRef.current === "traveling") {
                finishIntro();
              }
            }}
          >
            <BrandLogo sheen={phase === "intro"} />
          </motion.div>
        </>
      )}
    </IntroContext.Provider>
  );
}

export function useIntro() {
  return useContext(IntroContext);
}
