"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, Menu, Moon, Sun, X } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { BrandLogo } from "@/components/brand-logo";
import { useIntro } from "@/components/intro/intro-provider";
import { EASE_APPLE } from "@/components/motion/motion-primitives";
import { useTheme } from "@/components/theme-provider";

export function AppShell() {
  const pathname = usePathname();
  const router = useRouter();
  const { user, loading, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { isLogoTraveling, revealReady, registerLogoAnchor } = useIntro();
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
    `rounded-md px-2.5 py-1.5 text-[13px] font-medium tracking-tight transition-colors ${
      active
        ? "bg-[var(--bg-subtle)] text-[var(--text-primary)]"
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
    <motion.header
      initial={false}
      animate={{ opacity: revealReady ? 1 : 0 }}
      transition={{ duration: 0.42, ease: EASE_APPLE }}
      className="sticky top-0 z-40 border-b border-[var(--border-subtle)] backdrop-blur-xl"
      style={{ backgroundColor: "var(--header-bg)" }}
    >
      <nav
        aria-label="Primary navigation"
        className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-5"
      >
        {/* Brand */}
        <Link
          href="/"
          onClick={closeMenus}
          aria-label="InsightEd home"
          className="inline-flex items-center"
        >
          <span
            ref={registerLogoAnchor}
            data-testid="navbar-brand-logo"
            aria-hidden={isLogoTraveling || undefined}
            className={`inline-flex items-center ${
              isLogoTraveling ? "pointer-events-none opacity-0" : "opacity-100"
            }`}
          >
            <BrandLogo />
          </span>
        </Link>

        {/* Desktop primary navigation — quiet, Linear-inspired */}
        <div className="hidden items-center gap-1 md:flex">
          <Link href="/discover" onClick={closeMenus} className={navClass(isActive("/discover"))}>
            Discover
          </Link>
          <Link href="/compare" onClick={closeMenus} className={navClass(isActive("/compare"))}>
            Compare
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
              <ChevronDown
                aria-hidden="true"
                className={`h-3.5 w-3.5 opacity-60 transition-transform duration-200 ${ecoOpen ? "rotate-180" : ""}`}
              />
            </button>
            <AnimatePresence>
              {ecoOpen && (
                <motion.div
                  initial={{ opacity: 0, y: 6, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 4, scale: 0.98 }}
                  transition={{ duration: 0.16, ease: EASE_APPLE }}
                  style={{ boxShadow: "var(--shadow-float)" }}
                  className="absolute left-0 mt-2 w-72 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1.5"
                  onMouseLeave={() => setEcoOpen(false)}
                >
                  {ecosystemLinks.map((item) => (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={closeMenus}
                      className="block rounded-lg px-3 py-2 transition-colors hover:bg-[var(--bg-elevated)]"
                    >
                      <div className="text-[13px] font-medium text-[var(--text-primary)]">{item.label}</div>
                      <div className="text-[11px] text-[var(--text-muted)]">{item.desc}</div>
                    </Link>
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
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
              <ChevronDown
                aria-hidden="true"
                className={`h-3.5 w-3.5 opacity-60 transition-transform duration-200 ${savedOpen ? "rotate-180" : ""}`}
              />
            </button>
            <AnimatePresence>
              {savedOpen && (
                <motion.div
                  initial={{ opacity: 0, y: 6, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 4, scale: 0.98 }}
                  transition={{ duration: 0.16, ease: EASE_APPLE }}
                  style={{ boxShadow: "var(--shadow-float)" }}
                  className="absolute right-0 mt-2 w-56 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1.5"
                  onMouseLeave={() => setSavedOpen(false)}
                >
                  {mySpaceLinks.map((item) => (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={closeMenus}
                      className="block rounded-lg px-3 py-2 text-[13px] text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-elevated)]"
                    >
                      {item.label}
                    </Link>
                  ))}
                  {isAdmin && (
                    <>
                      <div className="my-1.5 border-t border-[var(--border-subtle)]" />
                      <Link
                        href="/admin/verifications"
                        onClick={closeMenus}
                        className="block rounded-lg px-3 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                      >
                        Admin: Verifications
                      </Link>
                      <Link
                        href="/admin/academic"
                        onClick={closeMenus}
                        className="block rounded-lg px-3 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                      >
                        Admin: Academic
                      </Link>
                      {user?.role === "platform_admin" && (
                        <>
                          <Link
                            href="/admin/providers"
                            onClick={closeMenus}
                            className="block rounded-lg px-3 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                          >
                            Admin: Sources
                          </Link>
                          <Link
                            href="/admin/data-quality"
                            onClick={closeMenus}
                            className="block rounded-lg px-3 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]"
                          >
                            Admin: Data Quality
                          </Link>
                        </>
                      )}
                    </>
                  )}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>

        {/* Right controls */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            className="ie-btn-secondary inline-flex h-8 w-8 items-center justify-center rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            {theme === "dark" ? (
              <Sun className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Moon className="h-3.5 w-3.5" aria-hidden="true" />
            )}
          </button>

          <div className="hidden items-center gap-1.5 md:flex">
            {loading ? (
              <span className="px-2 text-xs text-[var(--text-muted)]">…</span>
            ) : user ? (
              <>
                <Link href="/profile" onClick={closeMenus} className={navClass(isActive("/profile"))}>
                  Profile
                </Link>
                <button
                  type="button"
                  onClick={handleLogout}
                  className="ie-btn-secondary rounded-md px-3 py-1.5 text-xs font-medium"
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
                  className="ie-btn-primary rounded-md px-3 py-1.5 text-[12px]"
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
            className="ie-btn-secondary inline-flex h-8 w-8 items-center justify-center rounded-md md:hidden"
          >
            {mobileOpen ? (
              <X className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Menu className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>
      </nav>

      {/* Mobile menu */}
      <AnimatePresence>
        {mobileOpen && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.22, ease: EASE_APPLE }}
            className="overflow-hidden border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] md:hidden"
          >
            <div className="space-y-1 px-5 py-4">
              <Link href="/discover" onClick={closeMenus} className={`block ${navClass(isActive("/discover"))}`}>
                Discover
              </Link>
              <Link href="/compare" onClick={closeMenus} className={`block ${navClass(isActive("/compare"))}`}>
                Compare
              </Link>
              <Link href="/watchlist" onClick={closeMenus} className={`block ${navClass(isActive("/watchlist"))}`}>
                Saved &amp; Budget
              </Link>
              <div className="pt-3 pb-1 text-[10px] font-semibold uppercase tracking-widest text-[var(--text-muted)]">
                Student Ecosystem
              </div>
              {ecosystemLinks.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={closeMenus}
                  className="block rounded-md px-2.5 py-1.5 text-[13px] text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]"
                >
                  {item.label}
                </Link>
              ))}
              <div className="mt-3 flex gap-2 border-t border-[var(--border-subtle)] pt-3">
                {user ? (
                  <>
                    <Link
                      href="/profile"
                      onClick={closeMenus}
                      className="ie-btn-secondary flex-1 rounded-md py-2 text-center text-xs"
                    >
                      Profile
                    </Link>
                    <button
                      type="button"
                      onClick={handleLogout}
                      className="ie-btn-secondary flex-1 rounded-md py-2 text-xs"
                    >
                      Sign out
                    </button>
                  </>
                ) : (
                  <>
                    <Link
                      href="/login"
                      onClick={closeMenus}
                      className="ie-btn-secondary flex-1 rounded-md py-2 text-center text-xs"
                    >
                      Sign in
                    </Link>
                    <Link
                      href="/register"
                      onClick={closeMenus}
                      className="ie-btn-primary flex-1 rounded-md py-2 text-center text-xs"
                    >
                      Get started
                    </Link>
                  </>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.header>
  );
}
