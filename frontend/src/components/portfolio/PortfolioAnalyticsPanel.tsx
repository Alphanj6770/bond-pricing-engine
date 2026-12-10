import { useMemo } from "react";
import {
  CartesianGrid,
  Scatter,
  ScatterChart,
  Tooltip as RTooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { AlertOctagon, Info } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CHART_AXIS_TICK,
  CHART_TOOLTIP_STYLE,
  ChartCard,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import type { FailedRow, PricedRow, PriceResponseRow, RiskRow } from "@/types/bondforge";

const SERIES_COLORS = ["var(--accent)", "var(--ok)", "var(--warn)"];

export function PortfolioAnalyticsPanel({
  rows,
  riskByBond,
  errorGroups,
  rejectedCount,
}: {
  rows: PriceResponseRow[];
  riskByBond: Map<string, RiskRow>;
  errorGroups: Map<string, FailedRow[]>;
  rejectedCount: number;
}) {
  const {
    statusFilter,
    setStatusFilter,
    setSearchQuery,
    setSelectedBondId,
  } = useWorkbenchStore();

  const seriesByCurve = useMemo(() => {
    const map = new Map<
      string,
      { bond_id: string; curve_id: string; duration: number; ytm_pct: number; clean: number }[]
    >();
    for (const r of rows) {
      if (r.status !== "OK") continue;
      const rk = riskByBond.get((r as PricedRow).bond_id);
      if (!rk || rk.ytm === null) continue;
      const list = map.get(r.curve_id) ?? [];
      list.push({
        bond_id: r.bond_id,
        curve_id: r.curve_id,
        duration: rk.curve_duration_years,
        ytm_pct: rk.ytm * 100,
        clean: Number(r.clean_price_per_100),
      });
      map.set(r.curve_id, list);
    }
    return Array.from(map.entries());
  }, [rows, riskByBond]);

  return (
    <div className="space-y-3">
      {seriesByCurve.length > 0 && (
        <ChartCard
          title="YTM vs Curve Duration"
          heightClass="h-56"
          headerRight={
            <Tooltip>
              <TooltipTrigger asChild>
                <Info className="h-3.5 w-3.5 text-muted cursor-help" />
              </TooltipTrigger>
              <TooltipContent>
                One series per curve_id. Click any point to open that bond&apos;s hand-trace.
              </TooltipContent>
            </Tooltip>
          }
          footer={
            <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono">
              {seriesByCurve.map(([curveId], idx) => (
                <span key={curveId} className="inline-flex items-center gap-1">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: SERIES_COLORS[idx % SERIES_COLORS.length] }}
                  />
                  {curveId}
                </span>
              ))}
            </div>
          }
        >
          <ScatterChart margin={{ top: 8, right: 12, left: -4, bottom: 4 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis type="number" dataKey="duration" name="Duration" unit="y" tick={CHART_AXIS_TICK} />
            <YAxis
              type="number"
              dataKey="ytm_pct"
              name="YTM"
              unit="%"
              domain={["auto", "auto"]}
              tick={CHART_AXIS_TICK}
              tickFormatter={(v: number) => `${v.toFixed(1)}%`}
            />
            <ZAxis dataKey="clean" range={[60, 60]} />
            <RTooltip
              cursor={{ strokeDasharray: "3 3", stroke: "var(--accent)" }}
              contentStyle={CHART_TOOLTIP_STYLE}
              formatter={(val: unknown, name: string) => [
                name === "YTM" ? `${Number(val).toFixed(4)}%` : `${Number(val).toFixed(3)} y`,
                name,
              ]}
              labelFormatter={(_l, payload) =>
                payload?.[0]?.payload?.bond_id
                  ? `${payload[0].payload.bond_id} (${payload[0].payload.curve_id})`
                  : ""
              }
            />
            {seriesByCurve.map(([curveId, pts], idx) => (
              <Scatter
                key={curveId}
                name={curveId}
                data={pts}
                fill={SERIES_COLORS[idx % SERIES_COLORS.length]}
                className="cursor-pointer"
                isAnimationActive={false}
                onClick={(pt) => {
                  const bid = pt?.bond_id;
                  if (typeof bid === "string") setSelectedBondId(bid);
                }}
              />
            ))}
          </ScatterChart>
        </ChartCard>
      )}

      <Card>
        <CardHeader className="py-2 flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-1.5">
            <AlertOctagon className="h-3.5 w-3.5 text-bad" />
            <span>Rejected Bonds ({rejectedCount})</span>
          </CardTitle>
          {statusFilter !== "ALL" && (
            <Button
              size="sm"
              variant="ghost"
              className="h-6 px-2 text-[11px]"
              onClick={() => {
                setStatusFilter("ALL");
                setSearchQuery("");
              }}
            >
              Clear filter
            </Button>
          )}
        </CardHeader>
        <CardContent className="p-3">
          {errorGroups.size === 0 ? (
            <div className="text-xs font-mono text-muted">0 rejected bonds in portfolio.</div>
          ) : (
            <div className="space-y-2">
              {Array.from(errorGroups.entries()).map(([etype, list]) => (
                <div key={etype} className="rounded border p-2 space-y-1 bg-[var(--bad-tint)]/25">
                  <button
                    onClick={() => {
                      setStatusFilter("ERROR");
                      setSearchQuery(etype);
                    }}
                    className="w-full flex items-center justify-between gap-2 text-left"
                  >
                    <span className="font-mono text-[11px] font-semibold text-bad truncate">
                      {etype}
                    </span>
                    <Badge variant="bad">{list.length}</Badge>
                  </button>
                  <div className="flex flex-wrap gap-1">
                    {list.slice(0, 4).map((r, i) => (
                      <span
                        key={i}
                        className="font-mono text-[10px] px-1.5 py-0.5 rounded border bg-surface text-muted"
                      >
                        {r.bond_id ?? "(null)"}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
