import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ProfilePage from "@/app/profile/page";
import AdminVerificationsPage from "@/app/admin/verifications/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/profile",
}));

vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({
    user: null,
    loading: false,
    isAuthenticated: false,
    login: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    setUser: vi.fn(),
    refreshUser: vi.fn(),
  }),
}));

describe("S1 Protected Profile & Admin Views", () => {
  it("prompts unauthenticated users to sign in on /profile", () => {
    render(<ProfilePage />);
    expect(screen.getByRole("heading", { name: /sign in required/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /go to sign in/i })).toHaveAttribute("href", "/login");
  });

  it("blocks non-admin access on /admin/verifications", () => {
    render(<AdminVerificationsPage />);
    expect(screen.getByRole("heading", { name: /admin access required/i })).toBeInTheDocument();
  });
});
