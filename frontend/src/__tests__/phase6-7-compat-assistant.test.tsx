import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CompatibilityPage from "@/app/compatibility/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

describe("Phase 6 Compatibility UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders compatibility profiles and evaluates electrical logic mismatch", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/compatibility/software")) {
        return new Response(
          JSON.stringify({
            data: [
              {
                slug: "solidworks-2024",
                name: "SOLIDWORKS",
                version: "2024",
                branch_tags: ["ME"],
                os_supported: ["windows"],
                arch_supported: ["x86_64"],
                min_ram_gb: 16,
                recommended_ram_gb: 32,
                min_storage_gb: 50,
                requires_cuda: false,
                provenance_note: "Official vendor spec",
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/compatibility/evaluate-hardware-pair")) {
        return new Response(
          JSON.stringify({
            data: {
              verdict: "compatible_with_limitations",
              issues: ["Logic voltage mismatch: 5.0V vs 3.3V."],
              required_accessories: ["4-channel bi-directional 5V↔3.3V logic-level shifter"],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(<CompatibilityPage />);
    expect(await screen.findByText(/SOLIDWORKS 2024/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Check Electrical Pair/i }));
    await waitFor(() => {
      expect(screen.getByText(/logic-level shifter/i)).toBeInTheDocument();
      expect(screen.getByText(/Logic voltage mismatch/i)).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalled();
  });
});
