import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AssistantPage from "@/app/assistant/page";
import CompatibilityPage from "@/app/compatibility/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

describe("Phase 6 & 7 Compatibility & AI Assistant UI", () => {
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

  it("switches to Prompt-to-BOM tab and renders generated BOM with safety accessory", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: {
            goal: "Arduino ESP32 IoT sensor kit",
            budget_inr: "15000",
            items: [
              {
                slot_role: "safety_accessory",
                title: "4-channel bi-directional logic-level shifter",
                model_number: null,
                quantity: 1,
                unit_price_inr: null,
                price_state: "unavailable",
                auto_added_accessory: true,
                note: "Auto-injected by S7 electrical compatibility solver.",
              },
            ],
            known_subtotal_inr: "0.00",
            remaining_budget_inr: "15000.00",
            unpriced_items_count: 1,
            csv_export: "slot_role,title\nsafety_accessory,4-channel bi-directional logic-level shifter\n",
            disclaimer: "Zero fabricated prices.",
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    render(<AssistantPage />);
    fireEvent.click(screen.getByRole("button", { name: /Prompt-to-BOM/i }));
    fireEvent.click(screen.getByRole("button", { name: /Generate BOM/i }));

    await waitFor(() => {
      expect(screen.getByText(/4-channel bi-directional logic-level shifter/i)).toBeInTheDocument();
      expect(screen.getByText(/Export CSV/i)).toBeInTheDocument();
    });
  });
});
