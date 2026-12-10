import Decimal from "decimal.js";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchPrices } from "@/api/client";
import { ErrorState } from "@/components/StateViews";
import {
  Alert,
  AlertDescription,
  Badge,
  Dialog,
  DialogContent,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui";
import { formatSci } from "@/lib/format";
import type { PricedRow } from "@/types/bondforge";

export function EngineParityDialog({
  open,
  onOpenChange,
  session,
  shiftBp,
  settlementDate,
  apiConnected,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  session: string | null;
  shiftBp: number;
  settlementDate?: string;
  apiConnected: boolean;
}) {
  const query = useQuery({
    queryKey: [session, "parity-compare", { shiftBp, settlementDate }],
    queryFn: async () => {
      const [scalar, batch, reference] = await Promise.all([
        fetchPrices({ session: session!, engine: "scalar", shift_bp: shiftBp, settlement_date: settlementDate }),
        fetchPrices({ session: session!, engine: "batch", shift_bp: shiftBp, settlement_date: settlementDate }),
        fetchPrices({ session: session!, engine: "reference", shift_bp: shiftBp, settlement_date: settlementDate }),
      ]);
      return { scalar, batch, reference };
    },
    enabled: Boolean(open && apiConnected && session),
  });

  const rows = useMemo(() => {
    if (!query.data) return [];
    const { scalar, batch, reference } = query.data;
    const out: {
      bond_id: string;
      scalar_dirty_100: number;
      batch_dirty_100: number;
      ref_dirty_100: string;
      abs_scalar_ref: number;
      abs_batch_scalar: number;
      within_tol: boolean;
    }[] = [];
    for (let i = 0; i < scalar.length; i++) {
      const s = scalar[i];
      const b = batch[i];
      const r = reference[i];
      if (s?.status === "OK" && b?.status === "OK" && r?.status === "OK") {
        const sVal = Number((s as PricedRow).dirty_price_per_100);
        const bVal = Number((b as PricedRow).dirty_price_per_100);
        const rStr = String((r as PricedRow).dirty_price_per_100);
        const diffScalarRef = new Decimal(sVal).minus(new Decimal(rStr)).abs().toNumber();
        const diffBatchScalar = Math.abs(bVal - sVal);
        const tol = 1e-9 + 1e-10 * Math.abs(Number(rStr));
        out.push({
          bond_id: s.bond_id,
          scalar_dirty_100: sVal,
          batch_dirty_100: bVal,
          ref_dirty_100: rStr,
          abs_scalar_ref: diffScalarRef,
          abs_batch_scalar: diffBatchScalar,
          within_tol: diffScalarRef <= tol,
        });
      }
    }
    return out;
  }, [query.data]);

  const maxDiff = useMemo(
    () => rows.reduce((m, r) => Math.max(m, r.abs_scalar_ref), 0),
    [rows]
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-w-4xl"
        title="Cross-Engine Parity Comparison (Scalar vs Batch vs Decimal50)"
        description={`Live comparison across all three kernels at shift ${shiftBp >= 0 ? `+${shiftBp}` : shiftBp} bp${settlementDate ? ` · settlement=${settlementDate}` : ""}.`}
      >
        {!apiConnected || !session ? (
          <Alert variant="warn">
            <AlertDescription className="mt-0 text-text">
              Start the live Python API server to run live 3-engine cross-comparison.
            </AlertDescription>
          </Alert>
        ) : query.isFetching ? (
          <div className="space-y-2">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : query.error ? (
          <ErrorState error={query.error as Error} />
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Badge variant="ok">{rows.length} bonds compared</Badge>
                <Badge variant="accent">
                  max |float64 - Decimal(50)| = {formatSci(maxDiff)} /100
                </Badge>
              </div>
              <span className="font-mono text-[11px] text-muted">
                tolerance: 1e-9 + 1e-10 × |ref|
              </span>
            </div>

            <div className="border rounded overflow-x-auto max-h-[52vh]">
              <Table>
                <TableHeader className="sticky top-0 z-10">
                  <TableRow>
                    <TableHead>Bond ID</TableHead>
                    <TableHead className="text-right">Scalar Dirty (/100)</TableHead>
                    <TableHead className="text-right">Batch Dirty (/100)</TableHead>
                    <TableHead className="text-right">Decimal(50) Reference (/100)</TableHead>
                    <TableHead className="text-right">|Scalar − Ref|</TableHead>
                    <TableHead className="text-right">|Batch − Scalar|</TableHead>
                    <TableHead>Parity</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((r) => (
                    <TableRow key={r.bond_id}>
                      <TableCell className="font-mono font-medium">{r.bond_id}</TableCell>
                      <TableCell className="font-mono text-right">
                        {r.scalar_dirty_100.toFixed(10)}
                      </TableCell>
                      <TableCell className="font-mono text-right">
                        {r.batch_dirty_100.toFixed(10)}
                      </TableCell>
                      <TableCell className="font-mono text-right text-muted">
                        {r.ref_dirty_100.slice(0, 18)}…
                      </TableCell>
                      <TableCell className="font-mono text-right">
                        {formatSci(r.abs_scalar_ref)}
                      </TableCell>
                      <TableCell className="font-mono text-right">
                        {formatSci(r.abs_batch_scalar)}
                      </TableCell>
                      <TableCell>
                        <Badge variant={r.within_tol ? "ok" : "bad"}>
                          {r.within_tol ? "PASS" : "FAIL"}
                        </Badge>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
