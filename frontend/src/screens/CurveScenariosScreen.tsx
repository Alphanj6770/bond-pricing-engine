import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Info } from "lucide-react";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CHART_AXIS_TICK,
  CHART_TOOLTIP_STYLE,
  DataTable,
  Num,
  RadixSelect,
  Switch,
  Tabs,
  TabsList,
  TabsTrigger,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import { ShiftSlider } from "@/components/ShiftSlider";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/StateViews";
import { formatDecimalString, formatRatePct, formatSmallPct } from "@/lib/format";
import type {
  ApiError,
  CurveSummary,
  PricedRow,
  PriceResponseRow,
  RiskRow,
  ScenarioRow,
} from "@/types/bondforge";

export function CurveChart({
  curve,
  compareCurve,
  shiftBp,
  mode,
}: {
  curve: CurveSummary;
  compareCurve?: CurveSummary | null;
  shiftBp: number;
  mode: "df" | "zero";
}) {
  const delta = shiftBp / 10000;
  const chartData = useMemo(() => {
    const nodeDays = new Set(curve.nodes.map((n) => n.days));
    const basePts = curve.sampled.map((pt) => ({
      years: Number(pt.years.toFixed(3)),
      date: pt.date,
      base: mode === "df" ? pt.df : pt.zero_rate * 100,
      shifted: mode === "df" ? pt.df * Math.exp(-delta * pt.years) : (pt.zero_rate + delta) * 100,
      nodeVal: nodeDays.has(pt.days) ? (mode === "df" ? pt.df : pt.zero_rate * 100) : null,
      compare: null as number | null,
    }));

    if (compareCurve && compareCurve.curve_id !== curve.curve_id) {
      const maxY = compareCurve.nodes[compareCurve.nodes.length - 1]?.years ?? 0;
      for (const row of basePts) {
        if (row.years <= maxY) {
          const nearest = compareCurve.sampled.reduce((best, p) =>
            Math.abs(p.years - row.years) < Math.abs(best.years - row.years) ? p : best
          );
          row.compare = mode === "df" ? nearest.df : nearest.zero_rate * 100;
        }
      }
    }
    return basePts;
  }, [curve, compareCurve, delta, mode]);

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={chartData} margin={{ top: 10, right: 16, left: 8, bottom: 8 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
          <XAxis
            dataKey="years"
            type="number"
            domain={["dataMin", "dataMax"]}
            tick={CHART_AXIS_TICK}
            tickFormatter={(v) => `${v}y`}
          />
          <YAxis
            tick={CHART_AXIS_TICK}
            domain={["auto", "auto"]}
            tickFormatter={(v: number) => (mode === "df" ? v.toFixed(2) : `${v.toFixed(1)}%`)}
          />
          <RTooltip
            contentStyle={CHART_TOOLTIP_STYLE}
            formatter={(value: unknown, name: string) => {
              const num = Number(value);
              const label =
                name === "base"
                  ? `${curve.curve_id} (0 bp)`
                  : name === "shifted"
                    ? `${curve.curve_id} (${shiftBp >= 0 ? `+${shiftBp}` : shiftBp} bp)`
                    : name === "compare"
                      ? `${compareCurve?.curve_id ?? "Compare"} (0 bp)`
                      : "Snapshot node";
              return [mode === "df" ? num.toFixed(4) : `${num.toFixed(2)}%`, label];
            }}
            labelFormatter={(v) => `t = ${v} years (ACT/365F)`}
          />
          <Line type="monotone" dataKey="base" stroke="var(--muted)" strokeWidth={1.5} dot={false} isAnimationActive={false} />
          <Line
            type="monotone"
            dataKey={shiftBp !== 0 ? "shifted" : "base"}
            stroke="var(--accent)"
            strokeWidth={2}
            dot={false}
            isAnimationActive={false}
          />
          {compareCurve && (
            <Line
              type="monotone"
              dataKey="compare"
              stroke="var(--ok)"
              strokeWidth={1.5}
              strokeDasharray="4 3"
              dot={false}
              isAnimationActive={false}
            />
          )}
          <Scatter dataKey="nodeVal" fill="var(--accent)" isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ScenarioTable({
  scenarios,
  currency,
}: {
  scenarios: ScenarioRow[];
  currency: string;
}) {
  return (
    <DataTable
      rows={scenarios}
      rowKey={(s) => s.shift_bp}
      rowStyle={(s) => (s.shift_bp === 0 ? { backgroundColor: "var(--accent-tint)" } : undefined)}
      columns={[
        { key: "shift_bp", header: "Shift (bp)", align: "right", render: (s) => <Num value={s.shift_bp} kind="bp" /> },
        { key: "dirty", header: `Dirty (${currency})`, align: "right", render: (s) => <Num value={s.dirty} digits={2} /> },
        { key: "actual_pct_change", header: "Actual Δ%", align: "right", render: (s) => <Num value={s.actual_pct_change} kind="pct" digits={2} /> },
        { key: "taylor_pct_change", header: "Taylor Δ%", align: "right", render: (s) => <Num value={s.taylor_pct_change} kind="pct" digits={2} className="text-muted" /> },
        { key: "taylor_error_pct", header: "Taylor Error (%)", align: "right", render: (s) => (
            <span className="font-mono tabular-nums" title={`${s.taylor_error_pct}%`}>
              {formatSmallPct(s.taylor_error_pct)}
            </span>
          ), },
      ]}
    />
  );
}

export function TaylorErrorChart({ scenarios }: { scenarios: ScenarioRow[] }) {
  const data = useMemo(
    () =>
      scenarios.map((s) => ({
        shift_bp: s.shift_bp,
        actual: s.actual_pct_change,
        taylor: s.taylor_pct_change,
        error: s.taylor_error_pct,
      })),
    [scenarios]
  );

  return (
    <div className="space-y-3">
      <div className="h-44 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, left: 8, bottom: 4 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis dataKey="shift_bp" tick={CHART_AXIS_TICK} tickFormatter={(v) => `${v > 0 ? `+${v}` : v}`} />
            <YAxis tick={CHART_AXIS_TICK} tickFormatter={(v: number) => `${v.toFixed(1)}%`} />
            <ReferenceLine y={0} stroke="var(--border)" />
            <RTooltip
              contentStyle={CHART_TOOLTIP_STYLE}
              formatter={(val: unknown, name: string) => [
                `${Number(val).toFixed(2)}%`,
                name === "actual" ? "Actual Δ%" : "Taylor (D+C) Δ%",
              ]}
              labelFormatter={(v) => `Parallel shift: ${v} bp`}
            />
            <Line type="monotone" dataKey="actual" stroke="var(--accent)" strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false} />
            <Line type="monotone" dataKey="taylor" stroke="var(--muted)" strokeWidth={1.5} strokeDasharray="4 4" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div className="h-32 w-full">
        <div className="text-[11px] font-medium text-muted mb-1">
          Taylor Approximation Residual (Taylor − Actual %)
        </div>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 4, right: 16, left: 8, bottom: 4 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="shift_bp" tick={CHART_AXIS_TICK} tickFormatter={(v) => `${v > 0 ? `+${v}` : v}`} />
            <YAxis tick={CHART_AXIS_TICK} tickFormatter={(v: number) => `${v.toFixed(2)}%`} />
            <ReferenceLine y={0} stroke="var(--border)" />
            <RTooltip
              cursor={{ fill: "var(--accent-tint)" }}
              contentStyle={CHART_TOOLTIP_STYLE}
              formatter={(val: unknown) => [formatSmallPct(Number(val)), "Taylor Error"]}
              labelFormatter={(v) => `Shift: ${v} bp`}
            />
            <Bar dataKey="error" fill="var(--accent)" isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function CurveScenariosScreen({
  curves,
  priceRows,
  riskRows,
  scenarios,
  shiftBp,
  onShiftBpChange,
  loading,
  error,
}: {
  curves: CurveSummary[];
  priceRows: PriceResponseRow[];
  riskRows: RiskRow[];
  scenarios: ScenarioRow[];
  shiftBp: number;
  onShiftBpChange?: (bp: number) => void;
  loading?: boolean;
  error?: ApiError | Error | null;
}) {
  const [selectedCurveId, setSelectedCurveId] = useState<string>(curves[0]?.curve_id ?? "");
  const [overlayOtherCurve, setOverlayOtherCurve] = useState(true);
  const [chartMode, setChartMode] = useState<"df" | "zero">("zero");

  const okBonds = useMemo(
    () => priceRows.filter((r): r is PricedRow => r.status === "OK"),
    [priceRows]
  );
  const [selectedBondId, setSelectedBondId] = useState<string>(okBonds[0]?.bond_id ?? "");

  const activeCurve = curves.find((c) => c.curve_id === selectedCurveId) ?? curves[0];
  const compareCurve = useMemo(
    () =>
      overlayOtherCurve
        ? curves.find((c) => c.curve_id !== activeCurve?.curve_id) ?? null
        : null,
    [curves, activeCurve, overlayOtherCurve]
  );
  const activeBond = okBonds.find((b) => b.bond_id === selectedBondId) ?? okBonds[0];
  const activeRisk = riskRows.find((r) => r.bond_id === (activeBond?.bond_id ?? ""));
  const bondScenarios = useMemo(
    () => scenarios.filter((s) => s.bond_id === (activeBond?.bond_id ?? "")),
    [scenarios, activeBond]
  );

  if (loading && curves.length === 0) return <LoadingSkeleton rows={5} />;

  if (curves.length === 0) {
    if (error) return <ErrorState error={error} />;
    return (
      <EmptyState
        title="No discount curves loaded"
        description="Load sample data or upload market.json to inspect curves and scenarios."
      />
    );
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold tracking-tight">
          Curve &amp; Parallel-Shift Scenarios
        </h1>
        <p className="text-xs text-muted mt-0.5">
          Log-linear discount factors (ACT/365F, no extrapolation), live batch repricing slider, and Taylor duration/convexity diagnostics.
        </p>
      </div>

      {error && <ErrorState error={error} />}

      {onShiftBpChange && (
        <Card>
          <CardContent className="p-3">
            <ShiftSlider value={shiftBp} onChange={onShiftBpChange} />
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="py-2.5 flex-row flex-wrap items-center justify-between gap-3 space-y-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <CardTitle>Discount Curve</CardTitle>
            <RadixSelect
              value={activeCurve.curve_id}
              onValueChange={setSelectedCurveId}
              options={curves.map((c) => ({
                value: c.curve_id,
                label: `${c.curve_id} (${c.currency})`,
              }))}
            />
            <Badge variant="secondary">{activeCurve.quote_type}</Badge>
            <Badge variant="secondary">val={activeCurve.valuation_date}</Badge>
            <Badge variant="secondary">max={activeCurve.last_date}</Badge>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {curves.length > 1 && (
              <label className="flex items-center gap-1.5 text-xs text-muted cursor-pointer">
                <Switch checked={overlayOtherCurve} onCheckedChange={setOverlayOtherCurve} />
                <span>
                  Overlay {curves.find((c) => c.curve_id !== activeCurve.curve_id)?.curve_id}
                </span>
              </label>
            )}
            <Tabs value={chartMode} onValueChange={(v) => setChartMode(v as "df" | "zero")}>
              <TabsList>
                <TabsTrigger value="zero">Zero Rate (% p.a.)</TabsTrigger>
                <TabsTrigger value="df">Discount Factor D_v(t)</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
        </CardHeader>
        <CardContent className="p-3 space-y-3">
          <CurveChart curve={activeCurve} compareCurve={compareCurve} shiftBp={shiftBp} mode={chartMode} />
          <DataTable
            rows={activeCurve.nodes}
            rowKey={(n) => n.date}
            columns={[
              { key: "date", header: "Node Date", render: (n) => <span className="font-mono">{n.date}</span> },
              { key: "days", header: "Days", align: "right", render: (n) => `${n.days} d` },
              { key: "years", header: "Years (ACT/365F)", align: "right", render: (n) => `${n.years.toFixed(2)} y` },
              { key: "quote_raw", header: "Raw Quote", align: "right", render: (n) => <span className="text-muted">{n.quote_raw ?? "n/a"}</span> },
              { key: "df", header: "Base DF", align: "right", render: (n) => n.df.toFixed(6) },
              { key: "zero_rate", header: "Base Zero Rate", align: "right", render: (n) => formatRatePct(n.zero_rate, 3) },
            ]}
          />
        </CardContent>
      </Card>

      {activeBond && (
        <Card>
          <CardHeader className="py-2.5 flex-row flex-wrap items-center justify-between gap-3 space-y-0">
            <div className="flex items-center gap-3">
              <CardTitle>Bond Risk &amp; Scenario Grid</CardTitle>
              <RadixSelect
                value={activeBond.bond_id}
                onValueChange={setSelectedBondId}
                options={okBonds.map((b) => ({
                  value: b.bond_id,
                  label: `${b.bond_id} (${b.curve_id})`,
                }))}
              />
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
              <Badge variant="accent">
                dirty ({shiftBp >= 0 ? `+${shiftBp}` : shiftBp} bp):{" "}
                {formatDecimalString(
                  activeBond.dirty_amount,
                  2,
                  activeBond.engine === "decimal50_reference"
                )}{" "}
                {activeBond.currency}
              </Badge>
              {activeRisk && (
                <>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Badge variant="secondary" className="cursor-help">
                        D_curve: {activeRisk.curve_duration_years.toFixed(2)} y
                        <Info className="h-3 w-3" />
                      </Badge>
                    </TooltipTrigger>
                    <TooltipContent>
                      sum(tau_i * PV_i) / P on continuous zero-rate parallel shifts
                    </TooltipContent>
                  </Tooltip>
                  <Badge variant="secondary">C_curve: {activeRisk.curve_convexity.toFixed(2)}</Badge>
                  <Badge variant="secondary">
                    DV01: {formatDecimalString(activeRisk.curve_dv01_amount, 2)} {activeBond.currency}/bp
                  </Badge>
                </>
              )}
            </div>
          </CardHeader>
          <CardContent className="p-3 space-y-3">
            {bondScenarios.length > 0 ? (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <ScenarioTable scenarios={bondScenarios} currency={activeBond.currency} />
                <TaylorErrorChart scenarios={bondScenarios} />
              </div>
            ) : (
              <div className="text-xs text-muted">No scenario rows available for {activeBond.bond_id}.</div>
            )}

            <div className="border rounded">
              <Accordion type="single" collapsible>
                <AccordionItem value="math">
                  <AccordionTrigger>Curve &amp; Taylor Approximation Conventions</AccordionTrigger>
                  <AccordionContent className="space-y-1 font-mono text-[11px] text-muted">
                    <div>1. Interpolation: linear in log(D_v(d)) between snapshot nodes (ACT/365F). Extrapolation raises CurveDomainError.</div>
                    <div>2. Parallel shift δ: P(δ) = sum_i PV_i × exp(-δ × τ_i), where τ_i = (d_i - settlement) / 365.</div>
                    <div>3. Taylor estimate: dP/P ≈ -D_curve × δ + ½ × C_curve × δ².</div>
                  </AccordionContent>
                </AccordionItem>
              </Accordion>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
