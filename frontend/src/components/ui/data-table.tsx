import * as React from "react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";

export interface DataColumn<T> {
  key: string;
  header: string;
  align?: "left" | "right";
  className?: string;
  render?: (row: T, index: number) => React.ReactNode;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  rowStyle,
  stickyHeader = false,
  maxHeightClass,
}: {
  columns: DataColumn<T>[];
  rows: T[];
  rowKey?: (row: T, index: number) => string | number;
  rowStyle?: (row: T, index: number) => React.CSSProperties | undefined;
  stickyHeader?: boolean;
  maxHeightClass?: string;
}) {
  return (
    <div className={cn("border rounded overflow-x-auto bg-surface", maxHeightClass)}>
      <Table>
        <TableHeader className={stickyHeader ? "sticky top-0 z-10" : undefined}>
          <TableRow className="hover:bg-transparent">
            {columns.map((c) => (
              <TableHead
                key={c.key}
                className={cn(c.align === "right" && "text-right", c.className)}
              >
                {c.header}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r, idx) => (
            <TableRow
              key={rowKey ? rowKey(r, idx) : idx}
              style={rowStyle ? rowStyle(r, idx) : undefined}
            >
              {columns.map((c) => (
                <TableCell
                  key={c.key}
                  className={cn(
                    c.align === "right" && "text-right font-mono tabular-nums",
                    c.className
                  )}
                >
                  {c.render
                    ? c.render(r, idx)
                    : String((r as Record<string, unknown>)[c.key] ?? "")}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
