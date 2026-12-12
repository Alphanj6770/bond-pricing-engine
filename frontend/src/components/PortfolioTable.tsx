import Decimal from "decimal.js";
import { useMemo, useRef, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  type SortingState,
  useReactTable,
  type VisibilityState,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowUpDown, ChevronRight, Scale, Sparkles } from "lucide-react";
import { StatusChip } from "@/components/StatusChip";
import { EngineToggle } from "@/components/EngineToggle";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/StateViews";
import { PortfolioMetrics } from "@/components/portfolio/PortfolioMetrics";
import { PortfolioToolbar } from "@/components/portfolio/PortfolioToolbar";
import { PortfolioAnalyticsPanel } from "@/components/portfolio/PortfolioAnalyticsPanel";
import {
  Badge,
  Button,
  Card,
  Num,
  Separator,
  Switch,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import { errorCategoryNote } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import type {
  ApiError,
  FailedRow,
  PricedRow,
  PriceResponseRow,
  RiskRow,
} from "@/types/bondforge";

interface TableRowItem {
  inputIndex: number;
  raw: PriceResponseRow;
  risk?: RiskRow;
}

const col = createColumnHelper<TableRowItem>();

export function PortfolioTable({
  rows,
  riskRows,
  bundled,
  loading,
  error,
  onGoInputs,
  onOpenParityCompare,
}: {
  rows: PriceResponseRow[];
  riskRows: RiskRow[];
  bundled?: boolean;
  loading?: boolean;
  error?: ApiError | Error | null;
  onGoInputs?: () => void;
  onOpenParityCompare?: () => void;
}) {
  const {
    engine,
    setEngine,
    selectedBondId,
    setSelectedBondId,
    statusFilter,
    searchQuery,
  } = useWorkbenchStore();

  const [sorting, setSorting] = useState<SortingState>([]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>({});
  const [showSidePanel, setShowSidePanel] = useState(true);
  const parentRef = useRef<HTMLDivElement>(null);

  const riskByBond = useMemo(() => {
    const m = new Map<string, RiskRow>();
    for (const r of riskRows) m.set(r.bond_id, r);
    return m;
  }, [riskRows]);

  const summary = useMemo(() => {
    let ok = 0;
    let err = 0;
    let matured = 0;
    const dirtyByCcy = new Map<string, Decimal>();
    const dv01ByCcy = new Map<string, number>();
    const errorGroups = new Map<string, FailedRow[]>();

    for (const r of rows) {
      if (r.status === "OK") {
        ok++;
        const prev = dirtyByCcy.get(r.currency) ?? new Decimal(0);
        dirtyByCcy.set(r.currency, prev.plus(new Decimal(String(r.dirty_amount))));
        const rk = riskByBond.get(r.bond_id);
        if (rk) {
          dv01ByCcy.set(r.currency, (dv01ByCcy.get(r.currency) ?? 0) + rk.curve_dv01_amount);
        }
      } else {
        if (r.status === "MATURED") matured++;
        else err++;
        const list = errorGroups.get(r.error_type) ?? [];
        list.push(r);
        errorGroups.set(r.error_type, list);
      }
    }
    return { total: rows.length, ok, err, matured, dirtyByCcy, dv01ByCcy, errorGroups };
  }, [rows, riskByBond]);

  const firstStubBond = useMemo(
    () =>
      rows.find(
        (r): r is PricedRow =>
          r.status === "OK" &&
          Boolean(r.cashflows?.some((c) => c.kind === "SHORT_STUB" || c.kind === "LONG_STUB"))
      ) ?? null,
    [rows]
  );

  const data = useMemo<TableRowItem[]>(() => {
    const q = searchQuery.trim().toLowerCase();
    const out: TableRowItem[] = [];
    rows.forEach((raw, idx) => {
      if (statusFilter !== "ALL" && raw.status !== statusFilter) return;
      if (q) {
        const bid = (raw.bond_id ?? "").toLowerCase();
        const msg = raw.status === "OK" ? raw.curve_id.toLowerCase() : raw.message.toLowerCase();
        const etype = raw.status === "OK" ? "" : raw.error_type.toLowerCase();
        if (!bid.includes(q) && !msg.includes(q) && !etype.includes(q)) return;
      }
      out.push({
        inputIndex: idx,
        raw,
        risk: raw.status === "OK" ? riskByBond.get(raw.bond_id) : undefined,
      });
    });
    return out;
  }, [rows, riskByBond, statusFilter, searchQuery]);

  const columns = useMemo(
    () => [
      col.accessor((r) => r.inputIndex + 1, {
        id: "idx",
        header: "#",
        size: 44,
        enableHiding: false,
        cell: (info) => <span className="font-mono text-muted">{info.getValue()}</span>,
      }),
      col.accessor((r) => r.raw.bond_id ?? "(null)", {
        id: "bond_id",
        header: "Bond ID",
        size: 162,
        enableHiding: false,
        cell: (info) => {
          const isOk = info.row.original.raw.status === "OK";
          return (
            <div className="flex items-center justify-between gap-1 min-w-0">
              <span className="font-mono font-medium text-text truncate">{info.getValue()}</span>
              {isOk && <ChevronRight className="h-3 w-3 text-muted opacity-40 shrink-0" />}
            </div>
          );
        },
      }),
      col.accessor((r) => r.raw.status, {
        id: "status",
        header: "Status",
        size: 82,
        cell: (info) => <StatusChip status={info.getValue()} />,
      }),
      col.accessor((r) => (r.raw.status === "OK" ? r.raw.settlement_date : ""), {
        id: "settlement",
        header: "Settlement",
        size: 102,
        cell: (info) => {
          const r = info.row.original.raw;
          if (r.status !== "OK") {
            return <span className="font-mono text-[11px] text-muted">{r.error_type}</span>;
          }
          return <span className="font-mono text-text">{r.settlement_date}</span>;
        },
      }),
      col.accessor(
        (r) =>
          r.raw.status === "OK" ? Number(r.raw.clean_price_per_100) : Number.NEGATIVE_INFINITY,
        {
          id: "clean_per_100",
          header: "Clean (/100)",
          size: 120,
          cell: (info) => {
            const r = info.row.original.raw;
            if (r.status !== "OK") return <FailedInlineCell row={r} />;
            return (
              <Num
                value={r.clean_price_per_100}
                kind="price"
                engine={r.engine}
                className="w-full font-medium"
              />
            );
          },
        }
      ),
      col.accessor(
        (r) =>
          r.raw.status === "OK" ? Number(r.raw.dirty_price_per_100) : Number.NEGATIVE_INFINITY,
        {
          id: "dirty_per_100",
          header: "Dirty (/100)",
          size: 120,
          cell: (info) => {
            const r = info.row.original.raw;
            if (r.status !== "OK") return null;
            return (
              <Num
                value={r.dirty_price_per_100}
                kind="price"
                engine={r.engine}
                className="w-full"
              />
            );
          },
        }
      ),
      col.accessor(
        (r) => (r.raw.status === "OK" ? Number(r.raw.accrued_amount) : Number.NEGATIVE_INFINITY),
        {
          id: "accrued",
          header: "Accrued (ccy)",
          size: 132,
          cell: (info) => {
            const r = info.row.original.raw;
            if (r.status !== "OK") return null;
            return (
              <Num
                value={r.accrued_amount}
                kind="amount"
                currency={r.currency}
                engine={r.engine}
                className="w-full text-muted"
              />
            );
          },
        }
      ),
      col.accessor((r) => r.risk?.ytm ?? Number.NEGATIVE_INFINITY, {
        id: "ytm",
        header: "YTM",
        size: 88,
        cell: (info) => {
          const item = info.row.original;
          if (item.raw.status !== "OK") return null;
          if (!item.risk) return <span className="font-mono text-[11px] text-muted">n/a</span>;
          if (item.risk.ytm === null) {
            return (
              <span
                className="font-mono text-[11px]"
                style={{ color: "var(--bad)" }}
                title={item.risk.ytm_reason}
              >
                SolverError
              </span>
            );
          }
          return <Num value={item.risk.ytm} kind="rate" digits={3} className="w-full" />;
        },
      }),
      col.accessor((r) => r.risk?.curve_dv01_amount ?? Number.NEGATIVE_INFINITY, {
        id: "dv01",
        header: "Curve DV01",
        size: 136,
        cell: (info) => {
          const item = info.row.original;
          if (item.raw.status !== "OK") return null;
          if (!item.risk) return <span className="font-mono text-[11px] text-muted">n/a</span>;
          return (
            <Num
              value={item.risk.curve_dv01_amount}
              kind="amount"
              currency={item.raw.currency}
              className="w-full"
            />
          );
        },
      }),
    ],
    []
  );

  const table = useReactTable({
    data,
    columns,
    state: { sorting, columnVisibility },
    onSortingChange: setSorting,
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const tableRows = table.getRowModel().rows;
  const virtualizer = useVirtualizer({
    count: tableRows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 38,
    overscan: 18,
  });

  const firstOk = rows.find((r): r is PricedRow => r.status === "OK");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Portfolio Valuation</h1>
          <div className="text-xs text-muted flex flex-wrap items-center gap-2 mt-0.5">
            <span className="font-mono">{summary.total} bonds in input order</span>
            {firstOk && (
              <>
                <Separator orientation="vertical" />
                <Badge variant="secondary">{firstOk.engine}</Badge>
                <Badge variant="secondary">{firstOk.snapshot_id}</Badge>
              </>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {firstStubBond && (
            <Button
              size="sm"
              variant="primary"
              onClick={() => setSelectedBondId(firstStubBond.bond_id)}
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>Trace first stub bond ({firstStubBond.bond_id})</span>
            </Button>
          )}
          {onOpenParityCompare && (
            <Button size="sm" variant="secondary" onClick={onOpenParityCompare}>
              <Scale className="h-3.5 w-3.5 text-accent" />
              <span>Compare Engines</span>
            </Button>
          )}
          <label className="flex items-center gap-1.5 text-xs text-muted px-2.5 h-8 border rounded bg-surface shadow-sm cursor-pointer">
            <Switch checked={showSidePanel} onCheckedChange={setShowSidePanel} />
            <span>Analytics Panel</span>
          </label>
          <EngineToggle value={engine} onChange={setEngine} disabled={loading || bundled} />
        </div>
      </div>

      {rows.length > 0 && (
        <PortfolioMetrics
          total={summary.total}
          ok={summary.ok}
          err={summary.err}
          matured={summary.matured}
          dirtyByCcy={summary.dirtyByCcy}
          dv01ByCcy={summary.dv01ByCcy}
        />
      )}

      <PortfolioToolbar
        table={table}
        bundled={bundled}
        visibleRows={data.map((d) => d.raw)}
        hasSorting={sorting.length > 0}
        onResetSorting={() => setSorting([])}
      />

      {error && <ErrorState error={error} />}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-3 items-start">
        <div className={showSidePanel ? "xl:col-span-8 min-w-0" : "xl:col-span-12 min-w-0"}>
          {loading && rows.length === 0 ? (
            <LoadingSkeleton rows={5} />
          ) : rows.length === 0 && !error ? (
            <EmptyState
              title="Empty portfolio (0 bonds)"
              description="Valid empty input: bonds: [] prices nothing. Load sample data or upload bonds.json from Inputs."
              actionLabel={onGoInputs ? "Go to Inputs" : undefined}
              onAction={onGoInputs}
            />
          ) : tableRows.length === 0 && !error ? (
            <EmptyState
              title="No matching rows"
              description="Adjust the status filter or search query to view portfolio rows."
            />
          ) : tableRows.length > 0 ? (
            <Card className="overflow-hidden">
              <div ref={parentRef} className="overflow-auto" style={{ height: "min(64vh, 640px)" }}>
                <table className="w-full border-collapse text-xs table-fixed">
                  <thead className="sticky top-0 z-10 bg-[var(--surface-alt)] border-b">
                    {table.getHeaderGroups().map((hg) => (
                      <tr key={hg.id}>
                        {hg.headers.map((header) => {
                          const canSort = header.column.getCanSort();
                          const alignRight = [
                            "clean_per_100",
                            "dirty_per_100",
                            "accrued",
                            "ytm",
                            "dv01",
                          ].includes(header.id);
                          return (
                            <th
                              key={header.id}
                              style={{ width: header.getSize() }}
                              onClick={
                                canSort ? header.column.getToggleSortingHandler() : undefined
                              }
                              className={cn(
                                "px-2.5 py-2 font-medium text-muted select-none whitespace-nowrap",
                                alignRight ? "text-right" : "text-left",
                                canSort && "cursor-pointer hover:text-text"
                              )}
                            >
                              <span className="inline-flex items-center gap-1">
                                {flexRender(header.column.columnDef.header, header.getContext())}
                                {canSort && <ArrowUpDown className="h-3 w-3 opacity-50" />}
                              </span>
                            </th>
                          );
                        })}
                      </tr>
                    ))}
                  </thead>
                  <tbody>
                    {virtualizer.getVirtualItems().length > 0 && (
                      <tr style={{ height: virtualizer.getVirtualItems()[0].start }} />
                    )}
                    {virtualizer.getVirtualItems().map((vRow) => {
                      const row = tableRows[vRow.index];
                      const raw = row.original.raw;
                      const isOk = raw.status === "OK";
                      const isSelected = isOk && selectedBondId === raw.bond_id;

                      return (
                        <tr
                          key={row.id}
                          data-index={vRow.index}
                          onClick={() => {
                            if (isOk) setSelectedBondId(raw.bond_id);
                          }}
                          className={cn(
                            "border-b transition-colors h-[38px]",
                            isOk
                              ? "cursor-pointer hover:bg-[var(--surface-alt)]"
                              : "bg-[var(--bad-tint)]/30",
                            isSelected && "bg-[var(--accent-tint)]"
                          )}
                        >
                          {isOk ? (
                            row.getVisibleCells().map((cell) => (
                              <td key={cell.id} className="px-2.5 py-1 align-middle truncate">
                                {flexRender(cell.column.columnDef.cell, cell.getContext())}
                              </td>
                            ))
                          ) : (
                            <>
                              {row
                                .getVisibleCells()
                                .slice(0, Math.min(4, row.getVisibleCells().length))
                                .map((cell) => (
                                  <td key={cell.id} className="px-2.5 py-1 align-middle truncate">
                                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                  </td>
                                ))}
                              <td
                                colSpan={Math.max(1, row.getVisibleCells().length - 4)}
                                className="px-2.5 py-1 align-middle"
                              >
                                <FailedInlineCell row={raw} />
                              </td>
                            </>
                          )}
                        </tr>
                      );
                    })}
                    {virtualizer.getVirtualItems().length > 0 && (
                      <tr
                        style={{
                          height:
                            virtualizer.getTotalSize() -
                            virtualizer.getVirtualItems()[
                              virtualizer.getVirtualItems().length - 1
                            ].end,
                        }}
                      />
                    )}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}
        </div>

        {showSidePanel && (
          <div className="xl:col-span-4">
            <PortfolioAnalyticsPanel
              rows={rows}
              riskByBond={riskByBond}
              errorGroups={summary.errorGroups}
              rejectedCount={summary.err + summary.matured}
            />
          </div>
        )}
      </div>
    </div>
  );
}

function FailedInlineCell({ row }: { row: FailedRow }) {
  const note = errorCategoryNote(row.error_type);
  return (
    <div className="flex items-center gap-2 text-xs min-w-0">
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="shrink-0 cursor-help">
            <Badge variant="bad">{row.error_type}</Badge>
          </span>
        </TooltipTrigger>
        <TooltipContent>
          {note.category}: {note.guidance}
        </TooltipContent>
      </Tooltip>
      <span className="text-text truncate" title={row.message}>
        {row.message}
      </span>
      {row.field && (
        <span className="font-mono text-[11px] text-muted shrink-0">field={row.field}</span>
      )}
    </div>
  );
}
