import { cn } from "@/lib/utils";
import type { Status } from "@/types/bondforge";

type ChipKind = Status | "PASS" | "FAIL" | "NOT_RUN" | "UNAVAILABLE";

const CHIP_STYLES: Record<ChipKind, { bg: string; fg: string; border: string }> = {
  OK: { bg: "var(--ok-tint)", fg: "var(--ok)", border: "var(--ok)" },
  PASS: { bg: "var(--ok-tint)", fg: "var(--ok)", border: "var(--ok)" },
  MATURED: { bg: "var(--warn-tint)", fg: "var(--warn)", border: "var(--warn)" },
  NOT_RUN: { bg: "var(--warn-tint)", fg: "var(--warn)", border: "var(--warn)" },
  UNAVAILABLE: { bg: "var(--warn-tint)", fg: "var(--warn)", border: "var(--warn)" },
  ERROR: { bg: "var(--bad-tint)", fg: "var(--bad)", border: "var(--bad)" },
  FAIL: { bg: "var(--bad-tint)", fg: "var(--bad)", border: "var(--bad)" },
};

export function StatusChip({
  status,
  className,
}: {
  status: ChipKind;
  className?: string;
}) {
  const s = CHIP_STYLES[status] ?? CHIP_STYLES.ERROR;
  return (
    <span
      style={{
        backgroundColor: s.bg,
        color: s.fg,
        borderColor: s.border,
      }}
      className={cn(
        "inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-mono font-semibold border leading-none tracking-tight",
        className
      )}
    >
      {status}
    </span>
  );
}
