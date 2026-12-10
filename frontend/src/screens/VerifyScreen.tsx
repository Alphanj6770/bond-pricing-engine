import { useMemo, useState } from "react";
import { CheckCircle2, ExternalLink, RefreshCw, XCircle } from "lucide-react";
import { StatusChip } from "@/components/StatusChip";
import { EmptyState, ErrorState, LoadingSkeleton } from "@/components/StateViews";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Button,
  Card,
  CardContent,
  Progress,
  Switch,
} from "@/components/ui";
import type { ApiError, VerifyCheck } from "@/types/bondforge";

export function CheckRow({ check }: { check: VerifyCheck }) {
  return (
    <div
      className="flex items-start justify-between gap-4 px-3.5 py-2.5 border-b last:border-b-0"
      style={
        check.status === "FAIL"
          ? { backgroundColor: "var(--bad-tint)" }
          : undefined
      }
    >
      <div className="flex items-start gap-3 min-w-0">
        <Badge variant="secondary" className="w-16 justify-center shrink-0">
          {check.check_id}
        </Badge>
        <div className="min-w-0">
          <div className="text-xs font-medium text-text">{check.name}</div>
          {check.detail && (
            <div className="text-[11px] font-mono text-muted mt-0.5 break-words">
              {check.detail}
            </div>
          )}
        </div>
      </div>
      <StatusChip status={check.status} className="shrink-0" />
    </div>
  );
}

export function VerifyList({ checks }: { checks: VerifyCheck[] }) {
  return (
    <Card className="overflow-hidden">
      {checks.map((c, idx) => (
        <CheckRow key={`${c.check_id}-${idx}`} check={c} />
      ))}
    </Card>
  );
}

export function VerifyScreen({
  checks,
  loading,
  error,
  onRefresh,
  onOpenOracle,
}: {
  checks: VerifyCheck[];
  loading?: boolean;
  error?: ApiError | Error | null;
  onRefresh?: () => void;
  onOpenOracle: () => void;
}) {
  const [nonPassOnly, setNonPassOnly] = useState(false);

  const counts = useMemo(() => {
    let pass = 0;
    let fail = 0;
    let notRun = 0;
    for (const c of checks) {
      if (c.status === "PASS") pass++;
      else if (c.status === "FAIL") fail++;
      else notRun++;
    }
    const pct = checks.length > 0 ? (pass / checks.length) * 100 : 0;
    return { pass, fail, notRun, pct };
  }, [checks]);

  const visibleChecks = useMemo(
    () => (nonPassOnly ? checks.filter((c) => c.status !== "PASS") : checks),
    [checks, nonPassOnly]
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold tracking-tight">
            Runtime Verification Checks
          </h1>
          <p className="text-xs text-muted mt-0.5">
            Algebraic invariants, Decimal(50) parity, batch parity, and YTM round-trip checks on the active portfolio.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs text-muted px-2 py-1 border rounded bg-surface cursor-pointer">
            <Switch checked={nonPassOnly} onCheckedChange={setNonPassOnly} />
            <span>Non-PASS only</span>
          </label>
          <Button variant="secondary" size="sm" onClick={onOpenOracle}>
            <ExternalLink className="h-3.5 w-3.5" />
            <span>QuantLib Oracle Matrix</span>
          </Button>
          {onRefresh && (
            <Button variant="primary" size="sm" onClick={onRefresh} disabled={loading}>
              <RefreshCw className="h-3.5 w-3.5" />
              <span>{loading ? "Running..." : "Re-run verify"}</span>
            </Button>
          )}
        </div>
      </div>

      {error && <ErrorState error={error} />}

      {loading && checks.length === 0 ? (
        <LoadingSkeleton rows={5} />
      ) : checks.length === 0 ? (
        <EmptyState
          title="No verification checks run yet"
          description="Load a portfolio session or use static mock results to inspect runtime invariants."
        />
      ) : (
        <>
          <Alert variant={counts.fail > 0 ? "bad" : "ok"}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                {counts.fail > 0 ? (
                  <XCircle className="h-5 w-5 shrink-0" style={{ color: "var(--bad)" }} />
                ) : (
                  <CheckCircle2 className="h-5 w-5 shrink-0" style={{ color: "var(--ok)" }} />
                )}
                <div>
                  <AlertTitle>
                    {counts.fail > 0
                      ? `${counts.fail} check(s) FAILED — green verification blocked`
                      : `All executed checks PASSED (${counts.pass} PASS, ${counts.notRun} NOT_RUN)`}
                  </AlertTitle>
                  <AlertDescription>
                    Failures stay red and block the green status banner per verification policy.
                  </AlertDescription>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant="ok">{counts.pass} PASS</Badge>
                <Badge variant="bad">{counts.fail} FAIL</Badge>
                <Badge variant="warn">{counts.notRun} NOT_RUN</Badge>
              </div>
            </div>
          </Alert>

          <Card>
            <CardContent className="p-3 space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="text-muted">Invariant Pass Rate</span>
                <span className="font-mono font-semibold">
                  {counts.pass} / {checks.length} ({counts.pct.toFixed(0)}%)
                </span>
              </div>
              <Progress
                value={counts.pct}
                color={counts.fail > 0 ? "var(--bad)" : "var(--ok)"}
              />
            </CardContent>
          </Card>

          {visibleChecks.length === 0 ? (
            <EmptyState
              title="0 failing or skipped checks"
              description="All verification checks passed on the active portfolio."
            />
          ) : (
            <VerifyList checks={visibleChecks} />
          )}

          <Card>
            <Accordion type="single" collapsible>
              <AccordionItem value="policy">
                <AccordionTrigger>Verification Policy &amp; Tolerance Reference</AccordionTrigger>
                <AccordionContent className="space-y-1 font-mono text-[11px] text-muted">
                  <div>• PRICE: every resolved bond must price in both scalar float64 and Decimal(50) reference without unexpected errors.</div>
                  <div>• I14: |float64 - Decimal(50)| per 100 &lt;= 1e-9 + 1e-10 * |ref|.</div>
                  <div>• I15 / I16 / I17: batch parity, permutation equivariance, and bit-for-bit chunk-size independence.</div>
                  <div>• HTTP contract: /api/verify always returns HTTP 200 even on FAIL so failures render explicitly.</div>
                </AccordionContent>
              </AccordionItem>
            </Accordion>
          </Card>
        </>
      )}
    </div>
  );
}
