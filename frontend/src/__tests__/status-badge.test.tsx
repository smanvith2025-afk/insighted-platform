import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "@/components/status-badge";

describe("StatusBadge", () => {
  it("renders accessible status label text", () => {
    render(<StatusBadge label="System Ready" tone="ok" />);
    expect(screen.getByText("System Ready")).toBeInTheDocument();
  });
});
