import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DashboardPage from "@/app/dashboard/page";
import ChecklistPage from "@/app/checklist/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/dashboard",
}));

vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({
    user: {
      id: "u1",
      email: "student@example.ac.in",
      full_name: "Aarav",
      role: "student",
      verification_status: "unverified",
      institutional_email: null,
      verification_expires_at: null,
      dpdp_consent_at: "2026-12-24T00:00:00Z",
      onboarding_completed: true,
      created_at: "2026-12-24T00:00:00Z",
    },
    loading: false,
    isAuthenticated: true,
    login: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    setUser: vi.fn(),
    refreshUser: vi.fn(),
  }),
}));

describe("S2 Dashboard & Checklist", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows honest readiness percentage and demo banner on dashboard", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (url: string) => {
        if (url.includes("/api/v1/profile")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              data: {
                user: { id: "u1", email: "student@example.ac.in" },
                profile: {
                  college_id: "c1",
                  branch_id: "b1",
                  degree_programme_id: "d1",
                  academic_year_id: "y1",
                  current_semester: 3,
                  graduation_year: 2028,
                  semester_budget_inr: "12000.00",
                  bio: null,
                  interests: {},
                  ranking_preferences: {},
                  existing_equipment: [],
                  onboarding_completed_at: "2026-12-24T00:00:00Z",
                  updated_at: "2026-12-24T00:00:00Z",
                },
              },
              meta: {},
            }),
          };
        }
        if (url.includes("/api/v1/checklist")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              data: {
                counts: {
                  total: 2,
                  needed: 1,
                  owned: 1,
                  planned: 0,
                  rented: 0,
                  purchased: 0,
                  skipped: 0,
                  mandatory_total: 2,
                  mandatory_ready: 1,
                  readiness_pct: 50,
                },
                has_demo_items: true,
                groups: [],
              },
              meta: {},
            }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            data: {
              college_id: "c1",
              branch_id: "b1",
              semester_number: 3,
              has_demo_items: true,
              mandatory: [],
              recommended: [],
              optional: [],
              total_resources: 2,
            },
            meta: {},
          }),
        };
      }),
    );

    render(<DashboardPage />);
    expect(await screen.findByText("50%")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("note")).toHaveTextContent(/Sample \/ Demo Curriculum/i);
    });
  });

  it("renders empty checklist CTA when user has no synced items", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          data: {
            counts: {
              total: 0,
              needed: 0,
              owned: 0,
              planned: 0,
              rented: 0,
              purchased: 0,
              skipped: 0,
              mandatory_total: 0,
              mandatory_ready: 0,
              readiness_pct: 0,
            },
            has_demo_items: false,
            groups: [],
          },
          meta: {},
        }),
      }),
    );

    render(<ChecklistPage />);
    expect(await screen.findByText(/Your checklist is empty/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open onboarding/i })).toHaveAttribute(
      "href",
      "/onboarding",
    );
  });
});
