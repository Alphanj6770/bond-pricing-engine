import { useMemo, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { PortfolioTable } from "@/components/PortfolioTable";
import { BondInspector } from "@/components/BondInspector";
import { CommandPalette } from "@/components/CommandPalette";
import { EngineParityDialog } from "@/components/EngineParityDialog";
import { TooltipProvider } from "@/components/ui";
import { InputsScreen } from "@/screens/InputsScreen";
import { CurveScenariosScreen } from "@/screens/CurveScenariosScreen";
import { VerifyScreen } from "@/screens/VerifyScreen";
import { ElasticityScreen } from "@/screens/ElasticityScreen";
import { EvidenceScreen } from "@/screens/EvidenceScreen";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import {
  extractError,
  useApiHealth,
  useCurves,
  useElasticity,
  useExplain,
  useLoadSession,
  usePrices,
  useResults,
  useRisk,
  useVerify,
} from "@/hooks/useBondforge";
import {
  buildStaticCurves,
  buildStaticExplain,
  STATIC_BENCHMARK,
  STATIC_ELASTICITY,
  STATIC_MONTECARLO,
  STATIC_ORACLE_MATRIX,
  STATIC_PRICES,
  STATIC_RISK,
  STATIC_SCENARIOS,
  STATIC_VERIFY,
} from "@/mocks/staticData";
import type { PricedRow } from "@/types/bondforge";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: 10_000,
    },
  },
});

function Workbench() {
  const {
    session,
    sessionInfo,
    hasDemand,
    activeScreen,
    setActiveScreen,
    selectedBondId,
    setSelectedBondId,
    setEngine,
    shiftBp,
    setShiftBp,
    settlementDate,
    theme,
    toggleTheme,
  } = useWorkbenchStore();

  const [elasticityControls, setElasticityControls] = useState<string[]>([
    "market_rate",
    "liquidity_score",
  ]);
  const [evidenceTab, setEvidenceTab] = useState<"benchmark" | "montecarlo" | "oracle">(
    "benchmark"
  );
  const [cmdOpen, setCmdOpen] = useState(false);
  const [parityOpen, setParityOpen] = useState(false);

  const healthQuery = useApiHealth();
  const apiConnected = Boolean(healthQuery.data);
  const { loadSample, loadCustom } = useLoadSession(apiConnected);

  const pricesQuery = usePrices(apiConnected);
  const riskQuery = useRisk(apiConnected);
  const curvesQuery = useCurves(apiConnected);
  const explainQuery = useExplain(apiConnected);
  const verifyQuery = useVerify(apiConnected, activeScreen === "verify");
  const elasticityQuery = useElasticity(
    apiConnected,
    elasticityControls,
    activeScreen === "elasticity"
  );
  const results = useResults(apiConnected, activeScreen === "evidence");

  const activePrices = apiConnected ? (pricesQuery.data ?? []) : STATIC_PRICES;
  const activeRisk = apiConnected ? (riskQuery.data?.risk ?? []) : STATIC_RISK;
  const activeScenarios = apiConnected ? (riskQuery.data?.scenarios ?? []) : STATIC_SCENARIOS;
  const activeCurves =
    apiConnected && session
      ? (curvesQuery.data?.curves ?? [])
      : !apiConnected
        ? buildStaticCurves()
        : [];
  const activeVerify = apiConnected && session ? (verifyQuery.data ?? []) : !apiConnected ? STATIC_VERIFY : [];
  const activeElasticity =
    apiConnected && session
      ? hasDemand
        ? (elasticityQuery.data ?? null)
        : null
      : !apiConnected
        ? STATIC_ELASTICITY
        : null;
  const activeExplain =
    selectedBondId === null
      ? null
      : apiConnected && session
        ? (explainQuery.data ?? null)
        : !apiConnected
          ? buildStaticExplain(selectedBondId)
          : null;

  const activeBenchmark = apiConnected
    ? (results.benchmark.data ?? null)
    : STATIC_BENCHMARK;
  const activeMontecarlo = apiConnected
    ? (results.montecarlo.data ?? null)
    : STATIC_MONTECARLO;
  const activeOracle = apiConnected
    ? (results.oracle.data ?? null)
    : STATIC_ORACLE_MATRIX;

  const okBondIds = useMemo(
    () => activePrices.filter((r): r is PricedRow => r.status === "OK").map((r) => r.bond_id),
    [activePrices]
  );

  const verifyPassCount =
    activeVerify.length > 0 ? activeVerify.filter((c) => c.status === "PASS").length : undefined;
  const verifyFailCount =
    activeVerify.length > 0 ? activeVerify.filter((c) => c.status === "FAIL").length : undefined;
  const errorBondsCount = activePrices.filter((r) => r.status !== "OK").length;

  return (
    <AppShell
      apiConnected={apiConnected}
      totalBonds={activePrices.length}
      errorBonds={errorBondsCount}
      verifyPassCount={verifyPassCount}
      verifyFailCount={verifyFailCount}
      onOpenCommandPalette={() => setCmdOpen(true)}
      onOpenParityCompare={() => setParityOpen(true)}
    >
      {activeScreen === "inputs" && (
        <InputsScreen
          apiConnected={apiConnected}
          sessionInfo={sessionInfo}
          loading={loadSample.isPending || loadCustom.isPending}
          error={extractError(loadSample.error || loadCustom.error)}
          onLoadSample={() => loadSample.mutate()}
          onLoadCustom={(payload) => loadCustom.mutate(payload)}
          onGoPortfolio={() => setActiveScreen("portfolio")}
        />
      )}

      {activeScreen === "portfolio" && (
        <PortfolioTable
          rows={activePrices}
          riskRows={activeRisk}
          loading={Boolean(apiConnected && (!session || pricesQuery.isFetching))}
          error={extractError(loadSample.error || pricesQuery.error)}
          onGoInputs={() => setActiveScreen("inputs")}
          onOpenParityCompare={() => setParityOpen(true)}
        />
      )}

      {activeScreen === "curve" && (
        <CurveScenariosScreen
          curves={activeCurves}
          priceRows={activePrices}
          riskRows={activeRisk}
          scenarios={activeScenarios}
          shiftBp={shiftBp}
          onShiftBpChange={setShiftBp}
          loading={curvesQuery.isFetching || riskQuery.isFetching}
          error={extractError(riskQuery.error || curvesQuery.error)}
        />
      )}

      {activeScreen === "verify" && (
        <VerifyScreen
          checks={activeVerify}
          loading={verifyQuery.isFetching}
          error={extractError(verifyQuery.error)}
          onRefresh={apiConnected && session ? () => void verifyQuery.refetch() : undefined}
          onOpenOracle={() => {
            setEvidenceTab("oracle");
            setActiveScreen("evidence");
          }}
        />
      )}

      {activeScreen === "elasticity" && (
        <ElasticityScreen
          report={activeElasticity}
          loading={elasticityQuery.isFetching}
          error={extractError(elasticityQuery.error)}
          hasDemand={apiConnected ? hasDemand : true}
          onRunElasticity={
            apiConnected && session ? (controls) => setElasticityControls(controls) : undefined
          }
        />
      )}

      {activeScreen === "evidence" && (
        <EvidenceScreen
          activeTab={evidenceTab}
          onTabChange={setEvidenceTab}
          benchmark={activeBenchmark}
          montecarlo={activeMontecarlo}
          oracleMatrix={activeOracle}
        />
      )}

      <BondInspector
        open={selectedBondId !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedBondId(null);
        }}
        explain={activeExplain}
        okBondIds={okBondIds}
        onSelectBond={setSelectedBondId}
        loading={Boolean(apiConnected && session && explainQuery.isFetching)}
        error={extractError(explainQuery.error)}
      />

      <CommandPalette
        open={cmdOpen}
        onOpenChange={setCmdOpen}
        priceRows={activePrices}
        onSelectScreen={setActiveScreen}
        onSelectBond={setSelectedBondId}
        onSetEngine={setEngine}
        onResetShift={() => setShiftBp(0)}
        onToggleTheme={toggleTheme}
        onOpenParityCompare={() => setParityOpen(true)}
        theme={theme}
      />

      <EngineParityDialog
        open={parityOpen}
        onOpenChange={setParityOpen}
        session={session}
        shiftBp={shiftBp}
        settlementDate={settlementDate ?? undefined}
        apiConnected={apiConnected}
      />
    </AppShell>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={180}>
        <Workbench />
      </TooltipProvider>
    </QueryClientProvider>
  );
}
