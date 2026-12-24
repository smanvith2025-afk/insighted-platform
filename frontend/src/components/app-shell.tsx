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
    `rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
      pathname === href
        ? "bg-[#171d2a] text-[#38bdf8]"
        : "text-[#98a4b8] hover:bg-[#121721] hover:text-[#e6ecf5]"
    }`;

  return (
    <header className="sticky top-0 z-40 border-b border-[#232b3b] bg-[#0b0e14]/95 backdrop-blur">
      <nav
        aria-label="Primary navigation"
        className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-3"
      >
        <div className="flex items-center gap-4">
          <Link
            href="/"
            className="font-mono text-sm font-semibold tracking-widest text-[#38bdf8] uppercase"
          >
            InsightEd
          </Link>
          <div className="flex items-center gap-1">
            <Link href="/" className={navLinkClass("/")}>
              Overview
            </Link>
            {user && (
              <Link href="/profile" className={navLinkClass("/profile")}>
                Profile
              </Link>
            )}
            {isAdmin && (
              <Link href="/admin/verifications" className={navLinkClass("/admin/verifications")}>
                Verifications
              </Link>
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
              <span className="hidden text-xs text-[#98a4b8] sm:inline">{user.email}</span>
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
