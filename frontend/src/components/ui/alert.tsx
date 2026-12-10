import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const alertVariants = cva("relative w-full rounded border px-3.5 py-2.5 text-xs", {
  variants: {
    variant: {
      default: "bg-surface text-text border",
      ok: "bg-[var(--ok-tint)] text-text border-ok",
      warn: "bg-[var(--warn-tint)] text-text border-warn",
      bad: "bg-[var(--bad-tint)] text-text border-bad",
    },
  },
  defaultVariants: {
    variant: "default",
  },
});

export const Alert = React.forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement> & VariantProps<typeof alertVariants>
>(({ className, variant, ...props }, ref) => (
  <div ref={ref} role="alert" className={cn(alertVariants({ variant }), className)} {...props} />
));
Alert.displayName = "Alert";

export const AlertTitle = React.forwardRef<
  HTMLHeadingElement,
  React.HTMLAttributes<HTMLHeadingElement>
>(({ className, ...props }, ref) => (
  <h5 ref={ref} className={cn("font-semibold leading-tight tracking-tight", className)} {...props} />
));
AlertTitle.displayName = "AlertTitle";

export const AlertDescription = React.forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement>
>(({ className, ...props }, ref) => (
  <div ref={ref} className={cn("text-xs text-muted mt-1 leading-relaxed", className)} {...props} />
));
AlertDescription.displayName = "AlertDescription";
