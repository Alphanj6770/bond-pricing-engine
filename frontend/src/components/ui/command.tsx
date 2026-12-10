import * as React from "react";
import { Command as Cmdk } from "cmdk";
import { Search } from "lucide-react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

export function CommandDialog({
  open,
  onOpenChange,
  children,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl p-0 overflow-hidden">
        <Cmdk className="flex flex-col w-full bg-surface text-text">
          {children}
        </Cmdk>
      </DialogContent>
    </Dialog>
  );
}

export function CommandInput({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof Cmdk.Input>) {
  return (
    <div className="flex items-center border-b px-3 gap-2">
      <Search className="h-3.5 w-3.5 text-muted shrink-0" />
      <Cmdk.Input
        className={cn(
          "h-10 w-full bg-transparent text-xs text-text placeholder:text-muted outline-none",
          className
        )}
        {...props}
      />
    </div>
  );
}

export function CommandList({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof Cmdk.List>) {
  return (
    <Cmdk.List
      className={cn("max-h-80 overflow-y-auto p-1.5 space-y-1", className)}
      {...props}
    />
  );
}

export function CommandEmpty({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof Cmdk.Empty>) {
  return (
    <Cmdk.Empty
      className={cn("py-6 text-center text-xs text-muted", className)}
      {...props}
    />
  );
}

export function CommandGroup({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof Cmdk.Group>) {
  return (
    <Cmdk.Group
      className={cn(
        "overflow-hidden py-1 [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[10px] [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-muted",
        className
      )}
      {...props}
    />
  );
}

export function CommandItem({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof Cmdk.Item>) {
  return (
    <Cmdk.Item
      className={cn(
        "flex cursor-pointer select-none items-center justify-between gap-2 rounded px-2.5 py-1.5 text-xs outline-none data-[selected=true]:bg-[var(--accent-tint)] data-[selected=true]:text-text",
        className
      )}
      {...props}
    />
  );
}

export function CommandSeparator() {
  return <Cmdk.Separator className="my-1 h-px bg-[var(--border)]" />;
}
