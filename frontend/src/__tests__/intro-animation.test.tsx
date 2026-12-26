import React from "react";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BrandLogo } from "@/components/brand-logo";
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
  const { phase, isLogoTraveling, revealReady, registerLogoAnchor } = useIntro();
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

describe("IntroProvider", () => {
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

  it("runs intro on eligible first visit to /, hides navbar logo while traveling, persists seen flag, and settles cleanly", () => {
    document.documentElement.dataset.intro = "pending";

    render(
      <IntroProvider>
        <TestHarness />
      </IntroProvider>,
    );

    expect(screen.getByTestId("intro-backdrop")).toBeInTheDocument();
    expect(screen.getByTestId("intro-traveling-logo")).toBeInTheDocument();
    expect(screen.getByTestId("navbar-brand-logo")).toHaveClass("opacity-0");
    expect(screen.getByTestId("phase")).toHaveTextContent("intro");
    expect(screen.getByTestId("reveal")).toHaveTextContent("false");
    expect(window.sessionStorage.getItem(INTRO_STORAGE_KEY)).toBe("1");

    act(() => {
      vi.advanceTimersByTime(650);
    });
    expect(screen.getByTestId("phase")).toHaveTextContent("traveling");
    expect(screen.getByTestId("intro-backdrop")).toHaveStyle({ pointerEvents: "none" });

    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.getByTestId("reveal")).toHaveTextContent("true");

    // Failsafe settles cleanly even in jsdom where GPU animations don't emit completion.
    act(() => {
      vi.advanceTimersByTime(1500);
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
