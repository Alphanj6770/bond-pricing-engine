import Decimal from "decimal.js";
import type { ApiEngineParam, Engine } from "@/types/bondforge";

export function toApiEngine(engine: Engine): ApiEngineParam {
  if (engine === "float64_batch") return "batch";
  if (engine === "decimal50_reference") return "reference";
  return "scalar";
}

export function engineLabel(engine: Engine | string): string {
  switch (engine) {
    case "float64_scalar":
    case "scalar":
      return "float64_scalar";
    case "float64_batch":
    case "batch":
      return "float64_batch";
    case "decimal50_reference":
    case "reference":
      return "decimal50_reference";
    default:
      return engine;
  }
}

/**
 * Format a numeric or 50-digit decimal string value at display time only.
 * Never passes decimal50_reference strings through Number().
 */
export function formatDecimalString(
  val: number | string,
  decimals = 4,
  isReference = false
): string {
  if (typeof val === "string") {
    try {
      const d = new Decimal(val);
      const fixed = d.toFixed(decimals);
      const [intPart, fracPart] = fixed.split(".");
      const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
      return fracPart !== undefined ? `${grouped}.${fracPart}` : grouped;
    } catch {
      return val;
    }
  }
  if (!Number.isFinite(val)) return String(val);
  if (isReference) {
    return new Decimal(val).toFixed(decimals);
  }
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(val);
}

export function formatCurrencyAmount(
  val: number | string,
  currency: string,
  engine?: Engine | string,
  decimals = 2
): string {
  const isRef = engine === "decimal50_reference";
  return `${formatDecimalString(val, decimals, isRef)} ${currency}`;
}

export function formatPer100(
  val: number | string,
  engine?: Engine | string,
  decimals = 6
): string {
  const isRef = engine === "decimal50_reference";
  return `${formatDecimalString(val, decimals, isRef)} /100`;
}

export function formatPct(val: number, decimals = 4): string {
  if (!Number.isFinite(val)) return String(val);
  return `${val >= 0 ? "+" : ""}${val.toFixed(decimals)}%`;
}

/** A percentage that is usually tiny (e.g. a Taylor approximation error): 3 decimals, and "≈ 0%" below display
 * precision instead of a misleading "-0.000%". The exact value stays available in the CSV/JSON outputs. */
export function formatSmallPct(val: number, decimals = 3): string {
  if (!Number.isFinite(val)) return String(val);
  if (Math.abs(val) < 0.5 * 10 ** -decimals) return "≈ 0%";
  return formatPct(val, decimals);
}

export function formatRatePct(rate: number, decimals = 3): string {
  if (!Number.isFinite(rate)) return String(rate);
  return `${(rate * 100).toFixed(decimals)}%`;
}

export function formatSci(val: number): string {
  if (!Number.isFinite(val)) return String(val);
  if (val === 0) return "0";
  return val.toExponential(2);
}

export function errorCategoryNote(errorType: string): {
  category: string;
  guidance: string;
} {
  switch (errorType) {
    case "ValidationError":
      return { category: "Input schema", guidance: "Fix input field or value" };
    case "UnsupportedConventionError":
      return { category: "Outside scope by design", guidance: "Convention not supported" };
    case "CurveDomainError":
      return { category: "Curve missing / out of domain", guidance: "Extrapolation disabled; check curve nodes" };
    case "SettlementError":
      return { category: "Settlement rule", guidance: "Check valuation/settlement date alignment" };
    case "MaturedError":
      return { category: "Matured bond", guidance: "Settlement on or after maturity" };
    case "NumericalError":
      return { category: "Numerical domain", guidance: "Overflow or non-positive domain" };
    case "SolverError":
      return { category: "YTM solver", guidance: "Could not bracket/converge periodic yield" };
    case "IdentificationError":
      return { category: "Statistics not identified", guidance: "Insufficient df, collinearity, or leverage" };
    case "SessionNotFoundError":
      return { category: "Session expired", guidance: "Reload sample or upload files again" };
    default:
      return { category: "Engine error", guidance: "Inspect error details" };
  }
}
