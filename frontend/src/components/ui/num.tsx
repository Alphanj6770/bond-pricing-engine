import { formatDecimalString, formatPct, formatRatePct } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Engine } from "@/types/bondforge";

export type NumKind = "price" | "amount" | "bp" | "pct" | "rate" | "plain";

export function Num({
  value,
  kind = "plain",
  digits,
  currency,
  engine,
  unit,
  className,
}: {
  value: number | string;
  kind?: NumKind;
  digits?: number;
  currency?: string;
  engine?: Engine | string;
  unit?: string;
  className?: string;
}) {
  const isRef = engine === "decimal50_reference";
  let text: string;

  if (kind === "price") {
    text = formatDecimalString(value, digits ?? 4, isRef);
    if (unit !== undefined) text = `${text} ${unit}`;
  } else if (kind === "amount") {
    text = formatDecimalString(value, digits ?? 2, isRef);
    if (currency) text = `${text} ${currency}`;
  } else if (kind === "bp") {
    const n = Number(value);
    text = `${n > 0 ? `+${n}` : n} bp`;
  } else if (kind === "pct") {
    text = formatPct(Number(value), digits ?? 4);
  } else if (kind === "rate") {
    text = formatRatePct(Number(value), digits ?? 3);
  } else {
    text =
      typeof value === "string" || isRef
        ? formatDecimalString(value, digits ?? 4, isRef)
        : formatDecimalString(value, digits ?? 4, false);
    if (unit) text = `${text} ${unit}`;
  }

  return (
    <span className={cn("font-mono tabular-nums text-right inline-block", className)}>
      {text}
    </span>
  );
}
