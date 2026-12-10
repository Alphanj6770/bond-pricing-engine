import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-mono font-medium leading-none transition-colors",
  {
    variants: {
      variant: {
        default: "bg-[var(--surface-alt)] text-text border",
        secondary: "bg-surface text-muted border",
        accent: "bg-[var(--accent-tint)] text-accent border-accent",
        ok: "bg-[var(--ok-tint)] text-ok border-ok",
        warn: "bg-[var(--warn-tint)] text-warn border-warn",
        bad: "bg-[var(--bad-tint)] text-bad border-bad",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
