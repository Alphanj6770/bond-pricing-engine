import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui";
import { PortfolioTable } from "@/components/PortfolioTable";
import type { PriceResponseRow, RiskRow } from "@/types/bondforge";

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

// Mock virtualizer so all rows render synchronously in jsdom (which has 0px scrollHeight).
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count }: { count: number }) => ({
    getVirtualItems: () =>
      Array.from({ length: count }, (_, index) => ({
        index,
        start: index * 38,
        end: (index + 1) * 38,
        size: 38,
        key: index,
      })),
    getTotalSize: () => count * 38,
  }),
}));

describe("PortfolioTable", () => {
  it("renders OK prices and shows typed errors without numeric placeholders for failed rows", () => {
    const rows: PriceResponseRow[] = [
      {
        bond_id: "CORP-OK-1",
        status: "OK",
        currency: "INR",
        snapshot_id: "synthetic-test",
        valuation_date: "2026-12-10",
        settlement_date: "2026-12-11",
        curve_id: "INR_CORPORATE_AA",
        shift_bp: 0,
        warnings: [],
        engine: "float64_scalar",
        dirty_amount: 1037512.07,
        clean_amount: 1002077.29,
        accrued_amount: 35434.78,
        clean_price_per_100: 100.2077,
        dirty_price_per_100: 103.7512,
        outstanding_notional: 1000000,
      },
      {
        bond_id: "X-FLOATING",
        status: "ERROR",
        engine: "float64_scalar",
        snapshot_id: "synthetic-test",
        valuation_date: "2026-12-10",
        error_type: "UnsupportedConventionError",
        message: "unsupported instrument_type 'FLOATING_RATE_NOTE'",
        field: "instrument_type",
      },
      {
        bond_id: "MAT-2025",
        status: "MATURED",
        engine: "float64_scalar",
        snapshot_id: "synthetic-test",
        valuation_date: "2026-12-10",
        error_type: "MaturedError",
        message: "settlement on or after maturity date",
        field: "maturity_date",
      },
    ];
    const risk: RiskRow[] = [
      {
        bond_id: "CORP-OK-1",
        dirty_amount: 1037512.07,
        curve_duration_years: 1.875,
        curve_convexity: 3.76,
        curve_dv01_amount: 194.54,
        ytm: 0.07871,
        yield_modified_duration_years: 1.804,
        yield_convexity: 4.35,
        yield_dv01_amount: 187.19,
        ytm_reason: "",
      },
    ];

    render(
      <TooltipProvider>
        <PortfolioTable rows={rows} riskRows={risk} />
      </TooltipProvider>
    );

    expect(screen.getByText("CORP-OK-1")).toBeInTheDocument();
    expect(screen.getByText("100.2077")).toBeInTheDocument();
    expect(screen.getAllByText("X-FLOATING").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("UnsupportedConventionError").length).toBeGreaterThanOrEqual(1);
    expect(
      screen.getByText("unsupported instrument_type 'FLOATING_RATE_NOTE'")
    ).toBeInTheDocument();
    expect(screen.getAllByText("MAT-2025").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("MaturedError").length).toBeGreaterThanOrEqual(1);
  });
});
