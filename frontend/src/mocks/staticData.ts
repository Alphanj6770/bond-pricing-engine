import pricesRaw from "@/mocks/data/prices.json";
import verifyRaw from "@/mocks/data/verify.json";
import elasticityRaw from "@/mocks/data/elasticity.json";
import benchmarkRaw from "@/mocks/data/benchmark.json";
import montecarloRaw from "@/mocks/data/montecarlo.json";
import marketRaw from "@/mocks/data/market.json";
import explainLongstubTxt from "@/mocks/data/explain_CORP-LONGSTUB.txt?raw";
import riskCsvRaw from "@/mocks/data/risk.csv?raw";
import scenariosCsvRaw from "@/mocks/data/scenarios.csv?raw";
import oracleCsvRaw from "@/mocks/data/oracle_matrix.csv?raw";
import bondsRaw from "@/mocks/data/bonds.json";
import calendarsRaw from "@/mocks/data/calendars.json";
import type {
  BenchmarkJson,
  CurveNodePoint,
  CurveSummary,
  ElasticityReport,
  ExplainResponse,
  MonteCarloRow,
  OracleMatrixRow,
  PricedRow,
  PriceResponseRow,
  RiskRow,
  ScenarioRow,
  VerifyCheck,
} from "@/types/bondforge";

function parseCsv(text: string): Record<string, string>[] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        field += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(field);
      if (row.some((c) => c.length > 0)) rows.push(row);
      row = [];
      field = "";
    } else {
      field += ch;
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field);
    if (row.some((c) => c.length > 0)) rows.push(row);
  }
  if (rows.length === 0) return [];
  const header = rows[0];
  return rows.slice(1).map((r) => {
    const rec: Record<string, string> = {};
    header.forEach((h, idx) => {
      rec[h] = r[idx] ?? "";
    });
    return rec;
  });
}

export const STATIC_PRICES: PriceResponseRow[] = pricesRaw as PriceResponseRow[];
export const STATIC_VERIFY: VerifyCheck[] = verifyRaw as VerifyCheck[];
export const STATIC_ELASTICITY: ElasticityReport =
  elasticityRaw as unknown as ElasticityReport;
export const STATIC_BENCHMARK: BenchmarkJson = benchmarkRaw as BenchmarkJson;
export const STATIC_MONTECARLO: MonteCarloRow[] = montecarloRaw as MonteCarloRow[];
export const STATIC_SAMPLE_BONDS = bondsRaw;
export const STATIC_SAMPLE_CALENDARS = calendarsRaw;
export const STATIC_SAMPLE_MARKET = marketRaw;

export const STATIC_RISK: RiskRow[] = parseCsv(riskCsvRaw).map((r) => ({
  bond_id: r.bond_id,
  dirty_amount: Number(r.dirty_amount),
  curve_duration_years: Number(r.curve_duration_years),
  curve_convexity: Number(r.curve_convexity),
  curve_dv01_amount: Number(r.curve_dv01_amount),
  ytm: r.ytm ? Number(r.ytm) : null,
  yield_modified_duration_years: r.yield_modified_duration_years
    ? Number(r.yield_modified_duration_years)
    : null,
  yield_convexity: r.yield_convexity ? Number(r.yield_convexity) : null,
  yield_dv01_amount: r.yield_dv01_amount ? Number(r.yield_dv01_amount) : null,
  ytm_reason: r.ytm_reason ?? "",
}));

export const STATIC_SCENARIOS: ScenarioRow[] = parseCsv(scenariosCsvRaw).map((r) => ({
  bond_id: r.bond_id,
  shift_bp: Number(r.shift_bp),
  dirty: Number(r.dirty),
  actual_pct_change: Number(r.actual_pct_change),
  taylor_pct_change: Number(r.taylor_pct_change),
  taylor_error_pct: Number(r.taylor_error_pct),
}));

export const STATIC_ORACLE_MATRIX: OracleMatrixRow[] = parseCsv(oracleCsvRaw).map((r) => ({
  fixture: r.fixture,
  layer: r.layer,
  status: r.status,
  reason: r.reason,
  detail: r.detail,
}));

export function buildStaticCurves(): CurveSummary[] {
  const valDate = new Date(marketRaw.valuation_date + "T00:00:00Z").getTime();
  const dayMs = 86400000;
  return marketRaw.curves.map((cv) => {
    const nodes: CurveNodePoint[] = [
      {
        date: marketRaw.valuation_date,
        days: 0,
        years: 0,
        df: 1,
        zero_rate: Number(cv.nodes[0]?.value ?? 0),
        is_node: true,
        quote_raw: "anchor DF=1",
      },
    ];
    for (const n of cv.nodes) {
      const days = Math.round(
        (new Date(n.date + "T00:00:00Z").getTime() - valDate) / dayMs
      );
      const years = days / 365;
      const q = Number(n.value);
      const df = cv.quote_type === "CONTINUOUS_ZERO_RATE" ? Math.exp(-q * years) : q;
      const zero_rate =
        cv.quote_type === "CONTINUOUS_ZERO_RATE" ? q : years > 0 ? -Math.log(q) / years : 0;
      nodes.push({
        date: n.date,
        days,
        years,
        df,
        zero_rate,
        is_node: true,
        quote_raw: n.value,
      });
    }
    if (nodes.length > 1) {
      nodes[0].zero_rate = nodes[1].zero_rate;
    }
    const sampled: CurveNodePoint[] = [];
    for (let i = 0; i < nodes.length - 1; i++) {
      const a = nodes[i];
      const b = nodes[i + 1];
      const steps = 10;
      for (let s = 0; s < steps; s++) {
        const w = s / steps;
        const days = Math.round(a.days + w * (b.days - a.days));
        const years = days / 365;
        const logDf = (1 - w) * Math.log(a.df) + w * Math.log(b.df);
        const df = Math.exp(logDf);
        const zero_rate = years > 0 ? -logDf / years : a.zero_rate;
        const dt = new Date(valDate + days * dayMs).toISOString().slice(0, 10);
        sampled.push({
          date: dt,
          days,
          years,
          df,
          zero_rate,
          is_node: s === 0,
        });
      }
    }
    if (nodes.length > 0) {
      sampled.push(nodes[nodes.length - 1]);
    }
    return {
      curve_id: cv.curve_id,
      currency: cv.currency,
      valuation_date: marketRaw.valuation_date,
      quote_type: cv.quote_type,
      last_date: nodes[nodes.length - 1]?.date ?? marketRaw.valuation_date,
      nodes,
      sampled,
    };
  });
}

export function buildStaticExplain(bondId: string): ExplainResponse | null {
  const priced = STATIC_PRICES.find(
    (r): r is PricedRow => r.status === "OK" && r.bond_id === bondId
  );
  if (!priced) return null;
  const spec = STATIC_SAMPLE_BONDS.bonds.find((b) => b.bond_id === bondId);
  const periods = priced.cashflows ?? [];
  const text =
    bondId === "CORP-LONGSTUB"
      ? explainLongstubTxt
      : [
          `BOND ${priced.bond_id}  ${spec?.instrument_type ?? "FIXED_RATE_BULLET"}  ${priced.currency}`,
          `MARKET curve ${priced.curve_id}, valuation ${priced.valuation_date}, settlement ${priced.settlement_date}`,
          `PRICE dirty=${priced.dirty_amount} clean=${priced.clean_amount} accrued=${priced.accrued_amount}`,
          `(Start the local API server for the full live decimal hand-trace text.)`,
        ].join("\n");

  const isLongstub = bondId === "CORP-LONGSTUB";
  return {
    bond_id: bondId,
    text,
    structured: {
      bond_id: priced.bond_id,
      snapshot_id: priced.snapshot_id,
      valuation_date: priced.valuation_date,
      settlement_date: priced.settlement_date,
      currency: priced.currency,
      instrument_type: spec?.instrument_type ?? "FIXED_RATE_BULLET",
      notional: Number(spec?.notional ?? priced.outstanding_notional),
      coupon_rate: spec?.coupon_rate ? Number(spec.coupon_rate) : null,
      coupon_frequency: spec?.coupon_frequency ?? null,
      day_count: spec?.day_count ?? null,
      end_of_month: Boolean(spec?.end_of_month),
      first_coupon_date: spec?.first_coupon_date ?? null,
      accrual_start: spec?.accrual_start_date ?? "",
      maturity: spec?.maturity_date ?? "",
      redemption_percent: spec?.redemption_percent ? Number(spec.redemption_percent) : 100,
      calendar_id: spec?.calendar_id ?? "",
      payment_convention: spec?.payment_convention ?? "",
      curve_id: priced.curve_id,
      quote_type: "CONTINUOUS_ZERO_RATE",
      accrued_amount: Number(priced.accrued_amount),
      accrued_year_fraction: isLongstub ? "12994/16653" : null,
      accrued_year_fraction_decimal: isLongstub ? 0.7802798295 : null,
      icma_accrual_refs: isLongstub
        ? [
            { start: "2025-12-15", end: "2026-06-15", days: 106, freq: 2, period_days: 182, fraction: "53/182" },
            { start: "2026-06-15", end: "2026-12-15", days: 179, freq: 2, period_days: 183, fraction: "179/366" },
          ]
        : [],
      dv_s: isLongstub ? 0.9998027592 : 1,
      log_dv_s: isLongstub ? -0.0001972603 : 0,
      dirty_amount: Number(priced.dirty_amount),
      clean_amount: Number(priced.clean_amount),
      dirty_per_100: Number(priced.dirty_price_per_100),
      clean_per_100: Number(priced.clean_price_per_100),
      ref_dirty_per_100: isLongstub
        ? "106.42791997105280802918"
        : String(priced.dirty_price_per_100),
      ref_clean_per_100: String(priced.clean_price_per_100),
      float_vs_ref_dirty_diff: isLongstub ? 1.42e-14 : 0,
      periods: periods.map((p, idx) => ({
        ...p,
        icma_refs:
          isLongstub && idx === 0
            ? [
                ["2025-12-15", "2026-06-15"],
                ["2026-06-15", "2026-12-15"],
              ]
            : undefined,
      })),
    },
  };
}
