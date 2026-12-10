import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { ChevronLeft, ChevronRight, Info } from "lucide-react";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
  Alert,
  AlertDescription,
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
  Drawer,
  Num,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import { StatusChip } from "@/components/StatusChip";
import { ErrorState, LoadingSkeleton } from "@/components/StateViews";
import { formatDecimalString, formatSci } from "@/lib/format";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import type { ApiError, ExplainResponse, ExplainStructured } from "@/types/bondforge";

export function ScheduleTable({
  periods,
  currency,
}: {
  periods: ExplainStructured["periods"];
  currency: string;
}) {
  return (
    <DataTable
      rows={periods}
      rowKey={(p) => p.period}
      rowStyle={(p) => (!p.eligible ? { opacity: 0.55 } : undefined)}
      columns={[
        { key: "period", header: "#", render: (p) => <span className="font-mono">{p.period}</span> },
        {
          key: "kind",
          header: "Kind",
          render: (p) => (
            <Badge variant={p.kind === "REGULAR" ? "secondary" : "accent"}>{p.kind}</Badge>
          ),
        },
        { key: "accrual_start", header: "Accrual Start", render: (p) => <span className="font-mono">{p.accrual_start}</span> },
        { key: "accrual_end", header: "Accrual End", render: (p) => <span className="font-mono">{p.accrual_end}</span> },
        { key: "payment_date", header: "Payment Date", render: (p) => <span className="font-mono">{p.payment_date}</span> },
        {
          key: "accrual_factor",
          header: "Factor (exact / dec)",
          align: "right",
          render: (p) => (
            <div className="whitespace-nowrap">
              <span className="font-semibold text-accent">{p.accrual_factor}</span>{" "}
              <span className="text-muted">({p.accrual_factor_decimal.toFixed(6)})</span>
              {p.icma_refs && p.icma_refs.length > 0 && (
                <div className="text-[10px] text-muted mt-0.5">
                  ICMA refs: {p.icma_refs.map(([u, v]) => `[${u}, ${v})`).join("; ")}
                </div>
              )}
            </div>
          ),
        },
        {
          key: "coupon_amount",
          header: `Coupon (${currency})`,
          align: "right",
          render: (p) => <Num value={p.coupon_amount} digits={4} />,
        },
        {
          key: "eligible",
          header: "Live",
          render: (p) => (
            <Badge variant={p.eligible ? "ok" : "secondary"}>{p.eligible ? "yes" : "paid"}</Badge>
          ),
        },
      ]}
    />
  );
}

export function AccruedDerivation({ data }: { data: ExplainStructured }) {
  return (
    <Card>
      <CardHeader className="py-2">
        <CardTitle>Accrued Interest Derivation</CardTitle>
      </CardHeader>
      <CardContent className="p-3 space-y-2">
        {data.instrument_type === "ZERO_COUPON" ? (
          <div className="text-xs font-mono text-muted">
            Zero coupon bond -&gt; accrued = 0.00 {data.currency}
          </div>
        ) : (
          <div className="space-y-1.5 text-xs font-mono">
            {data.icma_accrual_refs.length > 0 && (
              <div className="space-y-1 pl-2.5 border-l-2 border-accent">
                {data.icma_accrual_refs.map((ref, idx) => (
                  <div key={idx} className="text-[11px] text-muted">
                    reference [{ref.start}, {ref.end}): {ref.days} days / ({ref.freq} ×{" "}
                    {ref.period_days}) ={" "}
                    <span className="text-text font-semibold">{ref.fraction}</span>
                  </div>
                ))}
              </div>
            )}
            <div className="flex flex-wrap gap-4 items-center">
              {data.accrued_year_fraction && (
                <div>
                  <span className="text-muted">year fraction: </span>
                  <Badge variant="accent">{data.accrued_year_fraction}</Badge>
                  {data.accrued_year_fraction_decimal !== null && (
                    <span className="text-muted ml-1">
                      = {data.accrued_year_fraction_decimal.toFixed(10)} years
                    </span>
                  )}
                </div>
              )}
              <div>
                <span className="text-muted">accrued: </span>
                <Num value={data.accrued_amount} kind="amount" digits={6} currency={data.currency} className="font-semibold" />
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function DiscountingTable({ data }: { data: ExplainStructured }) {
  const live = data.periods.filter((p) => p.eligible);
  const pvChart = useMemo(
    () =>
      live.map((p) => {
        const total = p.coupon_amount + p.redemption_amount;
        const pv = p.pv ?? 0;
        return {
          payment_date: p.payment_date,
          coupon_pv: total > 0 ? (p.coupon_amount / total) * pv : 0,
          redemption_pv: total > 0 ? (p.redemption_amount / total) * pv : 0,
        };
      }),
    [live]
  );

  return (
    <div className="space-y-3">
      <Alert>
        <AlertDescription className="mt-0 font-mono text-[11px]">
          D_v(s) = exp({data.log_dv_s.toFixed(10)}) = {data.dv_s.toFixed(10)} · flows discounted
          from settlement: D_s(d) = D_v(d) / D_v(s)
        </AlertDescription>
      </Alert>

      {pvChart.length > 0 && (
        <ChartCard
          title={`Present Value by Payment Date (${data.currency})`}
          heightClass="h-36"
        >
          <BarChart data={pvChart} margin={{ top: 4, right: 8, left: 4, bottom: 4 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="payment_date" tick={CHART_AXIS_TICK} />
            <YAxis tick={CHART_AXIS_TICK} />
            <RTooltip
              cursor={{ fill: "var(--accent-tint)" }}
              contentStyle={CHART_TOOLTIP_STYLE}
              formatter={(val: unknown, name: string) => [
                `${formatDecimalString(Number(val), 2)} ${data.currency}`,
                name === "coupon_pv" ? "Coupon PV" : "Redemption PV",
              ]}
            />
            <Bar dataKey="coupon_pv" stackId="pv" fill="var(--muted)" isAnimationActive={false} />
            <Bar dataKey="redemption_pv" stackId="pv" fill="var(--accent)" isAnimationActive={false} />
          </BarChart>
        </ChartCard>
      )}

      <DataTable
        rows={live}
        rowKey={(p) => p.period}
        columns={[
          { key: "payment_date", header: "Payment Date", render: (p) => <span className="font-mono">{p.payment_date}</span> },
          {
            key: "flow",
            header: `Total Flow (${data.currency})`,
            align: "right",
            render: (p) => <Num value={p.coupon_amount + p.redemption_amount} digits={4} />,
          },
          {
            key: "dv_d",
            header: "D_v(d)",
            align: "right",
            render: (p) => (
              <span className="text-muted">
                {p.dv_d !== undefined
                  ? p.dv_d.toFixed(10)
                  : p.df !== undefined
                    ? (p.df * data.dv_s).toFixed(10)
                    : "n/a"}
              </span>
            ),
          },
          {
            key: "df",
            header: "D_s(d)",
            align: "right",
            render: (p) => (p.df !== undefined ? p.df.toFixed(10) : "n/a"),
          },
          {
            key: "pv",
            header: `PV (${data.currency})`,
            align: "right",
            render: (p) =>
              p.pv !== undefined ? <Num value={p.pv} digits={6} className="font-medium" /> : "n/a",
          },
        ]}
      />
    </div>
  );
}

export function ReferenceDiffBadge({ data }: { data: ExplainStructured }) {
  return (
    <Card>
      <CardHeader className="py-2 flex-row items-center justify-between space-y-0">
        <CardTitle>Price Summary &amp; Decimal(50) Reference Parity</CardTitle>
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge variant="ok" className="cursor-help">
              |float64 - Decimal(50)| = {formatSci(data.float_vs_ref_dirty_diff)} /100
              <Info className="h-3 w-3" />
            </Badge>
          </TooltipTrigger>
          <TooltipContent>
            Parity tolerance: 1e-9 + 1e-10 * |ref|. Computed against 50-digit Decimal arithmetic.
          </TooltipContent>
        </Tooltip>
      </CardHeader>
      <CardContent className="p-3 space-y-2.5">
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
          <div>
            <div className="text-muted">Dirty ({data.currency})</div>
            <Num value={data.dirty_amount} digits={6} className="font-semibold mt-0.5 text-left" />
          </div>
          <div>
            <div className="text-muted">Clean ({data.currency})</div>
            <Num value={data.clean_amount} digits={6} className="font-semibold mt-0.5 text-left" />
          </div>
          <div>
            <div className="text-muted">Dirty (per 100)</div>
            <div className="font-mono font-semibold mt-0.5">{data.dirty_per_100.toFixed(10)}</div>
          </div>
          <div>
            <div className="text-muted">Clean (per 100)</div>
            <div className="font-mono font-semibold mt-0.5">{data.clean_per_100.toFixed(10)}</div>
          </div>
        </div>
        <div className="text-[11px] font-mono text-muted pt-2 border-t break-all">
          Decimal(50) reference dirty per 100:{" "}
          <span className="text-text">{data.ref_dirty_per_100}</span>
        </div>
      </CardContent>
    </Card>
  );
}

export function BondInspector({
  open,
  onOpenChange,
  explain,
  okBondIds,
  onSelectBond,
  loading,
  error,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  explain: ExplainResponse | null;
  okBondIds: string[];
  onSelectBond: (bondId: string) => void;
  loading?: boolean;
  error?: ApiError | Error | null;
}) {
  const [tab, setTab] = useState("structured");
  const shiftBp = useWorkbenchStore((s) => s.shiftBp);
  const d = explain?.structured;
  const activeShift = d?.shift_bp ?? shiftBp;

  const currentIdx = d ? okBondIds.indexOf(d.bond_id) : -1;
  const prevId = currentIdx > 0 ? okBondIds[currentIdx - 1] : null;
  const nextId =
    currentIdx >= 0 && currentIdx < okBondIds.length - 1 ? okBondIds[currentIdx + 1] : null;

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title={
        <div className="flex flex-wrap items-center justify-between gap-2 pr-4">
          <div className="flex items-center gap-2">
            <span className="font-mono">{d?.bond_id ?? explain?.bond_id ?? "Bond Inspector"}</span>
            {d && <StatusChip status="OK" />}
            {d && <Badge variant="secondary">{d.curve_id}</Badge>}
            <Badge variant={activeShift === 0 ? "secondary" : "warn"}>
              shift: {activeShift >= 0 ? `+${activeShift}` : activeShift} bp
            </Badge>
          </div>
          {okBondIds.length > 1 && (
            <div className="flex items-center gap-1">
              <Button
                size="sm"
                variant="secondary"
                disabled={!prevId}
                onClick={() => prevId && onSelectBond(prevId)}
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                <span>Prev</span>
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={!nextId}
                onClick={() => nextId && onSelectBond(nextId)}
              >
                <span>Next</span>
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          )}
        </div>
      }
      subtitle={
        d
          ? `${d.instrument_type} · snapshot=${d.snapshot_id} · val=${d.valuation_date} · settle=${d.settlement_date}`
          : "Hand-trace inspection"
      }
    >
      {loading && <LoadingSkeleton rows={4} />}
      {error && <ErrorState error={error} />}
      {!loading && !error && d && (
        <div className="space-y-4">
          <Tabs value={tab} onValueChange={setTab}>
            <TabsList>
              <TabsTrigger value="structured">Hand-Trace Tables</TabsTrigger>
              <TabsTrigger value="raw">Raw CLI Trace</TabsTrigger>
            </TabsList>

            <TabsContent value="structured" className="space-y-4 mt-3">
              <Card>
                <CardHeader className="py-2">
                  <CardTitle>Term-Sheet Summary</CardTitle>
                </CardHeader>
                <CardContent className="p-3">
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-4 gap-y-2 text-xs">
                    <div>
                      <span className="text-muted">Notional: </span>
                      <Num value={d.notional} kind="amount" currency={d.currency} />
                    </div>
                    <div>
                      <span className="text-muted">Coupon: </span>
                      <span className="font-mono">
                        {d.coupon_rate !== null
                          ? `${(d.coupon_rate * 100).toFixed(4)}% p.a.`
                          : "0% (zero)"}
                      </span>
                    </div>
                    <div>
                      <span className="text-muted">Frequency: </span>
                      <span className="font-mono">
                        {d.coupon_frequency ? `${d.coupon_frequency}x/year` : "n/a"}
                      </span>
                    </div>
                    <div>
                      <span className="text-muted">Day count: </span>
                      <span className="font-mono">{d.day_count ?? "n/a"}</span>
                    </div>
                    <div>
                      <span className="text-muted">Accrual start: </span>
                      <span className="font-mono">{d.accrual_start}</span>
                    </div>
                    <div>
                      <span className="text-muted">Maturity: </span>
                      <span className="font-mono">{d.maturity}</span>
                    </div>
                    <div>
                      <span className="text-muted">First coupon: </span>
                      <span className="font-mono">{d.first_coupon_date ?? "none"}</span>
                    </div>
                    <div>
                      <span className="text-muted">EOM / Redemp: </span>
                      <span className="font-mono">
                        {String(d.end_of_month)} / {d.redemption_percent}%
                      </span>
                    </div>
                    <div>
                      <span className="text-muted">Calendar / BDC: </span>
                      <span className="font-mono">
                        {d.calendar_id} / {d.payment_convention}
                      </span>
                    </div>
                  </div>
                </CardContent>
              </Card>

              <ReferenceDiffBadge data={d} />

              <div className="space-y-1.5">
                <div className="text-xs font-semibold">Contractual Schedule</div>
                <ScheduleTable periods={d.periods} currency={d.currency} />
              </div>

              <AccruedDerivation data={d} />

              <div className="space-y-1.5">
                <div className="text-xs font-semibold">Discounting &amp; Present Value</div>
                <DiscountingTable data={d} />
              </div>

              <Card>
                <Accordion type="single" collapsible>
                  <AccordionItem value="formulas">
                    <AccordionTrigger>Pricing &amp; Day-Count Identities</AccordionTrigger>
                    <AccordionContent className="space-y-1.5 font-mono text-[11px] text-muted">
                      <div>1. Accrued dates stay unadjusted; payment dates roll by BDC ({d.payment_convention}).</div>
                      <div>2. Flows paid on/before settlement ({d.settlement_date}) are excluded (eligible=false).</div>
                      <div>3. Settlement discounting: D_s(d) = D_v(d) / D_v(s), dirty = sum(CF_i × D_s(d_i)).</div>
                      <div>4. Clean identity: clean = dirty - accrued; per-100 = 100 × amount / outstanding_notional.</div>
                    </AccordionContent>
                  </AccordionItem>
                </Accordion>
              </Card>
            </TabsContent>

            <TabsContent value="raw" className="mt-3">
              <pre className="p-3 rounded border bg-[var(--surface-alt)] font-mono text-[11px] leading-relaxed overflow-x-auto whitespace-pre">
                {explain.text}
              </pre>
            </TabsContent>
          </Tabs>
        </div>
      )}
    </Drawer>
  );
}
