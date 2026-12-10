import { create } from "zustand";
import type { Engine, LoadSessionResponse, ScreenId } from "@/types/bondforge";

interface WorkbenchState {
  session: string | null;
  sessionInfo: LoadSessionResponse | null;
  snapshotId: string;
  valuationDate: string;
  dataSource: string | null;
  hasDemand: boolean;
  activeScreen: ScreenId;
  selectedBondId: string | null;
  engine: Engine;
  shiftBp: number;
  settlementDate: string | null;
  theme: "light" | "dark";
  statusFilter: "ALL" | "OK" | "ERROR" | "MATURED";
  searchQuery: string;
  setSessionFromResponse: (res: LoadSessionResponse) => void;
  setDataSource: (dataSource: string | null) => void;
  setActiveScreen: (screen: ScreenId) => void;
  setSelectedBondId: (bondId: string | null) => void;
  setEngine: (engine: Engine) => void;
  setShiftBp: (shiftBp: number) => void;
  setSettlementDate: (d: string | null) => void;
  toggleTheme: () => void;
  setStatusFilter: (filter: "ALL" | "OK" | "ERROR" | "MATURED") => void;
  setSearchQuery: (q: string) => void;
}

export const useWorkbenchStore = create<WorkbenchState>((set) => ({
  session: null,
  sessionInfo: null,
  snapshotId: "synthetic-2026-12-10-close",
  valuationDate: "2026-12-10",
  dataSource: "synthetic_exogenous_beta_-1.5",
  hasDemand: true,
  activeScreen: "portfolio",
  selectedBondId: null,
  engine: "float64_scalar",
  shiftBp: 0,
  settlementDate: null,
  theme: "light",
  statusFilter: "ALL",
  searchQuery: "",
  setSessionFromResponse: (res) =>
    set({
      session: res.session_id,
      sessionInfo: res,
      snapshotId: res.snapshot_id,
      valuationDate: res.valuation_date,
      hasDemand: res.has_demand,
      selectedBondId: null,
      settlementDate: null,
    }),
  setDataSource: (dataSource) => set({ dataSource }),
  setActiveScreen: (activeScreen) => set({ activeScreen }),
  setSelectedBondId: (selectedBondId) => set({ selectedBondId }),
  setEngine: (engine) => set({ engine }),
  setShiftBp: (shiftBp) => set({ shiftBp }),
  setSettlementDate: (settlementDate) => set({ settlementDate }),
  toggleTheme: () =>
    set((s) => {
      const next = s.theme === "light" ? "dark" : "light";
      if (typeof document !== "undefined") {
        document.documentElement.classList.toggle("dark", next === "dark");
      }
      return { theme: next };
    }),
  setStatusFilter: (statusFilter) => set({ statusFilter }),
  setSearchQuery: (searchQuery) => set({ searchQuery }),
}));
