export type Status = "OK" | "MATURED" | "ERROR";
export type Engine = "float64_scalar" | "float64_batch" | "decimal50_reference";
export type ApiEngineParam = "scalar" | "batch" | "reference";

export interface CashflowRow {
  period: number;
  kind: "REGULAR" | "SHORT_STUB" | "LONG_STUB" | "ZERO";
  accrual_start: string;
  accrual_end: string;
  payment_date: string;
  accrual_factor: string;
  accrual_factor_decimal: number;
  coupon_amount: number;
  redemption_amount: number;
  eligible: boolean;
  df?: number;
  pv?: number;
}

export interface PricedRow {
  bond_id: string;
  status: "OK";
  currency: string;
  snapshot_id: string;
  valuation_date: string;
  settlement_date: string;
  curve_id: string;
  shift_bp: number;
  warnings: string[];
  engine: Engine;
  dirty_amount: number | string;
  clean_amount: number | string;
  accrued_amount: number | string;
  clean_price_per_100: number | string;
  dirty_price_per_100: number | string;
  outstanding_notional: number | string;
  cashflows?: CashflowRow[];
  cashflows_source?: string;
}

export interface FailedRow {
  bond_id: string | null;
  status: "ERROR" | "MATURED";
  engine: string;
  snapshot_id: string;
  valuation_date: string;
  error_type: string;
  message: string;
  field: string | null;
}

export type PriceResponseRow = PricedRow | FailedRow;

export interface RiskRow {
  bond_id: string;
  dirty_amount: number;
  curve_duration_years: number;
  curve_convexity: number;
  curve_dv01_amount: number;
  ytm: number | null;
  yield_modified_duration_years: number | null;
  yield_convexity: number | null;
  yield_dv01_amount: number | null;
  ytm_reason: string;
}

export interface ScenarioRow {
  bond_id: string;
  shift_bp: number;
  dirty: number;
  actual_pct_change: number;
  taylor_pct_change: number;
  taylor_error_pct: number;
}

export interface VerifyCheck {
  check_id: string;
  name: string;
  status: "PASS" | "FAIL" | "NOT_RUN";
  detail: string;
}

export interface VerifyReport {
  outcome: "PASS" | "FAIL" | "INCOMPLETE";
  pass: number;
  fail: number;
  not_run: number;
  mandatory_not_passed: string[];
  scope: {
    settlement_date: string | null;
    shift_bp: number;
    note: string;
  };
  checks: VerifyCheck[];
}

export interface BridgeRow {
  bond_id: string;
  shock: string;
  demand_change_pct_linear: number;
  d_ln_q_d_rate: number;
  duration_used: number;
  clean_price_per_100?: number;
  curve_duration?: number;
  caveat: string;
}

export interface ElasticityReport {
  model: string;
  price_basis: "CLEAN_PER_100";
  data_source: string;
  n_used: number;
  n_excluded: Record<string, number>;
  n_bonds: number;
  elasticity: number;
  standard_error_hc3: number;
  ci_95: [number, number];
  t_stat: number | null;
  t_stat_reason: string | null;
  df: number;
  r_squared: number;
  condition_number: number;
  max_leverage: number;
  identification_assumption: string;
  warnings: string[];
  scenario_results: {
    bond_id: string;
    price_change_pct: number;
    new_price_per_100: number;
    demand_ratio: number;
    demand_change_pct: number;
    warning?: string;
  }[];
  rate_bridge: BridgeRow[];
  yield_bridge: (BridgeRow & { ytm: number })[];
  bridge_unavailable: {
    bond_id: string;
    bridge: string;
    status: "UNAVAILABLE";
    reason: string;
  }[];
  finite_curve_shocks: {
    bond_id: string;
    curve_shock_bp: number;
    clean_price_per_100: number;
    demand_ratio: number;
    demand_change_pct: number;
    warning?: string;
  }[];
}

export interface ApiError {
  error_type: string;
  message: string;
  field: string | null;
  bond_id: string | null;
}

export interface ParseFailure {
  index: number;
  bond_id: string | null;
  error_type: string;
  message: string;
  field: string | null;
}

export interface LoadSessionResponse {
  session_id: string;
  snapshot_id: string;
  valuation_date: string;
  counts: {
    bonds_input: number;
    bonds_compiled: number;
    bonds_resolved: number;
    parse_failures: number;
    compile_failures: number;
    resolve_failures: number;
    curves: number;
    calendars: number;
    demand_rows: number | null;
  };
  parse_failures: ParseFailure[];
  has_demand: boolean;
}

export interface CurveNodePoint {
  date: string;
  days: number;
  years: number;
  df: number;
  zero_rate: number;
  is_node: boolean;
  quote_raw?: string;
}

export interface CurveSummary {
  curve_id: string;
  currency: string;
  valuation_date: string;
  quote_type: string;
  last_date: string;
  nodes: CurveNodePoint[];
  sampled: CurveNodePoint[];
}

export interface ExplainStructured {
  bond_id: string;
  snapshot_id: string;
  valuation_date: string;
  settlement_date: string;
  shift_bp?: number;
  currency: string;
  instrument_type: string;
  notional: number;
  coupon_rate: number | null;
  coupon_frequency: number | null;
  day_count: string | null;
  end_of_month: boolean;
  first_coupon_date: string | null;
  accrual_start: string;
  maturity: string;
  redemption_percent: number;
  calendar_id: string;
  payment_convention: string;
  curve_id: string;
  quote_type: string;
  accrued_amount: number;
  accrued_year_fraction: string | null;
  accrued_year_fraction_decimal: number | null;
  icma_accrual_refs: {
    start: string;
    end: string;
    days: number;
    freq: number;
    period_days: number;
    fraction: string;
  }[];
  dv_s: number;
  log_dv_s: number;
  dirty_amount: number;
  clean_amount: number;
  dirty_per_100: number;
  clean_per_100: number;
  ref_dirty_per_100: string;
  ref_clean_per_100: string;
  float_vs_ref_dirty_diff: number;
  periods: (CashflowRow & {
    icma_refs?: [string, string][];
    dv_d?: number;
  })[];
}

export interface ExplainResponse {
  bond_id: string;
  text: string;
  structured: ExplainStructured;
}

export interface RiskApiResponse {
  snapshot_id: string;
  valuation_date: string;
  settlement_date?: string | null;
  shift_bp?: number;
  shifts_bp: number[];
  risk: RiskRow[];
  scenarios: ScenarioRow[];
  errors: { bond_id: string; error_type: string; message: string }[];
}

export interface BenchmarkWorkload {
  bonds_input: number;
  bonds_priced: number;
  bonds_rejected: number;
  cash_flows: number;
  groups: number;
  unique_payment_dates: number;
  seed: number;
  cold: Record<string, number>;
  warm: Record<string, unknown>;
  throughput: Record<string, number>;
  scenarios: Record<string, unknown>;
  reference: {
    sample_size: number;
    decimal_bonds_per_s: number;
    tolerance: string;
    dirty_per_100_abs_error: { max: number; p99: number; median: number };
    clean_per_100_abs_error_max: number;
    exceeding_tolerance: number;
  };
  parity_all_priced: {
    max_rel_diff_batch_vs_packed_scalar: number;
    max_rel_diff_batch_vs_raw_vectorised: number;
  };
  peak_rss_mb: number;
}

export interface BenchmarkJson {
  environment: Record<string, unknown>;
  workloads: Record<string, BenchmarkWorkload>;
}

export interface MonteCarloRow {
  design: string;
  n: number;
  beta_true: number;
  n_seeds: number;
  n_ok: number;
  n_failed: number;
  failure_rate: number;
  bias: number;
  rmse: number;
  mean_ci_width: number;
  coverage_95: number;
  coverage_mc_se: number;
}

export interface OracleMatrixRow {
  fixture: string;
  layer: string;
  status: string;
  reason: string;
  detail: string;
}

export type ScreenId =
  | "inputs"
  | "portfolio"
  | "curve"
  | "verify"
  | "elasticity"
  | "evidence";
