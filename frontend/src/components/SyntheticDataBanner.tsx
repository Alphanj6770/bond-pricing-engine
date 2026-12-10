import { AlertTriangle } from "lucide-react";
import { Alert } from "@/components/ui";

export function SyntheticDataBanner({
  snapshotId,
  dataSource,
}: {
  snapshotId?: string | null;
  dataSource?: string | null;
}) {
  const isSyntheticSnapshot = Boolean(snapshotId?.toLowerCase().startsWith("synthetic"));
  const isSyntheticSource = Boolean(dataSource?.toLowerCase().startsWith("synthetic"));
  if (!isSyntheticSnapshot && !isSyntheticSource) return null;

  return (
    <Alert
      variant="warn"
      className="rounded-none border-x-0 border-t-0 px-4 py-1.5 flex flex-wrap items-center justify-between gap-2"
    >
      <div className="flex items-center gap-2 font-medium" style={{ color: "var(--warn)" }}>
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <span>
          Synthetic data — inspection workbench only, not live quotes or trading signals.
          Association results are conditional, not causal proof.
        </span>
      </div>
      <div className="flex items-center gap-3 font-mono text-[11px] text-muted">
        {snapshotId && <span>snapshot: {snapshotId}</span>}
        {dataSource && <span>source: {dataSource}</span>}
      </div>
    </Alert>
  );
}
