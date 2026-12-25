"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { useTheme } from "@/components/theme-provider";

export function AppShell() {
  const pathname = usePathname();
  const router = useRouter();
  const { user, loading, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [ecoOpen, setEcoOpen] = useState(false);
  const [savedOpen, setSavedOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const isAdmin = user?.role === "college_admin" || user?.role === "platform_admin";

  const handleLogout = async () => {
    await logout();
    router.push("/login");
  };

  const isActive = (href: string) =>
    href === "/" ? pathname === "/" : Boolean(pathname?.startsWith(href));

  const navClass = (active: boolean) =>
    `rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
      active
        ? "bg-[var(--accent-soft)] text-[var(--accent)]"
        : "text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]"
    }`;

  const closeMenus = () => {
    setEcoOpen(false);
    setSavedOpen(false);
    setMobileOpen(false);
  };

  const ecosystemLinks = [
    { href: "/marketplace", label: "Used Marketplace", desc: "Buy & sell student gear safely" },
    { href: "/rentals", label: "Rentals", desc: "Short-term calculators, kits & gear" },
    { href: "/groups", label: "Group Purchases", desc: "Coordinate bulk demand together" },
    { href: "/labs", label: "College Lab Equipment", desc: "Book verified lab instruments" },
    { href: "/compatibility", label: "Software Fit Checker", desc: "Check OS, RAM & GPU rules" },
    { href: "/academic/colleges", label: "Courses & Resources", desc: "Semester syllabus & tools" },
  ];

  const mySpaceLinks = [
    { href: "/watchlist", label: "Saved & Watchlist" },
    { href: "/budget", label: "Budget & EMI Planner" },
    { href: "/checklist", label: "Semester Checklist" },
    { href: "/dashboard", label: "My Activity" },
  ];

  return (
    <header
      className="sticky top-0 z-40 border-b border-[var(--border-subtle)] backdrop-blur-md"
      style={{ backgroundColor: "color-mix(in srgb, var(--bg-canvas) 90%, transparent)" }}
    >
      <nav
        aria-label="Primary navigation"
        className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-3"
      >
        {/* Brand */}
        <Link
          href="/"
          onClick={closeMenus}
          className="flex items-center gap-2 text-base font-semibold tracking-tight text-[var(--text-primary)]"
        >
          <span
            aria-hidden="true"
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent)] font-mono text-xs font-bold text-[var(--accent-ink)]"
          >
            IE
          </span>
          <span>InsightEd</span>
        </Link>

        {/* Desktop primary navigation — concise, student-first */}
        <div className="hidden items-center gap-1 md:flex">
          <Link href="/discover" onClick={closeMenus} className={navClass(isActive("/discover"))}>
            Discover
          </Link>
          <Link href="/compare" onClick={closeMenus} className={navClass(isActive("/compare"))}>
            Compare
          </Link>
          <Link href="/assistant" onClick={closeMenus} className={navClass(isActive("/assistant"))}>
            AI Assistant
          </Link>

          {/* Student Ecosystem dropdown */}
          <div className="relative">
            <button
              type="button"
              aria-expanded={ecoOpen}
              onClick={() => {
                setEcoOpen((v) => !v);
                setSavedOpen(false);
              }}
              className={`${navClass(
                ["/marketplace", "/rentals", "/groups", "/labs", "/compatibility", "/academic"].some((p) =>
                  Boolean(pathname?.startsWith(p)),
                ),
              )} inline-flex items-center gap-1`}
            >
              Student Ecosystem
              <span aria-hidden="true" className="text-[10px]">
                ▾
              </span>
            </button>
            {ecoOpen && (
              <div
                className="ie-surface absolute left-0 mt-2 w-72 rounded-xl p-2"
                onMouseLeave={() => setEcoOpen(false)}
              >
                {ecosystemLinks.map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={closeMenus}
                    className="block rounded-lg px-3 py-2 transition-colors hover:bg-[var(--bg-elevated)]"
                  >
                    <div className="text-sm font-medium text-[var(--text-primary)]">{item.label}</div>
                    <div className="text-xs text-[var(--text-muted)]">{item.desc}</div>
                  </Link>
                ))}
              </div>
            )}
          </div>

          {/* Saved / My Space dropdown */}
          <div className="relative">
            <button
              type="button"
              aria-expanded={savedOpen}
              onClick={() => {
                setSavedOpen((v) => !v);
                setEcoOpen(false);
              }}
              className={`${navClass(
                ["/watchlist", "/budget", "/checklist", "/dashboard"].some((p) =>
                  Boolean(pathname?.startsWith(p)),
                ),
              )} inline-flex items-center gap-1`}
            >
              Saved
              <span aria-hidden="true" className="text-[10px]">
                ▾
              </span>
            </button>
            {savedOpen && (
              <div
                className="ie-surface absolute right-0 mt-2 w-52 rounded-xl p-2"
                onMouseLeave={() => setSavedOpen(false)}
              >
                {mySpaceLinks.map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={closeMenus}
                    className="block rounded-lg px-3 py-2 text-sm text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-elevated)]"
                  >
                    {item.label}
                  </Link>
                ))}
                {isAdmin && (
                  <>
                    <div className="my-1 border-t border-[var(--border-subtle)]" />
                    <Link
                      href="/admin/verifications"
                      onClick={closeMenus}
                      className="block rounded-lg px-3 py-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                    >
                      Admin: Verifications
                    </Link>
                    <Link
                      href="/admin/academic"
                      onClick={closeMenus}
                      className="block rounded-lg px-3 py-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                    >
                      Admin: Academic
                    </Link>
                    {user?.role === "platform_admin" && (
                      <>
                        <Link
                          href="/admin/providers"
                          onClick={closeMenus}
                          className="block rounded-lg px-3 py-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                        >
                          Admin: Sources
                        </Link>
                        <Link
                          href="/admin/data-quality"
                          onClick={closeMenus}
                          className="block rounded-lg px-3 py-2 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                        >
                          Admin: Data Quality
                        </Link>
                      </>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right controls */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            className="ie-btn-secondary inline-flex h-8 w-8 items-center justify-center rounded-lg text-xs"
          >
            {theme === "dark" ? "☀" : "☾"}
          </button>

          <div className="hidden items-center gap-2 md:flex">
            {loading ? (
              <span className="text-xs text-[var(--text-muted)]">…</span>
            ) : user ? (
              <>
                <Link href="/profile" onClick={closeMenus} className={navClass(isActive("/profile"))}>
                  Profile
                </Link>
                <button
                  type="button"
                  onClick={handleLogout}
                  className="ie-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium"
                >
                  Sign out
                </button>
              </>
            ) : (
              <>
                <Link href="/login" onClick={closeMenus} className={navClass(isActive("/login"))}>
                  Sign in
                </Link>
                <Link
                  href="/register"
                  onClick={closeMenus}
                  className="ie-btn-primary rounded-lg px-3.5 py-1.5 text-xs"
                >
                  Get started
                </Link>
              </>
            )}
          </div>

          {/* Mobile menu toggle */}
          <button
            type="button"
            aria-label="Toggle menu"
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen((v) => !v)}
            className="ie-btn-secondary inline-flex h-8 w-8 items-center justify-center rounded-lg text-sm md:hidden"
          >
            {mobileOpen ? "✕" : "☰"}
          </button>
        </div>
      </nav>

      {/* Mobile menu */}
      {mobileOpen && (
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-4 md:hidden">
          <div className="space-y-1">
            <Link href="/discover" onClick={closeMenus} className={`block ${navClass(isActive("/discover"))}`}>
              Discover
            </Link>
            <Link href="/compare" onClick={closeMenus} className={`block ${navClass(isActive("/compare"))}`}>
              Compare
            </Link>
            <Link href="/assistant" onClick={closeMenus} className={`block ${navClass(isActive("/assistant"))}`}>
              AI Assistant
            </Link>
            <Link href="/watchlist" onClick={closeMenus} className={`block ${navClass(isActive("/watchlist"))}`}>
              Saved &amp; Budget
            </Link>
            <div className="pt-2 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Student Ecosystem
            </div>
            {ecosystemLinks.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                onClick={closeMenus}
                className="block rounded-lg px-3 py-1.5 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
              >
                {item.label}
              </Link>
            ))}
            <div className="mt-3 flex gap-2 border-t border-[var(--border-subtle)] pt-3">
              {user ? (
                <>
                  <Link href="/profile" onClick={closeMenus} className="ie-btn-secondary flex-1 rounded-lg py-2 text-center text-xs">
                    Profile
                  </Link>
                  <button type="button" onClick={handleLogout} className="ie-btn-secondary flex-1 rounded-lg py-2 text-xs">
                    Sign out
                  </button>
                </>
              ) : (
                <>
                  <Link href="/login" onClick={closeMenus} className="ie-btn-secondary flex-1 rounded-lg py-2 text-center text-xs">
                    Sign in
                  </Link>
                  <Link href="/register" onClick={closeMenus} className="ie-btn-primary flex-1 rounded-lg py-2 text-center text-xs">
                    Get started
                  </Link>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </header>
  );
}
