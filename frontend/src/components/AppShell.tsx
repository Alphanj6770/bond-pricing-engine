import { Command, Moon, Radio, Scale, Sun } from "lucide-react";
import { SideNav } from "@/components/SideNav";
import { SyntheticDataBanner } from "@/components/SyntheticDataBanner";
import {
  Alert,
  AlertDescription,
  Badge,
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Separator,
  Switch,
} from "@/components/ui";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import { engineLabel } from "@/lib/format";

export function AppShell({
  apiConnected,
  totalBonds,
  errorBonds,
  verifyPassCount,
  verifyFailCount,
  onOpenCommandPalette,
  onOpenParityCompare,
  children,
}: {
  apiConnected: boolean;
  totalBonds?: number;
  errorBonds?: number;
  verifyPassCount?: number;
  verifyFailCount?: number;
  onOpenCommandPalette: () => void;
  onOpenParityCompare: () => void;
  children: React.ReactNode;
}) {
  const {
    session,
    snapshotId,
    valuationDate,
    dataSource,
    activeScreen,
    setActiveScreen,
    engine,
    shiftBp,
    settlementDate,
    theme,
    toggleTheme,
  } = useWorkbenchStore();

  return (
    <div className="h-screen flex flex-col bg-bg text-text overflow-hidden">
      <SyntheticDataBanner snapshotId={snapshotId} dataSource={dataSource} />
      <div className="flex-1 flex min-h-0">
        <SideNav
          activeScreen={activeScreen}
          onSelect={setActiveScreen}
          totalBonds={totalBonds}
          errorBonds={errorBonds}
          verifyPassCount={verifyPassCount}
          verifyFailCount={verifyFailCount}
        />
        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          <header className="h-11 shrink-0 border-b bg-surface px-4 flex items-center justify-between gap-4">
            <div className="flex items-center gap-2 text-xs min-w-0 overflow-x-auto">
              <Popover>
                <PopoverTrigger asChild>
                  <button type="button" className="shrink-0">
                    <Badge
                      variant={apiConnected ? "ok" : "warn"}
                      className="cursor-pointer hover:opacity-85"
                    >
                      <Radio className="h-3 w-3" />
                      <span>{apiConnected ? "API live" : "Static results/"}</span>
                    </Badge>
                  </button>
                </PopoverTrigger>
                <PopoverContent align="start" className="w-80 space-y-2.5">
                  <div className="font-semibold text-xs">
                    {apiConnected ? "Live bondforge API Wrapper" : "Offline Static Fallback"}
                  </div>
                  <div className="space-y-1 font-mono text-[11px] text-muted">
                    <div>session: {session ?? "none (static)"}</div>
                    <div>snapshot_id: {snapshotId}</div>
                    <div>valuation_date: {valuationDate}</div>
                    <div>upload limit: 64 MB (100k bonds guard)</div>
                  </div>
                  <Separator />
                  <div className="text-[11px] text-muted">
                    Wired endpoints:{" "}
                    <span className="font-mono text-text">
                      /api/load, /api/price, /api/explain, /api/risk, /api/verify, /api/elasticity, /api/curve, /api/results/*
                    </span>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    className="w-full"
                    onClick={onOpenParityCompare}
                  >
                    <Scale className="h-3.5 w-3.5 text-accent" />
                    <span>Run 3-Engine Parity Check</span>
                  </Button>
                </PopoverContent>
              </Popover>

              <Separator orientation="vertical" />

              <Badge variant="secondary" className="shrink-0">
                snapshot: {snapshotId}
              </Badge>
              <Badge variant="secondary" className="shrink-0">
                val: {valuationDate}
              </Badge>
              {settlementDate && (
                <Badge variant="warn" className="shrink-0">
                  settle override: {settlementDate}
                </Badge>
              )}
              <Badge variant="accent" className="shrink-0">
                {engineLabel(engine)}
              </Badge>
              <Badge variant={shiftBp === 0 ? "secondary" : "warn"} className="shrink-0">
                shift: {shiftBp >= 0 ? `+${shiftBp}` : shiftBp} bp
              </Badge>
            </div>

            <div className="flex items-center gap-3 shrink-0">
              <Button
                size="sm"
                variant="secondary"
                onClick={onOpenCommandPalette}
                className="h-7 px-2.5 text-xs gap-2"
              >
                <Command className="h-3 w-3 text-muted" />
                <span>Jump / Search</span>
                <kbd className="font-mono text-[10px] px-1 py-0.5 rounded border bg-[var(--surface-alt)] text-muted">
                  ⌘K
                </kbd>
              </Button>

              <Separator orientation="vertical" />

              <label className="flex items-center gap-1.5 cursor-pointer text-xs text-muted">
                <Sun className="h-3.5 w-3.5" />
                <Switch
                  checked={theme === "dark"}
                  onCheckedChange={toggleTheme}
                  aria-label="Toggle dark mode"
                />
                <Moon className="h-3.5 w-3.5" />
              </label>
            </div>
          </header>
          <main className="flex-1 overflow-y-auto p-4 space-y-3">
            {!apiConnected && (
              <Alert variant="warn">
                <AlertDescription className="mt-0 text-text">
                  API server is offline — viewing saved <span className="font-mono">results/</span> mock artifacts (not live session calculations).
                </AlertDescription>
              </Alert>
            )}
            {children}
          </main>
        </div>
      </div>
    </div>
  );
}
