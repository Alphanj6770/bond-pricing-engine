import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchVerify } from "@/api/client";
import { VerifyScreen } from "@/screens/VerifyScreen";
import type { VerifyReport } from "@/types/bondforge";

const incomplete: VerifyReport = {
  outcome: "INCOMPLETE",
  pass: 1,
  fail: 0,
  not_run: 0,
  mandatory_not_passed: ["I14"],
  scope: {
    settlement_date: "2026-12-14",
    shift_bp: 0,
    note: "Verification runs on the base curve.",
  },
  checks: [{ check_id: "I01", name: "Accrual", detail: "passed", status: "PASS" }],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("VerifyScreen", () => {
  it("preserves INCOMPLETE through the API client when all returned check rows passed", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json(incomplete));
    vi.stubGlobal("fetch", fetch);

    const report = await fetchVerify("session-1", "2026-12-14");
    render(<VerifyScreen report={report} onOpenOracle={vi.fn()} />);
    expect(fetch).toHaveBeenCalledWith("/api/verify", expect.objectContaining({
      body: JSON.stringify({ session: "session-1", settlement_date: "2026-12-14" }),
    }));
    expect(screen.getByRole("alert")).toHaveClass("border-warn");
    expect(screen.getByText("Verification INCOMPLETE")).toBeInTheDocument();
    expect(screen.getByText(/Missing PASS: I14/)).toBeInTheDocument();
    expect(screen.getByText(incomplete.scope.note)).toBeInTheDocument();
  });

  it("shows an empty report as incomplete even if its outcome says PASS", () => {
    const report: VerifyReport = { ...incomplete, outcome: "PASS", pass: 0, checks: [] };
    render(<VerifyScreen report={report} onOpenOracle={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveClass("border-warn");
    expect(screen.getByText(/Nothing verified/)).toBeInTheDocument();
  });

  it.each([
    { outcome: "PASS", variant: "ok" },
    { outcome: "FAIL", variant: "bad" },
  ] as const)("uses the $outcome status from the report", ({ outcome, variant }) => {
    const report = {
      ...incomplete,
      outcome,
      mandatory_not_passed: [],
    };
    render(<VerifyScreen report={report} onOpenOracle={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveClass(`border-${variant}`);
  });

  it("shows the typed API error without the previous report", () => {
    render(<VerifyScreen
      report={incomplete}
      error={{
        error_type: "MalformedInputError",
        message: "duplicate key in JSON",
        field: "bonds",
        bond_id: null,
      }}
      onOpenOracle={vi.fn()}
    />);
    expect(screen.getByText("MalformedInputError")).toBeInTheDocument();
    expect(screen.getByText("duplicate key in JSON")).toBeInTheDocument();
    expect(screen.queryByText("Verification INCOMPLETE")).not.toBeInTheDocument();
  });
});
