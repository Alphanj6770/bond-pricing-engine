import { useState } from "react";
import type { Table as ReactTable } from "@tanstack/react-table";
import { Calendar, Columns3, Download, Search } from "lucide-react";
import { ShiftSlider } from "@/components/ShiftSlider";
import {
  Button,
  Card,
  CardContent,
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Input,
  Popover,
  PopoverContent,
  PopoverTrigger,
  ToggleGroup,
  ToggleGroupItem,
} from "@/components/ui";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import type { PriceResponseRow } from "@/types/bondforge";

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function PortfolioToolbar<T>({
  table,
  bundled,
  visibleRows,
  hasSorting,
  onResetSorting,
}: {
  table: ReactTable<T>;
  bundled?: boolean;
  visibleRows: PriceResponseRow[];
  hasSorting: boolean;
  onResetSorting: () => void;
}) {
  const {
    shiftBp,
    setShiftBp,
    settlementDate,
    setSettlementDate,
    statusFilter,
    setStatusFilter,
    searchQuery,
    setSearchQuery,
  } = useWorkbenchStore();

  const [settleOpen, setSettleOpen] = useState(false);

  const exportCsv = () => {
    const header = [
      "bond_id",
      "status",
      "error_type",
      "message",
      "currency",
      "curve_id",
      "settlement_date",
      "clean_price_per_100",
      "dirty_price_per_100",
      "accrued_amount",
      "engine",
    ];
    const lines = [header.join(",")];
    for (const r of visibleRows) {
      const vals =
        r.status === "OK"
          ? [
              r.bond_id,
              r.status,
              "",
              "",
              r.currency,
              r.curve_id,
              r.settlement_date,
              String(r.clean_price_per_100),
              String(r.dirty_price_per_100),
              String(r.accrued_amount),
              r.engine,
            ]
          : [
              r.bond_id ?? "",
              r.status,
              r.error_type,
              `"${r.message.replace(/"/g, '""')}"`,
              "",
              "",
              "",
              "",
              "",
              "",
              r.engine,
            ];
      lines.push(vals.join(","));
    }
    downloadBlob(lines.join("\n"), `bondforge_prices_${shiftBp}bp.csv`, "text/csv");
  };

  const exportJson = () => {
    downloadBlob(
      JSON.stringify(visibleRows, null, 2),
      `bondforge_prices_${shiftBp}bp.json`,
      "application/json"
    );
  };

  return (
    <Card>
      <CardContent className="p-3 flex flex-wrap items-center justify-between gap-3">
        {!bundled && <ShiftSlider value={shiftBp} onChange={setShiftBp} />}
        <div className="flex flex-wrap items-center gap-2">
          <ToggleGroup
            type="single"
            value={statusFilter}
            onValueChange={(v) => {
              if (v) setStatusFilter(v as "ALL" | "OK" | "ERROR" | "MATURED");
            }}
            aria-label="Filter by status"
          >
            {(["ALL", "OK", "ERROR", "MATURED"] as const).map((st) => (
              <ToggleGroupItem key={st} value={st} className="font-mono px-2">
                {st}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>

          {hasSorting && (
            <Button size="sm" variant="ghost" onClick={onResetSorting}>
              Reset order
            </Button>
          )}

          <Popover open={settleOpen} onOpenChange={setSettleOpen}>
            <PopoverTrigger asChild>
              <Button size="sm" disabled={bundled} variant={settlementDate ? "primary" : "secondary"}>
                <Calendar className="h-3.5 w-3.5" />
                <span>{settlementDate ? `Settle: ${settlementDate}` : "Settle Override"}</span>
              </Button>
            </PopoverTrigger>
            <PopoverContent className="w-72 space-y-2.5">
              <div className="font-semibold text-xs">Settlement Date Override</div>
              <p className="text-[11px] text-muted">
                Pick a custom settlement date. Dates before valuation date trigger a 409 SettlementError.
              </p>
              <Input
                type="date"
                value={settlementDate ?? ""}
                onChange={(e) => {
                  setSettlementDate(e.target.value || null);
                  setSettleOpen(false);
                }}
                className="w-full font-mono"
              />
              {settlementDate && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="w-full"
                  onClick={() => {
                    setSettlementDate(null);
                    setSettleOpen(false);
                  }}
                >
                  Reset to T+lag
                </Button>
              )}
            </PopoverContent>
          </Popover>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" variant="secondary">
                <Columns3 className="h-3.5 w-3.5" />
                <span>Columns</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuLabel>Toggle Columns</DropdownMenuLabel>
              <DropdownMenuSeparator />
              {table
                .getAllLeafColumns()
                .filter((c) => c.getCanHide())
                .map((c) => (
                  <DropdownMenuCheckboxItem
                    key={c.id}
                    checked={c.getIsVisible()}
                    onCheckedChange={(val) => c.toggleVisibility(Boolean(val))}
                  >
                    {String(c.columnDef.header)}
                  </DropdownMenuCheckboxItem>
                ))}
            </DropdownMenuContent>
          </DropdownMenu>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" variant="secondary">
                <Download className="h-3.5 w-3.5" />
                <span>Export</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuLabel>Export Visible ({visibleRows.length} rows)</DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={exportCsv}>Download CSV</DropdownMenuItem>
              <DropdownMenuItem onClick={exportJson}>Download JSON</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>

          <div className="relative w-52">
            <Search className="h-3.5 w-3.5 text-muted absolute left-2.5 top-2.5" />
            <Input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter bond_id, curve, error..."
              className="pl-8 w-full"
            />
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
