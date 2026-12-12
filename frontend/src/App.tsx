import { useMemo, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { PortfolioTable } from "@/components/PortfolioTable";
import { BondInspector } from "@/components/BondInspector";
import { CommandPalette } from "@/components/CommandPalette";
import { EngineParityDialog } from "@/components/EngineParityDialog";
import { Badge, TooltipProvider } from "@/components/ui";
import { InputsScreen } from "@/screens/InputsScreen";
import { CurveScenariosScreen } from "@/screens/CurveScenariosScreen";
import { VerifyScreen, verificationOutcome } from "@/screens/VerifyScreen";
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
import { engineLabel } from "@/lib/format";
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
    engine,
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
  const bundled = healthQuery.data === false && !session && !loadSample.isError;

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

  const activePrices = bundled ? STATIC_PRICES : apiConnected ? pricesQuery.data ?? [] : [];
  const activeRisk = bundled ? STATIC_RISK : apiConnected ? riskQuery.data?.risk ?? [] : [];
  const activeScenarios = bundled ? STATIC_SCENARIOS : apiConnected ? riskQuery.data?.scenarios ?? [] : [];
  const activeCurves = bundled ? buildStaticCurves() : apiConnected ? curvesQuery.data?.curves ?? [] : [];
  const activeVerify = bundled ? STATIC_VERIFY : apiConnected ? verifyQuery.data ?? null : null;
  const activeElasticity = bundled ? STATIC_ELASTICITY : apiConnected && hasDemand ? elasticityQuery.data ?? null : null;
  const activeExplain = bundled && selectedBondId
    ? buildStaticExplain(selectedBondId)
    : apiConnected ? explainQuery.data ?? null : null;

  const activeBenchmark = bundled ? STATIC_BENCHMARK : apiConnected ? results.benchmark.data ?? null : null;
  const activeMontecarlo = bundled ? STATIC_MONTECARLO : apiConnected ? results.montecarlo.data ?? null : null;
  const activeOracle = bundled ? STATIC_ORACLE_MATRIX : apiConnected ? results.oracle.data ?? null : null;
  const evidenceQuery = results[evidenceTab];
  const priceContext = activePrices.find((r): r is PricedRow => r.status === "OK");
  const riskContext = riskQuery.data;
  const priceError = extractError(loadSample.error || pricesQuery.error);
  const riskError = extractError(riskQuery.error || curvesQuery.error);
  const verifyError = extractError(loadSample.error || verifyQuery.error);

  const okBondIds = useMemo(
    () => activePrices.filter((r): r is PricedRow => r.status === "OK").map((r) => r.bond_id),
    [activePrices]
  );

  const errorBondsCount = activePrices.filter((r) => r.status !== "OK").length;

  return (
    <AppShell
      apiConnected={apiConnected}
      totalBonds={activePrices.length}
      errorBonds={errorBondsCount}
      bundled={bundled}
      verifyOutcome={activeVerify && !verifyError ? verificationOutcome(activeVerify) : undefined}
      onOpenCommandPalette={() => setCmdOpen(true)}
      onOpenParityCompare={() => setParityOpen(true)}
    >
      {activeScreen === "inputs" && (
        <InputsScreen
          apiConnected={apiConnected}
          bundled={bundled}
          sessionInfo={sessionInfo}
          loading={loadSample.isPending || loadCustom.isPending}
          error={extractError(loadCustom.error || loadSample.error)}
          onLoadSample={() => loadSample.mutate()}
          onLoadCustom={(payload) => loadCustom.mutate(payload)}
          onGoPortfolio={() => setActiveScreen("portfolio")}
        />
      )}

      {activeScreen === "portfolio" && (priceContext || (apiConnected && session && !priceError)) && (
        <CalculationContext
          session={bundled ? null : session}
          settlement={bundled ? null : settlementDate}
          shift={priceContext?.shift_bp ?? shiftBp}
          engine={engineLabel(priceContext?.engine ?? engine)}
        />
      )}
      {activeScreen === "portfolio" && (
        <PortfolioTable
          rows={activePrices}
          riskRows={activeRisk}
          bundled={bundled}
          loading={healthQuery.isPending || Boolean(apiConnected && !priceError && (!session || pricesQuery.isFetching))}
          error={priceError ?? extractError(riskQuery.error)}
          onGoInputs={() => setActiveScreen("inputs")}
          onOpenParityCompare={() => setParityOpen(true)}
        />
      )}

      {activeScreen === "curve" && (bundled || (apiConnected && riskContext && !riskError)) && (
        <CalculationContext
          session={bundled ? null : session}
          settlement={bundled ? null : riskContext?.settlement_date ?? null}
          shift={bundled ? 0 : riskContext?.shift_bp ?? 0}
          engine="Float64 scalar"
        />
      )}
      {activeScreen === "curve" && (
        <CurveScenariosScreen
          curves={activeCurves}
          priceRows={activePrices}
          riskRows={activeRisk}
          scenarios={activeScenarios}
          shiftBp={bundled ? 0 : shiftBp}
          onShiftBpChange={apiConnected ? setShiftBp : undefined}
          loading={curvesQuery.isFetching || riskQuery.isFetching}
          error={riskError ?? (riskContext?.errors[0] ? { ...riskContext.errors[0], field: null } : null)}
        />
      )}

      {activeScreen === "verify" && activeVerify && !verifyError && (
        <CalculationContext
          session={bundled ? null : session}
          settlement={activeVerify.scope.settlement_date}
          shift={activeVerify.scope.shift_bp}
          engine="Scalar, Decimal reference, batch"
        />
      )}
      {activeScreen === "verify" && (
        <VerifyScreen
          report={activeVerify}
          bundled={bundled}
          loading={verifyQuery.isFetching}
          error={verifyError}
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
          bundled={bundled}
          error={extractError(evidenceQuery.error)}
          loading={healthQuery.isPending || evidenceQuery.isFetching}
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

function CalculationContext({ session, settlement, shift, engine }: {
  session: string | null;
  settlement: string | null;
  shift: number;
  engine: string;
}) {
  return (
    <div aria-label="Calculation context" className="flex flex-wrap gap-2">
      <Badge variant="secondary">Session {session ?? "bundled sample"}</Badge>
      <Badge variant="secondary">Settlement {settlement ?? "per bond"}</Badge>
      <Badge variant="secondary">Shift {shift > 0 ? "+" : ""}{shift} bp</Badge>
      <Badge variant="secondary">{engine}</Badge>
    </div>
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
