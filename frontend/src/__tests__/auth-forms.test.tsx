import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RegisterPage from "@/app/register/page";
import LoginPage from "@/app/login/page";
import ForgotPasswordPage from "@/app/forgot-password/page";

const pushMock = vi.fn();
const loginMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
  usePathname: () => "/login",
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({
    login: loginMock,
    user: null,
    loading: false,
    isAuthenticated: false,
    logout: vi.fn(),
    logoutAll: vi.fn(),
    setUser: vi.fn(),
    refreshUser: vi.fn(),
  }),
}));

describe("S1 Authentication Forms", () => {
  beforeEach(() => {
    pushMock.mockReset();
    loginMock.mockReset();
    vi.restoreAllMocks();
  });

  it("validates password length and DPDP consent on registration", async () => {
    render(<RegisterPage />);
    fireEvent.change(screen.getByLabelText(/full name/i), { target: { value: "Aarav K" } });
    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "aarav@college.ac.in" },
    });
    fireEvent.change(screen.getByLabelText(/^password$/i), { target: { value: "short" } });
    fireEvent.change(screen.getByLabelText(/confirm password/i), { target: { value: "short" } });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/at least 10 characters/i);

    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "Strong!Password2026" },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: "Strong!Password2026" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/dpdp/i);
  });

  it("submits login and routes to /profile on success", async () => {
    loginMock.mockResolvedValueOnce({ id: "u1", email: "student@college.ac.in" });
    render(<LoginPage />);

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "student@college.ac.in" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "Strong!Password2026" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(loginMock).toHaveBeenCalledWith("student@college.ac.in", "Strong!Password2026");
      expect(pushMock).toHaveBeenCalledWith("/profile");
    });
  });

  it("displays anti-enumeration confirmation on forgot password", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce({
        ok: true,
        status: 202,
        json: async () => ({
          data: {
            message:
              "If an account matches that email address, password reset instructions have been sent.",
          },
          meta: {},
        }),
      }),
    );

    render(<ForgotPasswordPage />);
    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "student@college.ac.in" },
    });
    fireEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/if an account matches/i);
  });
});
