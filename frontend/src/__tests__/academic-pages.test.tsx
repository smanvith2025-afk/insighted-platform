import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CollegesPage from "@/app/academic/colleges/page";
import AdminAcademicPage from "@/app/admin/academic/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/academic/colleges",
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

describe("S2 Academic Public & Admin Pages", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders demo/unverified banner on colleges catalogue when demo data is returned", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          data: [
            {
              id: "c1",
              name: "Autonomous Institute Sample — Bengaluru",
              email_domain: "sample-auto-blr.edu.in",
              university_system: "Sample Autonomous Model",
              curriculum_version: "demo-2026-v1",
              city: "Bengaluru",
              state: "Karnataka",
              college_type: "autonomous",
              is_verified: false,
              is_demo_seed: true,
              branch_count: 5,
              created_at: "2026-12-24T00:00:00Z",
            },
          ],
          meta: { page: 1, page_size: 12, total: 1, total_pages: 1 },
        }),
      }),
    );

    render(<CollegesPage />);
    expect(
      await screen.findByText(/Autonomous Institute Sample — Bengaluru/i),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("note")).toHaveTextContent(/Sample \/ Demo Curriculum/i);
    });
  });

  it("blocks non-admin access on /admin/academic", () => {
    render(<AdminAcademicPage />);
    expect(screen.getByRole("heading", { name: /admin access required/i })).toBeInTheDocument();
  });
});
