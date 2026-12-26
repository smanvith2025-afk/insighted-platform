import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BrandLogo } from "@/components/brand-logo";
import { HeroLaptopStage } from "@/components/home/hero-laptop-stage";
import {
  INTRO_STORAGE_KEY,
  IntroProvider,
  resetIntroMemoryGuardForTests,
  useIntro,
} from "@/components/intro/intro-provider";

const mockUsePathname = vi.fn<() => string>(() => "/");

vi.mock("next/navigation", () => ({
  usePathname: () => mockUsePathname(),
}));

function TestHarness() {
  const { phase, wingStage, isLogoTraveling, revealReady, registerLogoAnchor } = useIntro();
  return (
    <div>
      <span
        ref={registerLogoAnchor}
        data-testid="navbar-brand-logo"
        className={isLogoTraveling ? "opacity-0" : "opacity-100"}
      >
        <BrandLogo />
      </span>
      <div data-testid="phase">{phase}</div>
      <div data-testid="wing-stage">{wingStage}</div>
      <div data-testid="reveal">{String(revealReady)}</div>
    </div>
  );
}

function mockMatchMedia(reduced: boolean) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: reduced && query.includes("prefers-reduced-motion: reduce"),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe("IntroProvider & SnitchWings", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.sessionStorage.clear();
    delete document.documentElement.dataset.intro;
    resetIntroMemoryGuardForTests();
    mockUsePathname.mockReturnValue("/");
    mockMatchMedia(false);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
      x: 20,
      y: 16,
      left: 20,
      top: 16,
      right: 120,
      bottom: 40,
      width: 100,
      height: 24,
      toJSON: () => ({}),
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("sequences calm hold, wing unfold, subtle flutter, slow navbar journey, wing retraction, and reveal (~4.4s)", () => {
    document.documentElement.dataset.intro = "pending";

    render(
      <IntroProvider>
        <TestHarness />
      </IntroProvider>,
    );

    // Stage 1 (0–1200ms): centered logo hold, wings still hidden
    expect(screen.getByTestId("intro-backdrop")).toBeInTheDocument();
    expect(screen.getByTestId("intro-traveling-logo")).toBeInTheDocument();
    expect(screen.getByTestId("intro-snitch-wings")).toHaveAttribute("data-wing-stage", "hidden");
    expect(screen.getByTestId("navbar-brand-logo")).toHaveClass("opacity-0");
    expect(screen.getByTestId("phase")).toHaveTextContent("intro");
    expect(screen.getByTestId("reveal")).toHaveTextContent("false");
    expect(window.sessionStorage.getItem(INTRO_STORAGE_KEY)).toBe("1");

    // Stage 2 (1200ms+): wings emerge and unfold
    act(() => {
      vi.advanceTimersByTime(1250);
    });
    expect(screen.getByTestId("wing-stage")).toHaveTextContent("unfolding");
    expect(screen.getByTestId("intro-snitch-wings")).toHaveAttribute("data-wing-stage", "unfolding");

    // Stage 3 (2060ms+): restrained mechanical flutter
    act(() => {
      vi.advanceTimersByTime(850);
    });
    expect(screen.getByTestId("wing-stage")).toHaveTextContent("flutter");

    // Stage 4 (2480ms+): slow navbar journey begins; backdrop releases pointer events
    act(() => {
      vi.advanceTimersByTime(450);
    });
    expect(screen.getByTestId("phase")).toHaveTextContent("traveling");
    expect(screen.getByTestId("intro-backdrop")).toHaveStyle({ pointerEvents: "none" });

    // Wings retract smoothly during travel (2820ms+)
    act(() => {
      vi.advanceTimersByTime(350);
    });
    expect(screen.getByTestId("wing-stage")).toHaveTextContent("retracting");

    // Stage 5 (3440ms+): homepage reveal begins as logo nears navbar
    act(() => {
      vi.advanceTimersByTime(600);
    });
    expect(screen.getByTestId("reveal")).toHaveTextContent("true");

    // Settles cleanly via completion / failsafe
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByTestId("phase")).toHaveTextContent("done");
    expect(screen.queryByTestId("intro-backdrop")).not.toBeInTheDocument();
    expect(screen.queryByTestId("intro-traveling-logo")).not.toBeInTheDocument();
    expect(screen.getByTestId("navbar-brand-logo")).toHaveClass("opacity-100");
    expect(document.documentElement.dataset.intro).toBeUndefined();
  });

  it("skips intro immediately when prefers-reduced-motion is enabled", () => {
    document.documentElement.dataset.intro = "pending";
    mockMatchMedia(true);

    render(
      <IntroProvider>
        <TestHarness />
      </IntroProvider>,
    );

    expect(screen.queryByTestId("intro-backdrop")).not.toBeInTheDocument();
    expect(screen.queryByTestId("intro-traveling-logo")).not.toBeInTheDocument();
    expect(screen.getByTestId("phase")).toHaveTextContent("done");
    expect(screen.getByTestId("reveal")).toHaveTextContent("true");
    expect(screen.getByTestId("navbar-brand-logo")).toHaveClass("opacity-100");
  });

  it("skips intro on repeat visit when sessionStorage flag is already set", () => {
    document.documentElement.dataset.intro = "pending";
    window.sessionStorage.setItem(INTRO_STORAGE_KEY, "1");

    render(
      <IntroProvider>
        <TestHarness />
      </IntroProvider>,
    );

    expect(screen.queryByTestId("intro-backdrop")).not.toBeInTheDocument();
    expect(screen.getByTestId("phase")).toHaveTextContent("done");
    expect(screen.getByTestId("reveal")).toHaveTextContent("true");
    expect(screen.getByTestId("navbar-brand-logo")).toHaveClass("opacity-100");
  });

  it("skips intro on direct entry to a non-home route", () => {
    document.documentElement.dataset.intro = "pending";
    mockUsePathname.mockReturnValue("/discover");

    render(
      <IntroProvider>
        <TestHarness />
      </IntroProvider>,
    );

    expect(screen.queryByTestId("intro-backdrop")).not.toBeInTheDocument();
    expect(screen.getByTestId("phase")).toHaveTextContent("done");
    expect(screen.getByTestId("reveal")).toHaveTextContent("true");
    expect(window.sessionStorage.getItem(INTRO_STORAGE_KEY)).toBe("1");
  });
});

describe("HeroLaptopStage", () => {
  it("renders local hero laptop image, architectural hero fins, and switches to vector fallback on image error", () => {
    render(<HeroLaptopStage ready={true} />);

    expect(screen.getByTestId("hero-laptop-wings")).toBeInTheDocument();
    const img = screen.getByAltText("InsightEd — Explore, Compare, Choose Smarter") as HTMLImageElement;
    expect(img).toBeInTheDocument();
    expect(img.getAttribute("src")).toBe("/images/hero-laptop.jpg");

    fireEvent.error(img);
    expect(screen.getByTestId("hero-laptop-fallback")).toBeInTheDocument();
  });
});
