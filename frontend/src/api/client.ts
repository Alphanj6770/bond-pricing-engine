import type {
  ApiEngineParam,
  ApiError,
  BenchmarkJson,
  CurveSummary,
  ElasticityReport,
  ExplainResponse,
  LoadSessionResponse,
  MonteCarloRow,
  OracleMatrixRow,
  PriceResponseRow,
  RiskApiResponse,
  VerifyCheck,
} from "@/types/bondforge";

export class BondforgeApiError extends Error {
  readonly apiError: ApiError;
  readonly status: number;

  constructor(status: number, apiError: ApiError) {
    super(`${apiError.error_type}: ${apiError.message}`);
    this.status = status;
    this.apiError = apiError;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const text = await res.text();
  let parsed: unknown;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    throw new Error(`HTTP ${res.status}: ${text.slice(0, 200)}`);
  }
  if (!res.ok) {
    if (parsed && typeof parsed === "object" && "error_type" in parsed) {
      throw new BondforgeApiError(res.status, parsed as ApiError);
    }
    throw new Error(`HTTP ${res.status}`);
  }
  return parsed as T;
}

export async function checkApiHealth(): Promise<boolean> {
  try {
    const res = await fetch("/api/health");
    return res.ok;
  } catch {
    return false;
  }
}

export async function loadSampleSession(): Promise<LoadSessionResponse> {
  return requestJson<LoadSessionResponse>("/api/load", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sample: true }),
  });
}

/**
 * Upload raw file strings via multipart/form-data so decimal strings and JSON literals
 * reach bondforge.io verbatim without browser JSON.parse -> float coercion.
 */
export async function loadCustomSessionRaw(payload: {
  bondsText: string;
  calendarsText: string;
  marketText: string;
  demandCsv?: string | null;
}): Promise<LoadSessionResponse> {
  const form = new FormData();
  form.append("bonds", new Blob([payload.bondsText], { type: "application/json" }), "bonds.json");
  form.append(
    "calendars",
    new Blob([payload.calendarsText], { type: "application/json" }),
    "calendars.json"
  );
  form.append("market", new Blob([payload.marketText], { type: "application/json" }), "market.json");
  if (payload.demandCsv) {
    form.append("demand", new Blob([payload.demandCsv], { type: "text/csv" }), "demand.csv");
  }
  return requestJson<LoadSessionResponse>("/api/load", {
    method: "POST",
    body: form,
  });
}

export async function fetchPrices(params: {
  session: string;
  engine: ApiEngineParam;
  shift_bp: number;
  settlement_date?: string;
  audit?: boolean;
}): Promise<PriceResponseRow[]> {
  return requestJson<PriceResponseRow[]>("/api/price", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
}

export async function fetchExplain(
  session: string,
  bondId: string,
  shiftBp: number,
  settlementDate?: string | null
): Promise<ExplainResponse> {
  const params = new URLSearchParams({
    session,
    shift_bp: String(shiftBp),
  });
  if (settlementDate) params.set("settlement_date", settlementDate);
  return requestJson<ExplainResponse>(
    `/api/explain/${encodeURIComponent(bondId)}?${params.toString()}`
  );
}

export async function fetchCurves(session: string): Promise<{
  snapshot_id: string;
  valuation_date: string;
  curves: CurveSummary[];
}> {
  return requestJson(`/api/curve?session=${encodeURIComponent(session)}`);
}

export async function fetchRisk(params: {
  session: string;
  shift_bp?: number;
  settlement_date?: string;
  shifts_bp?: number[];
}): Promise<RiskApiResponse> {
  return requestJson<RiskApiResponse>("/api/risk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
}

export async function fetchVerify(
  session: string,
  settlementDate?: string | null
): Promise<VerifyCheck[]> {
  return requestJson<VerifyCheck[]>("/api/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session,
      ...(settlementDate ? { settlement_date: settlementDate } : {}),
    }),
  });
}

export async function fetchElasticity(
  session: string,
  controls: string[],
  shiftBp: number,
  settlementDate?: string | null
): Promise<ElasticityReport> {
  return requestJson<ElasticityReport>("/api/elasticity", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session,
      controls,
      shift_bp: shiftBp,
      ...(settlementDate ? { settlement_date: settlementDate } : {}),
    }),
  });
}

export async function fetchBenchmarkResult(): Promise<BenchmarkJson> {
  return requestJson<BenchmarkJson>("/api/results/benchmark");
}

export async function fetchMontecarloResult(): Promise<MonteCarloRow[]> {
  return requestJson<MonteCarloRow[]>("/api/results/montecarlo");
}

export async function fetchOracleMatrixCsv(): Promise<OracleMatrixRow[]> {
  const res = await fetch("/api/results/oracle_matrix");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const text = await res.text();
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
    return {
      fixture: rec.fixture ?? "",
      layer: rec.layer ?? "",
      status: rec.status ?? "",
      reason: rec.reason ?? "",
      detail: rec.detail ?? "",
    };
  });
}
