"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { StatusBadge } from "@/components/status-badge";

export function AppShell() {
  const pathname = usePathname();
  const router = useRouter();
  const { user, loading, logout } = useAuth();

  const isAdmin = user?.role === "college_admin" || user?.role === "platform_admin";

  const handleLogout = async () => {
    await logout();
    router.push("/login");
  };

  const navLinkClass = (href: string) =>
    `rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors ${
      pathname === href || (href !== "/" && pathname?.startsWith(href))
        ? "bg-[#171d2a] text-[#38bdf8]"
        : "text-[#98a4b8] hover:bg-[#121721] hover:text-[#e6ecf5]"
    }`;

  return (
    <header className="sticky top-0 z-40 border-b border-[#232b3b] bg-[#0b0e14]/95 backdrop-blur">
      <nav
        aria-label="Primary navigation"
        className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-3"
      >
        <div className="flex flex-wrap items-center gap-3">
          <Link
            href="/"
            className="font-mono text-sm font-semibold tracking-widest text-[#38bdf8] uppercase"
          >
            InsightEd
          </Link>
          <div className="flex flex-wrap items-center gap-1">
            {user && (
              <Link href="/dashboard" className={navLinkClass("/dashboard")}>
                Dashboard
              </Link>
            )}
            <Link href="/discover" className={navLinkClass("/discover")}>
              Discover
            </Link>
            <Link href="/compare" className={navLinkClass("/compare")}>
              Compare
            </Link>
            <Link href="/compatibility" className={navLinkClass("/compatibility")}>
              Compatibility
            </Link>
            <Link href="/assistant" className={navLinkClass("/assistant")}>
              Assistant
            </Link>
            <Link href="/marketplace" className={navLinkClass("/marketplace")}>
              Marketplace
            </Link>
            <Link href="/rentals" className={navLinkClass("/rentals")}>
              Rentals
            </Link>
            <Link href="/labs" className={navLinkClass("/labs")}>
              Labs
            </Link>
            <Link href="/groups" className={navLinkClass("/groups")}>
              Groups
            </Link>
            <Link href="/budget" className={navLinkClass("/budget")}>
              Budget &amp; EMI
            </Link>
            <Link href="/academic/colleges" className={navLinkClass("/academic/colleges")}>
              Colleges
            </Link>
            <Link href="/academic/subjects" className={navLinkClass("/academic/subjects")}>
              Subjects
            </Link>
            <Link href="/academic/resources" className={navLinkClass("/academic/resources")}>
              Resources
            </Link>
            {user && (
              <>
                <Link href="/watchlist" className={navLinkClass("/watchlist")}>
                  Watchlist
                </Link>
                <Link href="/checklist" className={navLinkClass("/checklist")}>
                  Checklist
                </Link>
                <Link href="/onboarding" className={navLinkClass("/onboarding")}>
                  Onboarding
                </Link>
                <Link href="/profile" className={navLinkClass("/profile")}>
                  Profile
                </Link>
              </>
            )}
            {isAdmin && (
              <>
                <Link href="/admin/academic" className={navLinkClass("/admin/academic")}>
                  Admin Academic
                </Link>
                <Link href="/admin/verifications" className={navLinkClass("/admin/verifications")}>
                  Verifications
                </Link>
                {user?.role === "platform_admin" && (
                  <>
                    <Link href="/admin/providers" className={navLinkClass("/admin/providers")}>
                      Providers
                    </Link>
                    <Link href="/admin/data-quality" className={navLinkClass("/admin/data-quality")}>
                      Data Quality
                    </Link>
                  </>
                )}
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          {loading ? (
            <span className="text-xs text-[#98a4b8]">Checking session…</span>
          ) : user ? (
            <>
              <StatusBadge
                label={user.verification_status.replace(/_/g, " ")}
                tone={
                  user.verification_status === "email_verified" ||
                  user.verification_status === "id_verified"
                    ? "ok"
                    : "neutral"
                }
              />
              <button
                type="button"
                onClick={handleLogout}
                className="rounded-md border border-[#232b3b] bg-[#121721] px-3 py-1.5 text-xs font-medium text-[#e6ecf5] transition-colors hover:border-[#38bdf8]/60 hover:text-[#38bdf8]"
              >
                Sign out
              </button>
            </>
          ) : (
            <>
              <Link href="/login" className={navLinkClass("/login")}>
                Sign in
              </Link>
              <Link
                href="/register"
                className="rounded-md bg-[#38bdf8] px-3 py-1.5 text-xs font-semibold text-[#0b0e14] transition-opacity hover:opacity-90"
              >
                Create account
              </Link>
            </>
          )}
        </div>
      </nav>
    </header>
  );
}
