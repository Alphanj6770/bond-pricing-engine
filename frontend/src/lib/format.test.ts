import { describe, expect, it } from "vitest";
import {
  errorCategoryNote,
  formatCurrencyAmount,
  formatDecimalString,
  formatPer100,
  formatRatePct,
  formatSci,
  formatSmallPct,
} from "./format";

describe("formatDecimalString", () => {
  it("formats 50-digit decimal50_reference strings without float rounding", () => {
    const ref50 = "106.427919971052808029184321098765432109876543210987";
    expect(formatDecimalString(ref50, 20, true)).toBe("106.42791997105280802918");
    expect(formatDecimalString("1000000.1234567890123456789", 10, true)).toBe(
      "1,000,000.1234567890"
    );
  });

  it("formats currency amounts and per-100 prices with explicit units", () => {
    expect(formatCurrencyAmount("35434.782608695656", "INR", "decimal50_reference", 2)).toBe(
      "35,434.78 INR"
    );
    expect(formatPer100(97.22907095805267, "float64_scalar", 4)).toBe("97.2291 /100");
  });

  it("formats rates and scientific parity diffs", () => {
    expect(formatRatePct(0.07871584, 3)).toBe("7.872%");
    expect(formatSci(1.42e-14)).toBe("1.42e-14");
    expect(formatSci(0)).toBe("0");
  });

  it("maps typed backend error classes including SessionNotFoundError", () => {
    expect(errorCategoryNote("UnsupportedConventionError").category).toBe(
      "Outside scope by design"
    );
    expect(errorCategoryNote("SessionNotFoundError").category).toBe("Session expired");
  });
});

describe("formatSmallPct", () => {
  it("shows a readable value or ≈ 0 instead of a signed zero", () => {
    expect(formatSmallPct(-0.0010311)).toBe("-0.001%");
    expect(formatSmallPct(0.0123)).toBe("+0.012%");
    expect(formatSmallPct(-1.99e-6)).toBe("≈ 0%");
    expect(formatSmallPct(0)).toBe("≈ 0%");
    expect(formatSmallPct(Number.NaN)).toBe("NaN");
  });
});
