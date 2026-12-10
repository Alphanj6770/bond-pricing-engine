import Decimal from "decimal.js";
import { Activity, IndianRupee, ShieldCheck } from "lucide-react";
import { Badge, MetricCard, Num, Progress } from "@/components/ui";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";

export function PortfolioMetrics({
  total,
  ok,
  err,
  matured,
  dirtyByCcy,
  dv01ByCcy,
}: {
  total: number;
  ok: number;
  err: number;
  matured: number;
  dirtyByCcy: Map<string, Decimal>;
  dv01ByCcy: Map<string, number>;
}) {
  const engine = useWorkbenchStore((s) => s.engine);
  const shiftBp = useWorkbenchStore((s) => s.shiftBp);
  const okPct = total > 0 ? (ok / total) * 100 : 0;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
      <MetricCard title="Priced Coverage" icon={<ShieldCheck className="h-4 w-4 text-ok" />}>
        <div className="flex items-baseline justify-between gap-2">
          <span className="font-mono text-xl font-semibold">
            {ok} / {total}
          </span>
          <div className="flex items-center gap-1">
            <Badge variant="ok">{ok} OK</Badge>
            {err > 0 && <Badge variant="bad">{err} ERR</Badge>}
            {matured > 0 && <Badge variant="warn">{matured} MAT</Badge>}
          </div>
        </div>
        <Progress value={okPct} color="var(--ok)" />
      </MetricCard>

      <MetricCard
        title="Sum Dirty Value"
        icon={<IndianRupee className="h-4 w-4 text-muted" />}
        tooltip="Exact sum of dirty_amount grouped by currency (Decimal-summed when reference engine is active)."
      >
        {dirtyByCcy.size === 0 ? (
          <div className="font-mono text-sm text-muted">No priced bonds</div>
        ) : (
          Array.from(dirtyByCcy.entries()).map(([ccy, sum]) => (
            <div key={ccy} className="truncate">
              <Num
                value={sum.toString()}
                kind="amount"
                currency={ccy}
                engine={engine}
                className="text-lg font-semibold text-left"
              />
            </div>
          ))
        )}
        <div className="text-[11px] font-mono text-muted">
          live at {shiftBp >= 0 ? `+${shiftBp}` : shiftBp} bp shift
        </div>
      </MetricCard>

      <MetricCard
        title="Aggregate Curve DV01"
        icon={<Activity className="h-4 w-4 text-accent" />}
        tooltip="Sum of curve_dv01_amount = (P(-1bp) - P(+1bp)) / 2 across priced bonds."
      >
        {dv01ByCcy.size === 0 ? (
          <div className="font-mono text-sm text-muted">n/a</div>
        ) : (
          Array.from(dv01ByCcy.entries()).map(([ccy, sum]) => (
            <div key={ccy}>
              <Num
                value={sum}
                kind="amount"
                currency={`${ccy}/bp`}
                className="text-lg font-semibold text-left"
              />
            </div>
          ))
        )}
        <div className="text-[11px] font-mono text-muted">continuous zero-rate bump</div>
      </MetricCard>
    </div>
  );
}
