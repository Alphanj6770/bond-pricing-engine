import {
  Activity,
  CheckCircle2,
  FileSpreadsheet,
  FolderInput,
  LineChart,
  TrendingDown,
} from "lucide-react";
import { Badge } from "@/components/ui";
import { cn } from "@/lib/utils";
import type { ScreenId } from "@/types/bondforge";

const NAV_GROUPS: {
  heading: string;
  items: {
    id: ScreenId;
    label: string;
    hint: string;
    icon: React.ComponentType<{ className?: string }>;
  }[];
}[] = [
  {
    heading: "Workbench",
    items: [
      { id: "inputs", label: "Inputs", hint: "Upload / sample", icon: FolderInput },
      { id: "portfolio", label: "Portfolio", hint: "Prices & inspector", icon: FileSpreadsheet },
      { id: "curve", label: "Curve & Scenarios", hint: "Nodes, Taylor & shift", icon: LineChart },
    ],
  },
  {
    heading: "Assurance & Economics",
    items: [
      { id: "verify", label: "Verification", hint: "Invariants & oracle", icon: CheckCircle2 },
      { id: "elasticity", label: "Demand Elasticity", hint: "OLS-HC3 & bridges", icon: TrendingDown },
      { id: "evidence", label: "Evidence", hint: "Benchmark & MC", icon: Activity },
    ],
  },
];

export function SideNav({
  activeScreen,
  onSelect,
  totalBonds = 0,
  errorBonds = 0,
  verifyPassCount,
  verifyFailCount,
}: {
  activeScreen: ScreenId;
  onSelect: (id: ScreenId) => void;
  totalBonds?: number;
  errorBonds?: number;
  verifyPassCount?: number;
  verifyFailCount?: number;
}) {
  return (
    <aside className="w-60 shrink-0 border-r bg-surface flex flex-col justify-between select-none">
      <div className="p-3 space-y-4 overflow-y-auto">
        <div className="px-2 pb-2.5 border-b flex items-center justify-between">
          <div>
            <div className="text-sm font-semibold tracking-tight text-text">bondforge</div>
            <div className="text-[11px] text-muted">Fixed-Income Workbench</div>
          </div>
          <Badge variant="secondary">v0.1</Badge>
        </div>

        {NAV_GROUPS.map((group) => (
          <div key={group.heading} className="space-y-1">
            <div className="px-2 text-[10px] font-semibold uppercase tracking-wider text-muted">
              {group.heading}
            </div>
            <nav className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = activeScreen === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => onSelect(item.id)}
                    className={cn(
                      "w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded text-left transition-colors border",
                      active
                        ? "bg-[var(--accent-tint)] border-accent text-text"
                        : "border-transparent text-muted hover:text-text hover:bg-[var(--surface-alt)]"
                    )}
                  >
                    <div className="flex items-start gap-2.5 min-w-0">
                      <Icon
                        className={cn(
                          "h-4 w-4 mt-0.5 shrink-0",
                          active ? "text-accent" : "text-muted"
                        )}
                      />
                      <div className="min-w-0">
                        <div className="text-xs font-medium leading-tight truncate">
                          {item.label}
                        </div>
                        <div className="text-[11px] text-muted leading-tight mt-0.5 truncate">
                          {item.hint}
                        </div>
                      </div>
                    </div>
                    {item.id === "portfolio" && totalBonds > 0 && (
                      <div className="flex items-center gap-1 shrink-0">
                        <Badge variant="secondary" className="text-[10px] px-1">
                          {totalBonds}
                        </Badge>
                        {errorBonds > 0 && (
                          <Badge variant="bad" className="text-[10px] px-1">
                            {errorBonds}
                          </Badge>
                        )}
                      </div>
                    )}
                    {item.id === "verify" && verifyPassCount !== undefined && (
                      <Badge
                        variant={verifyFailCount && verifyFailCount > 0 ? "bad" : "ok"}
                        className="text-[10px] px-1 shrink-0"
                      >
                        {verifyFailCount && verifyFailCount > 0
                          ? `${verifyFailCount} FAIL`
                          : `${verifyPassCount} PASS`}
                      </Badge>
                    )}
                  </button>
                );
              })}
            </nav>
          </div>
        ))}
      </div>

      <div className="p-3 border-t text-[11px] text-muted space-y-1.5 bg-[var(--surface-alt)]/40">
        <div className="font-medium text-text">Inspection Tip</div>
        <div>Click any priced row or chart point to open the hand-trace drawer.</div>
      </div>
    </aside>
  );
}
