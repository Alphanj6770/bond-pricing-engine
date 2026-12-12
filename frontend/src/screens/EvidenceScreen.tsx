import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { StatusChip } from "@/components/StatusChip";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/StateViews";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CHART_AXIS_TICK,
  CHART_TOOLTIP_STYLE,
  ChartCard,
  DataTable,
  Input,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { formatDecimalString, formatSci } from "@/lib/format";
import type {
  ApiError,
  BenchmarkJson,
  BenchmarkWorkload,
  MonteCarloRow,
  OracleMatrixRow,
} from "@/types/bondforge";

export function BenchmarkTable({ data }: { data: BenchmarkJson }) {
  const workloads = Object.entries(data.workloads);
  const chartData = useMemo(
    () =>
      workloads.map(([name, w]) => ({
        workload: name,
        batch: w.throughput.batch_bonds_per_s,
        scalar: w.throughput.scalar_bonds_per_s,
        speedup: w.throughput.speedup_batch_vs_packed_scalar,
      })),
    [workloads]
  );

  const tableRows: { name: string; w: BenchmarkWorkload }[] = workloads.map(([name, w]) => ({
    name,
    w,
  }));

  return (
    <div className="space-y-3">
      <Card>
        <CardHeader className="py-2">
          <CardTitle>Hardware &amp; Environment</CardTitle>
        </CardHeader>
        <CardContent className="p-3 font-mono text-[11px] text-muted flex flex-wrap gap-x-4 gap-y-1">
          <span>CPU: {String(data.environment.cpu ?? "")}</span>
          <span>Cores: {String(data.environment.cores ?? "")}</span>
          <span>RAM: {String(data.environment.ram_gb ?? "")} GB</span>
          <span>Python: {String(data.environment.python ?? "")}</span>
          <span>NumPy: {String(data.environment.numpy ?? "")}</span>
          <span>Commit: {String(data.environment.git_sha ?? "unrecorded")}</span>
          <span>Tree: {data.environment.git_dirty === false ? "clean" : data.environment.git_dirty === true ? "modified" : "unrecorded"}</span>
          <span>{String(data.environment.threads ?? "")}</span>
        </CardContent>
      </Card>

      <ChartCard
        title="Throughput Scaling: Batch vs Packed Scalar (bonds/sec)"
        heightClass="h-48"
        headerRight={
          <div className="flex gap-1.5">
            {chartData.map((d) => (
              <Badge key={d.workload} variant="accent">
                {d.workload}: {d.speedup.toFixed(1)}×
              </Badge>
            ))}
          </div>
        }
      >
        <BarChart data={chartData} margin={{ top: 8, right: 16, left: 8, bottom: 4 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="workload" tick={CHART_AXIS_TICK} />
          <YAxis
            tick={CHART_AXIS_TICK}
            tickFormatter={(v: number) =>
              v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)}M` : `${(v / 1000).toFixed(0)}k`
            }
          />
          <RTooltip
            cursor={{ fill: "var(--accent-tint)" }}
            contentStyle={CHART_TOOLTIP_STYLE}
            formatter={(val: unknown, name: string) => [
              `${formatDecimalString(Number(val), 0)} bonds/s`,
              name === "batch" ? "Batch kernel" : "Packed scalar",
            ]}
          />
          <Bar dataKey="batch" fill="var(--accent)" isAnimationActive={false} />
          <Bar dataKey="scalar" fill="var(--muted)" isAnimationActive={false} />
        </BarChart>
      </ChartCard>

      <DataTable
        rows={tableRows}
        rowKey={(r) => r.name}
        columns={[
          { key: "name", header: "Workload", render: (r) => <span className="font-mono font-semibold">{r.name}</span> },
          {
            key: "bonds",
            header: "Bonds (OK / Rej)",
            align: "right",
            render: (r) => `${r.w.bonds_priced.toLocaleString()} / ${r.w.bonds_rejected.toLocaleString()}`,
          },
          { key: "cf", header: "Cash Flows", align: "right", render: (r) => r.w.cash_flows.toLocaleString() },
          {
            key: "batch",
            header: "Batch (bonds/s)",
            align: "right",
            render: (r) => <span className="font-medium">{formatDecimalString(r.w.throughput.batch_bonds_per_s, 0)}</span>,
          },
          {
            key: "scalar",
            header: "Scalar (bonds/s)",
            align: "right",
            render: (r) => formatDecimalString(r.w.throughput.scalar_bonds_per_s, 0),
          },
          {
            key: "speedup",
            header: "Speedup",
            align: "right",
            render: (r) => <span className="text-accent font-semibold">{r.w.throughput.speedup_batch_vs_packed_scalar.toFixed(1)}×</span>,
          },
          {
            key: "ref",
            header: "Max |f64 - Dec50|",
            align: "right",
            render: (r) =>
              `${formatSci(r.w.reference.dirty_per_100_abs_error.max)} (${r.w.reference.exceeding_tolerance} fail)`,
          },
          {
            key: "rel",
            header: "Batch vs Scalar Rel",
            align: "right",
            render: (r) => formatSci(r.w.parity_all_priced.max_rel_diff_batch_vs_packed_scalar),
          },
          { key: "rss", header: "Peak RSS (MB)", align: "right", render: (r) => `${r.w.peak_rss_mb.toFixed(1)} MB` },
        ]}
      />
    </div>
  );
}

export function MonteCarloTable({ rows }: { rows: MonteCarloRow[] }) {
  const chartData = useMemo(
    () =>
      rows.map((r) => ({
        label: `${r.design} (n=${r.n})`,
        coverage_pct: r.coverage_95 * 100,
      })),
    [rows]
  );

  return (
    <div className="space-y-3">
      <ChartCard
        title="HC3 95% Confidence Interval Coverage vs Nominal 95% Target"
        heightClass="h-44"
        headerRight={<Badge variant="warn">endogenous design demonstrates omitted-variable bias</Badge>}
      >
        <BarChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="label" tick={CHART_AXIS_TICK} />
          <YAxis domain={[0, 100]} tick={CHART_AXIS_TICK} tickFormatter={(v: number) => `${v}%`} />
          <ReferenceLine y={95} stroke="var(--ok)" strokeDasharray="4 4" />
          <RTooltip
            cursor={{ fill: "var(--accent-tint)" }}
            contentStyle={CHART_TOOLTIP_STYLE}
            formatter={(val: unknown) => [`${Number(val).toFixed(1)}%`, "95% Coverage"]}
          />
          <Bar dataKey="coverage_pct" fill="var(--accent)" isAnimationActive={false} />
        </BarChart>
      </ChartCard>

      <DataTable
        rows={rows}
        rowKey={(r, idx) => `${r.design}-${r.n}-${idx}`}
        rowStyle={(r) => (r.design === "endogenous" ? { backgroundColor: "var(--warn-tint)" } : undefined)}
        columns={[
          { key: "design", header: "Design", render: (r) => <span className="font-mono font-medium">{r.design}</span> },
          { key: "n", header: "n", align: "right" },
          { key: "seeds", header: "Seeds (OK)", align: "right", render: (r) => `${r.n_ok} / ${r.n_seeds}` },
          { key: "beta_true", header: "β true", align: "right", render: (r) => r.beta_true.toFixed(2) },
          { key: "bias", header: "Bias", align: "right", render: (r) => (r.bias >= 0 ? `+${r.bias.toFixed(4)}` : r.bias.toFixed(4)) },
          { key: "rmse", header: "RMSE", align: "right", render: (r) => r.rmse.toFixed(4) },
          { key: "mean_ci_width", header: "Mean CI Width", align: "right", render: (r) => r.mean_ci_width.toFixed(4) },
          {
            key: "coverage",
            header: "95% Coverage ± SE",
            align: "right",
            render: (r) => (
              <span className="font-medium">
                {(r.coverage_95 * 100).toFixed(1)}% ± {(r.coverage_mc_se * 100).toFixed(2)}%
              </span>
            ),
          },
        ]}
      />
    </div>
  );
}

export function OracleMatrixTable({ rows }: { rows: OracleMatrixRow[] }) {
  const [filter, setFilter] = useState("");
  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (r) =>
        r.fixture.toLowerCase().includes(q) ||
        r.layer.toLowerCase().includes(q) ||
        r.status.toLowerCase().includes(q) ||
        r.detail.toLowerCase().includes(q)
    );
  }, [rows, filter]);

  const counts = useMemo(() => {
    const m: Record<string, number> = {};
    for (const r of rows) m[r.status] = (m[r.status] ?? 0) + 1;
    return m;
  }, [rows]);

  return (
    <div className="space-y-2.5">
      {rows.length < 289 && (
        <Alert variant="warn">
          <AlertTitle>Partial oracle matrix ({rows.length} rows)</AlertTitle>
          <AlertDescription>
            Expected 289 comparison rows across 32 fixtures. Run{" "}
            <span className="font-mono">make oracle</span> to regenerate the full{" "}
            <span className="font-mono">results/oracle_matrix.csv</span>.
          </AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          <Badge variant="secondary">{rows.length} comparison rows</Badge>
          {Object.entries(counts).map(([k, v]) => (
            <Badge key={k} variant={k === "MATCH" ? "ok" : k.includes("FAIL") ? "bad" : "warn"}>
              {k}: {v}
            </Badge>
          ))}
        </div>
        <Input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter fixture, layer, status..."
          className="w-64"
        />
      </div>
      <DataTable
        rows={filtered}
        stickyHeader
        maxHeightClass="max-h-[540px] overflow-y-auto"
        rowKey={(r, idx) => `${r.fixture}-${idx}`}
        columns={[
          { key: "fixture", header: "Fixture", render: (r) => <span className="font-mono">{r.fixture}</span> },
          { key: "layer", header: "Layer", render: (r) => <span className="font-mono text-muted">{r.layer}</span> },
          {
            key: "status",
            header: "Status",
            render: (r) => (
              <StatusChip
                status={
                  r.status === "MATCH"
                    ? "PASS"
                    : r.status.includes("DISAGREE") || r.status.includes("FAIL")
                      ? "FAIL"
                      : "NOT_RUN"
                }
              />
            ),
          },
          { key: "reason", header: "Reason", render: (r) => <span className="font-mono text-muted">{r.reason || "n/a"}</span> },
          { key: "detail", header: "Detail", render: (r) => <span className="font-mono text-[11px]">{r.detail}</span> },
        ]}
      />
    </div>
  );
}

export function EvidenceTabs({
  activeTab,
  onTabChange,
  benchmark,
  montecarlo,
  oracleMatrix,
  error,
  loading,
}: {
  activeTab: "benchmark" | "montecarlo" | "oracle";
  onTabChange: (t: "benchmark" | "montecarlo" | "oracle") => void;
  benchmark: BenchmarkJson | null;
  montecarlo: MonteCarloRow[] | null;
  oracleMatrix: OracleMatrixRow[] | null;
  error: ApiError | Error | null;
  loading: boolean;
}) {
  return (
    <Tabs value={activeTab} onValueChange={(v) => onTabChange(v as "benchmark" | "montecarlo" | "oracle")}>
      <TabsList>
        <TabsTrigger value="benchmark">Benchmark (W1–W3)</TabsTrigger>
        <TabsTrigger value="montecarlo">Monte Carlo Calibration</TabsTrigger>
        <TabsTrigger value="oracle">QuantLib Oracle Matrix</TabsTrigger>
      </TabsList>

      <TabsContent value="benchmark" className="mt-3">
        {error ? <ErrorState error={error} /> : loading ? <LoadingSkeleton /> : benchmark ? (
          <BenchmarkTable data={benchmark} />
        ) : (
          <EmptyState title="Benchmark data not found" description="Run make benchmark to generate results/benchmark.json." />
        )}
      </TabsContent>

      <TabsContent value="montecarlo" className="mt-3">
        {error ? <ErrorState error={error} /> : loading ? <LoadingSkeleton /> : montecarlo ? (
          <MonteCarloTable rows={montecarlo} />
        ) : (
          <EmptyState title="Monte Carlo data not found" description="Run make montecarlo to generate results/montecarlo.json." />
        )}
      </TabsContent>

      <TabsContent value="oracle" className="mt-3">
        {error ? <ErrorState error={error} /> : loading ? <LoadingSkeleton /> : oracleMatrix ? (
          <OracleMatrixTable rows={oracleMatrix} />
        ) : (
          <EmptyState title="Oracle matrix not found" description="Run make oracle to generate results/oracle_matrix.csv." />
        )}
      </TabsContent>
    </Tabs>
  );
}

export function EvidenceScreen({
  activeTab,
  onTabChange,
  benchmark,
  montecarlo,
  oracleMatrix,
  bundled,
  error,
  loading,
}: {
  activeTab: "benchmark" | "montecarlo" | "oracle";
  onTabChange: (t: "benchmark" | "montecarlo" | "oracle") => void;
  benchmark: BenchmarkJson | null;
  montecarlo: MonteCarloRow[] | null;
  oracleMatrix: OracleMatrixRow[] | null;
  bundled: boolean;
  error: ApiError | Error | null;
  loading: boolean;
}) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold tracking-tight">
          Empirical Evidence (Benchmark, Monte Carlo &amp; QuantLib Oracle)
        </h1>
        <p className="text-xs text-muted mt-0.5">
          {bundled ? "Evidence artifacts (bundled, not live)." : "Saved evidence from the API server’s results directory."}
        </p>
      </div>
      <EvidenceTabs
        activeTab={activeTab}
        onTabChange={onTabChange}
        benchmark={benchmark}
        montecarlo={montecarlo}
        oracleMatrix={oracleMatrix}
        error={error}
        loading={loading}
      />
    </div>
  );
}
