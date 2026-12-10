import { useEffect, useMemo } from "react";
import { FileSpreadsheet, Moon, Scale, Sliders, Sun } from "lucide-react";
import {
  Badge,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  Num,
} from "@/components/ui";
import type { Engine, PricedRow, PriceResponseRow, ScreenId } from "@/types/bondforge";

const SCREENS: { id: ScreenId; label: string; hint: string }[] = [
  { id: "inputs", label: "Go to 1. Inputs", hint: "Upload JSON/CSV or load sample data" },
  { id: "portfolio", label: "Go to 2. Portfolio", hint: "Prices, DV01, YTM & inspector" },
  { id: "curve", label: "Go to 3. Curve & Scenarios", hint: "Discount curve, Taylor error & live shift" },
  { id: "verify", label: "Go to 4. Verification", hint: "Runtime invariants & QuantLib oracle" },
  { id: "elasticity", label: "Go to 5. Demand Elasticity", hint: "OLS-HC3 & rate-to-demand bridges" },
  { id: "evidence", label: "Go to 6. Evidence", hint: "Benchmark W1-W3, Monte Carlo & Oracle" },
];

export function CommandPalette({
  open,
  onOpenChange,
  priceRows,
  onSelectScreen,
  onSelectBond,
  onSetEngine,
  onResetShift,
  onToggleTheme,
  onOpenParityCompare,
  theme,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  priceRows: PriceResponseRow[];
  onSelectScreen: (s: ScreenId) => void;
  onSelectBond: (id: string) => void;
  onSetEngine: (e: Engine) => void;
  onResetShift: () => void;
  onToggleTheme: () => void;
  onOpenParityCompare: () => void;
  theme: "light" | "dark";
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        onOpenChange(!open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onOpenChange]);

  const okBonds = useMemo(
    () => priceRows.filter((r): r is PricedRow => r.status === "OK"),
    [priceRows]
  );

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange}>
      <CommandInput placeholder="Type a bond_id, screen, or action (arrow keys supported)..." />
      <CommandList>
        <CommandEmpty>No matching bonds, screens, or actions.</CommandEmpty>

        {okBonds.length > 0 && (
          <CommandGroup heading="Inspect Bond Hand-Trace">
            {okBonds.map((b) => (
              <CommandItem
                key={b.bond_id}
                value={`${b.bond_id} ${b.curve_id}`}
                onSelect={() => {
                  onSelectBond(b.bond_id);
                  onOpenChange(false);
                }}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <FileSpreadsheet className="h-3.5 w-3.5 text-accent shrink-0" />
                  <span className="font-mono font-medium truncate">{b.bond_id}</span>
                  <Badge variant="secondary">{b.curve_id}</Badge>
                </div>
                <Num value={b.clean_price_per_100} kind="price" unit="/100" engine={b.engine} className="text-muted" />
              </CommandItem>
            ))}
          </CommandGroup>
        )}

        <CommandSeparator />

        <CommandGroup heading="Screens">
          {SCREENS.map((s) => (
            <CommandItem
              key={s.id}
              value={`${s.label} ${s.hint}`}
              onSelect={() => {
                onSelectScreen(s.id);
                onOpenChange(false);
              }}
            >
              <span className="font-medium">{s.label}</span>
              <span className="text-[11px] text-muted">{s.hint}</span>
            </CommandItem>
          ))}
        </CommandGroup>

        <CommandSeparator />

        <CommandGroup heading="Actions">
          <CommandItem
            value="Compare Scalar vs Batch vs Decimal(50) Reference"
            onSelect={() => {
              onOpenParityCompare();
              onOpenChange(false);
            }}
          >
            <span className="flex items-center gap-2">
              <Scale className="h-3.5 w-3.5 text-accent" />
              <span>Compare Scalar vs Batch vs Decimal(50) Reference</span>
            </span>
            <Badge variant="secondary">Parity</Badge>
          </CommandItem>
          <CommandItem
            value="Switch engine float64_scalar"
            onSelect={() => {
              onSetEngine("float64_scalar");
              onOpenChange(false);
            }}
          >
            <span className="flex items-center gap-2">
              <Sliders className="h-3.5 w-3.5 text-muted" />
              <span>Switch engine -&gt; float64_scalar</span>
            </span>
            <Badge variant="secondary">Engine</Badge>
          </CommandItem>
          <CommandItem
            value="Switch engine float64_batch"
            onSelect={() => {
              onSetEngine("float64_batch");
              onOpenChange(false);
            }}
          >
            <span className="flex items-center gap-2">
              <Sliders className="h-3.5 w-3.5 text-muted" />
              <span>Switch engine -&gt; float64_batch</span>
            </span>
            <Badge variant="secondary">Engine</Badge>
          </CommandItem>
          <CommandItem
            value="Switch engine decimal50_reference"
            onSelect={() => {
              onSetEngine("decimal50_reference");
              onOpenChange(false);
            }}
          >
            <span className="flex items-center gap-2">
              <Sliders className="h-3.5 w-3.5 text-muted" />
              <span>Switch engine -&gt; decimal50_reference</span>
            </span>
            <Badge variant="secondary">Engine</Badge>
          </CommandItem>
          <CommandItem
            value="Reset parallel shift to 0 bp"
            onSelect={() => {
              onResetShift();
              onOpenChange(false);
            }}
          >
            <span className="flex items-center gap-2">
              <Sliders className="h-3.5 w-3.5 text-muted" />
              <span>Reset parallel shift to 0 bp</span>
            </span>
            <Badge variant="secondary">Shift</Badge>
          </CommandItem>
          <CommandItem
            value={`Switch to ${theme === "light" ? "Dark" : "Light"} theme`}
            onSelect={() => {
              onToggleTheme();
              onOpenChange(false);
            }}
          >
            <span className="flex items-center gap-2">
              {theme === "light" ? (
                <Moon className="h-3.5 w-3.5 text-muted" />
              ) : (
                <Sun className="h-3.5 w-3.5 text-muted" />
              )}
              <span>Switch to {theme === "light" ? "Dark" : "Light"} theme</span>
            </span>
            <Badge variant="secondary">Theme</Badge>
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
