import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { StatusChip } from "@/components/StatusChip";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/StateViews";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CHART_AXIS_TICK,
  CHART_TOOLTIP_STYLE,
  ChartCard,
  DataTable,
  Input,
  Num,
  Progress,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { formatSci } from "@/lib/format";
import type { ApiError, BridgeRow, ElasticityReport } from "@/types/bondforge";

export function IdentificationBanner({
  assumption,
  warnings,
  dataSource,
}: {
  assumption: string;
  warnings: string[];
  dataSource: string;
}) {
  return (
    <Alert variant="warn">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" style={{ color: "var(--warn)" }} />
          <div>
            <AlertTitle>Identification Assumption &amp; Association Caveat (unremovable)</AlertTitle>
            <AlertDescription className="text-text">{assumption}</AlertDescription>
            {warnings.length > 0 && (
              <ul className="text-[11px] font-mono text-muted list-disc pl-4 mt-1.5 space-y-0.5">
                {warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
        <Badge variant="warn" className="shrink-0">source={dataSource}</Badge>
      </div>
    </Alert>
  );
}

export function ElasticityCard({ report }: { report: ElasticityReport }) {
  const excludedEntries = Object.entries(report.n_excluded);
  const lo = Math.min(report.ci_95[0], -2.5);
  const hi = Math.max(report.ci_95[1], 0.5);
  const span = hi - lo || 1;
  const zeroPct = ((0 - lo) / span) * 100;
  const ciLeftPct = ((report.ci_95[0] - lo) / span) * 100;
  const ciRightPct = ((report.ci_95[1] - lo) / span) * 100;
  const betaPct = ((report.elasticity - lo) / span) * 100;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
      <Card className="lg:col-span-2">
        <CardHeader className="py-2.5 flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <div>
            <CardTitle>OLS Fixed-Effects Regression (HC3 Robust SE)</CardTitle>
            <div className="text-[11px] font-mono text-muted mt-1">{report.model}</div>
          </div>
          <Badge variant="accent">price_basis: {report.price_basis}</Badge>
        </CardHeader>
        <CardContent className="p-3 space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
            <div>
              <div className="text-muted">Elasticity (β)</div>
              <div className="font-mono font-semibold text-base text-accent">{report.elasticity.toFixed(4)}</div>
            </div>
            <div>
              <div className="text-muted">HC3 Std. Error</div>
              <div className="font-mono font-semibold text-base">{report.standard_error_hc3.toFixed(4)}</div>
            </div>
            <div>
              <div className="text-muted">95% CI</div>
              <div className="font-mono font-medium mt-0.5">
                [{report.ci_95[0].toFixed(3)}, {report.ci_95[1].toFixed(3)}]
              </div>
            </div>
            <div>
              <div className="text-muted">t-stat</div>
              <div className="font-mono font-medium">
                {report.t_stat !== null ? report.t_stat.toFixed(4) : report.t_stat_reason ?? "n/a"}
              </div>
            </div>
            <div>
              <div className="text-muted">n_used / df / bonds</div>
              <div className="font-mono font-medium">
                {report.n_used} / {report.df} / {report.n_bonds}
              </div>
            </div>
            <div>
              <div className="text-muted">κ / max leverage h_ii</div>
              <div className="font-mono font-medium">
                {report.condition_number.toFixed(1)} / {report.max_leverage.toFixed(4)}
              </div>
            </div>
          </div>

          <div className="space-y-1 pt-2 border-t">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-muted">Within/Total R²</span>
              <span className="font-mono font-semibold">{report.r_squared.toFixed(4)}</span>
            </div>
            <Progress value={report.r_squared * 100} color="var(--accent)" />
          </div>

          <div className="text-[11px] text-muted pt-1 border-t flex flex-wrap gap-2 items-center">
            <span className="font-medium">Exclusions:</span>
            {excludedEntries.length === 0 ? (
              <Badge variant="ok">0 rows excluded</Badge>
            ) : (
              excludedEntries.map(([reason, count]) => (
                <Badge key={reason} variant="warn">{reason}: {count}</Badge>
              ))
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="py-2.5">
          <CardTitle>95% HC3 Confidence Interval vs Zero</CardTitle>
        </CardHeader>
        <CardContent className="p-3 space-y-3">
          <div className="text-[11px] text-muted">
            Point estimate β with 95% confidence interval relative to null (β = 0).
          </div>
          <div className="relative h-14 rounded border bg-[var(--surface-alt)] px-2 flex items-center">
            <div className="absolute top-1 bottom-1 w-px" style={{ left: `${zeroPct}%`, backgroundColor: "var(--muted)" }} />
            <span className="absolute top-0.5 text-[10px] font-mono text-muted -translate-x-1/2" style={{ left: `${zeroPct}%` }}>
              0
            </span>
            <div
              className="absolute h-2 rounded"
              style={{
                left: `${ciLeftPct}%`,
                width: `${Math.max(2, ciRightPct - ciLeftPct)}%`,
                backgroundColor: "var(--accent-tint)",
                border: "1px solid var(--accent)",
              }}
            />
            <div className="absolute h-3.5 w-3.5 rounded-full -translate-x-1/2" style={{ left: `${betaPct}%`, backgroundColor: "var(--accent)" }} />
          </div>
          <div className="flex justify-between font-mono text-[11px] text-muted">
            <span>CI low: {report.ci_95[0].toFixed(3)}</span>
            <span className="text-text font-semibold">β={report.elasticity.toFixed(3)}</span>
            <span>CI high: {report.ci_95[1].toFixed(3)}</span>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

export function DemandScenarioTable({
  scenarios,
  finiteShocks,
}: {
  scenarios: ElasticityReport["scenario_results"];
  finiteShocks: ElasticityReport["finite_curve_shocks"];
}) {
  const shockChartData = useMemo(() => {
    const byBond = new Map<string, Record<string, number | string>>();
    for (const row of finiteShocks) {
      const rec = byBond.get(row.bond_id) ?? { bond_id: row.bond_id };
      rec[`s_${row.curve_shock_bp}`] = row.demand_change_pct;
      byBond.set(row.bond_id, rec);
    }
    return Array.from(byBond.values());
  }, [finiteShocks]);

  return (
    <Card>
      <CardContent className="p-3">
        <Tabs defaultValue="quote">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <span className="text-xs font-semibold">Demand Scenarios (Clean Price Basis)</span>
            <TabsList>
              <TabsTrigger value="quote">Quote Shocks (-2% to +2%)</TabsTrigger>
              <TabsTrigger value="curve">Finite Curve Shocks (-100 to +100 bp)</TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="quote">
            <DataTable
              rows={scenarios}
              rowKey={(s, idx) => `${s.bond_id}-${s.price_change_pct}-${idx}`}
              columns={[
                { key: "bond_id", header: "Bond ID", render: (s) => <span className="font-mono font-medium">{s.bond_id}</span> },
                { key: "price_change_pct", header: "Clean Price Δ%", align: "right", render: (s) => <Num value={s.price_change_pct} kind="pct" digits={1} /> },
                { key: "new_price_per_100", header: "New Clean (per 100)", align: "right", render: (s) => <Num value={s.new_price_per_100} digits={4} /> },
                { key: "demand_ratio", header: "Demand Ratio", align: "right", render: (s) => `${s.demand_ratio.toFixed(4)}×` },
                { key: "demand_change_pct", header: "Demand Δ%", align: "right", render: (s) => <Num value={s.demand_change_pct} kind="pct" digits={3} className="font-medium" /> },
                {
                  key: "warning",
                  header: "Extrapolation",
                  render: (s) =>
                    s.warning ? <Badge variant="warn">{s.warning}</Badge> : <span className="text-muted">in sample range</span>,
                },
              ]}
            />
          </TabsContent>

          <TabsContent value="curve" className="space-y-3">
            {shockChartData.length > 0 && (
              <ChartCard title="Finite Curve Shock Response (-100 bp vs +100 bp)" heightClass="h-44">
                <BarChart data={shockChartData} margin={{ top: 6, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="bond_id" tick={CHART_AXIS_TICK} />
                  <YAxis tick={CHART_AXIS_TICK} tickFormatter={(v: number) => `${v.toFixed(1)}%`} />
                  <ReferenceLine y={0} stroke="var(--border)" />
                  <RTooltip
                    cursor={{ fill: "var(--accent-tint)" }}
                    contentStyle={CHART_TOOLTIP_STYLE}
                    formatter={(val: unknown, name: string) => [
                      `${Number(val).toFixed(3)}%`,
                      `${name.replace("s_", "")} bp shock`,
                    ]}
                  />
                  <Bar dataKey="s_-100" fill="var(--muted)" isAnimationActive={false} />
                  <Bar dataKey="s_100" fill="var(--accent)" isAnimationActive={false} />
                </BarChart>
              </ChartCard>
            )}

            <DataTable
              rows={finiteShocks}
              rowKey={(s, idx) => `${s.bond_id}-${s.curve_shock_bp}-${idx}`}
              columns={[
                { key: "bond_id", header: "Bond ID", render: (s) => <span className="font-mono font-medium">{s.bond_id}</span> },
                { key: "curve_shock_bp", header: "Curve Shock (bp)", align: "right", render: (s) => <Num value={s.curve_shock_bp} kind="bp" /> },
                { key: "clean_price_per_100", header: "Clean Price (per 100)", align: "right", render: (s) => <Num value={s.clean_price_per_100} digits={4} /> },
                { key: "demand_ratio", header: "Demand Ratio", align: "right", render: (s) => `${s.demand_ratio.toFixed(4)}×` },
                { key: "demand_change_pct", header: "Demand Δ%", align: "right", render: (s) => <Num value={s.demand_change_pct} kind="pct" digits={3} className="font-medium" /> },
                {
                  key: "warning",
                  header: "Warning",
                  render: (s) =>
                    s.warning ? <Badge variant="warn">{s.warning}</Badge> : <span className="text-muted">in sample range</span>,
                },
              ]}
            />
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
}

export function RateBridgeTable({
  rateBridge,
  yieldBridge,
}: {
  rateBridge: BridgeRow[];
  yieldBridge: (BridgeRow & { ytm: number })[];
}) {
  return (
    <Card>
      <CardContent className="p-3">
        <Tabs defaultValue="curve">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <span className="text-xs font-semibold">Rate-to-Demand Linear Bridge (+1 bp)</span>
            <TabsList>
              <TabsTrigger value="curve">Curve Rate Bridge</TabsTrigger>
              <TabsTrigger value="yield">YTM Bridge</TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="curve">
            <DataTable
              rows={rateBridge}
              rowKey={(b) => b.bond_id}
              columns={[
                { key: "bond_id", header: "Bond ID", render: (b) => <span className="font-mono font-medium">{b.bond_id}</span> },
                { key: "shock", header: "Shock", render: (b) => <span className="font-mono">{b.shock}</span> },
                {
                  key: "clean_price_per_100",
                  header: "Clean (per 100)",
                  align: "right",
                  render: (b) => (b.clean_price_per_100 !== undefined ? b.clean_price_per_100.toFixed(4) : "n/a"),
                },
                { key: "duration_used", header: "D_curve (years)", align: "right", render: (b) => `${b.duration_used.toFixed(4)} y` },
                { key: "d_ln_q_d_rate", header: "d ln Q / dr", align: "right", render: (b) => b.d_ln_q_d_rate.toFixed(4) },
                { key: "demand_change_pct_linear", header: "Demand Δ% (+1 bp)", align: "right", render: (b) => <Num value={b.demand_change_pct_linear} kind="pct" digits={5} className="font-medium" /> },
              ]}
            />
          </TabsContent>

          <TabsContent value="yield">
            <DataTable
              rows={yieldBridge}
              rowKey={(b) => b.bond_id}
              columns={[
                { key: "bond_id", header: "Bond ID", render: (b) => <span className="font-mono font-medium">{b.bond_id}</span> },
                { key: "shock", header: "Shock", render: (b) => <span className="font-mono">{b.shock}</span> },
                { key: "ytm", header: "YTM (ann.)", align: "right", render: (b) => `${(b.ytm * 100).toFixed(4)}%` },
                { key: "duration_used", header: "Mod. Dur (years)", align: "right", render: (b) => `${b.duration_used.toFixed(4)} y` },
                { key: "d_ln_q_d_rate", header: "d ln Q / dy", align: "right", render: (b) => b.d_ln_q_d_rate.toFixed(4) },
                { key: "demand_change_pct_linear", header: "Demand Δ% (+1 bp)", align: "right", render: (b) => <Num value={b.demand_change_pct_linear} kind="pct" digits={5} className="font-medium" /> },
              ]}
            />
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
}

export function UnavailableList({
  items,
}: {
  items: ElasticityReport["bridge_unavailable"];
}) {
  return (
    <Card>
      <CardHeader className="py-2 flex-row items-center justify-between space-y-0">
        <CardTitle>Unavailable Bridges ({items.length})</CardTitle>
        <span className="text-[11px] font-mono text-muted">
          min price var guard: {formatSci(1e-12)}
        </span>
      </CardHeader>
      <CardContent className="p-3">
        {items.length === 0 ? (
          <Alert>
            <AlertDescription className="mt-0 font-mono text-[11px]">
              All bonds in demand sample have valid curve and yield bridges.
            </AlertDescription>
          </Alert>
        ) : (
          <DataTable
            rows={items}
            rowKey={(item, idx) => `${item.bond_id}-${idx}`}
            columns={[
              { key: "bond_id", header: "Bond ID", render: (i) => <span className="font-mono font-medium">{i.bond_id}</span> },
              { key: "bridge", header: "Bridge", render: (i) => <span className="font-mono">{i.bridge}</span> },
              { key: "status", header: "Status", render: () => <StatusChip status="UNAVAILABLE" /> },
              { key: "reason", header: "Reason" },
            ]}
          />
        )}
      </CardContent>
    </Card>
  );
}

export function ElasticityScreen({
  report,
  loading,
  error,
  hasDemand,
  onRunElasticity,
}: {
  report: ElasticityReport | null;
  loading?: boolean;
  error?: ApiError | Error | null;
  hasDemand: boolean;
  onRunElasticity?: (controls: string[]) => void;
}) {
  const [controlsInput, setControlsInput] = useState("market_rate, liquidity_score");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold tracking-tight">
            Demand Elasticity &amp; Rate Bridge
          </h1>
          <p className="text-xs text-muted mt-0.5">
            Log-log fixed-effects OLS on clean price per 100 with HC3 robust standard errors and rate-to-demand bridges.
          </p>
        </div>
        {onRunElasticity && hasDemand && (
          <div className="flex items-center gap-2">
            <Input
              value={controlsInput}
              onChange={(e) => setControlsInput(e.target.value)}
              placeholder="controls (comma separated)"
              className="w-56 font-mono"
            />
            <Button
              variant="primary"
              size="sm"
              disabled={loading}
              onClick={() =>
                onRunElasticity(
                  controlsInput
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean)
                )
              }
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>{loading ? "Fitting..." : "Re-fit OLS"}</span>
            </Button>
          </div>
        )}
      </div>

      {error && <ErrorState error={error} />}

      {loading && !report && <LoadingSkeleton rows={5} />}

      {!loading && !report && !error && (
        <EmptyState
          title="No demand CSV loaded"
          description="Load sample data or upload demand.csv in Inputs to run the elasticity regression."
        />
      )}

      {report && (
        <>
          <IdentificationBanner
            assumption={report.identification_assumption}
            warnings={report.warnings}
            dataSource={report.data_source}
          />
          <ElasticityCard report={report} />
          <DemandScenarioTable
            scenarios={report.scenario_results}
            finiteShocks={report.finite_curve_shocks}
          />
          <RateBridgeTable
            rateBridge={report.rate_bridge}
            yieldBridge={report.yield_bridge}
          />
          <UnavailableList items={report.bridge_unavailable} />
        </>
      )}
    </div>
  );
}
