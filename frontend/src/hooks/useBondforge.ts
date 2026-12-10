import { useEffect } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  BondforgeApiError,
  checkApiHealth,
  fetchBenchmarkResult,
  fetchCurves,
  fetchElasticity,
  fetchExplain,
  fetchMontecarloResult,
  fetchOracleMatrixCsv,
  fetchPrices,
  fetchRisk,
  fetchVerify,
  loadCustomSessionRaw,
  loadSampleSession,
} from "@/api/client";
import { toApiEngine } from "@/lib/format";
import { useWorkbenchStore } from "@/store/useWorkbenchStore";
import type { ApiError } from "@/types/bondforge";

export function extractError(err: unknown): ApiError | Error | null {
  if (!err) return null;
  if (err instanceof BondforgeApiError) return err.apiError;
  if (err instanceof Error) return err;
  return new Error(String(err));
}

export function useApiHealth() {
  return useQuery({
    queryKey: ["api", "health"],
    queryFn: checkApiHealth,
    refetchInterval: 15_000,
  });
}

export function useLoadSession(apiConnected: boolean) {
  const session = useWorkbenchStore((s) => s.session);
  const setSessionFromResponse = useWorkbenchStore((s) => s.setSessionFromResponse);

  const loadSample = useMutation({
    mutationFn: loadSampleSession,
    onSuccess: setSessionFromResponse,
  });

  const loadCustom = useMutation({
    mutationFn: loadCustomSessionRaw,
    onSuccess: setSessionFromResponse,
  });

  useEffect(() => {
    if (apiConnected && !session && !loadSample.isPending && !loadSample.isError) {
      loadSample.mutate();
    }
  }, [apiConnected, session, loadSample]);

  return { loadSample, loadCustom };
}

export function usePrices(apiConnected: boolean) {
  const session = useWorkbenchStore((s) => s.session);
  const engine = useWorkbenchStore((s) => s.engine);
  const shiftBp = useWorkbenchStore((s) => s.shiftBp);
  const settlementDate = useWorkbenchStore((s) => s.settlementDate);

  return useQuery({
    queryKey: [session, "price", { engine, shiftBp, settlementDate }],
    queryFn: () =>
      fetchPrices({
        session: session!,
        engine: toApiEngine(engine),
        shift_bp: shiftBp,
        settlement_date: settlementDate ?? undefined,
        audit: engine !== "decimal50_reference",
      }),
    enabled: Boolean(apiConnected && session),
  });
}

export function useRisk(apiConnected: boolean) {
  const session = useWorkbenchStore((s) => s.session);
  const shiftBp = useWorkbenchStore((s) => s.shiftBp);
  const settlementDate = useWorkbenchStore((s) => s.settlementDate);

  return useQuery({
    queryKey: [session, "risk", { shiftBp, settlementDate }],
    queryFn: () =>
      fetchRisk({
        session: session!,
        shift_bp: shiftBp,
        settlement_date: settlementDate ?? undefined,
      }),
    enabled: Boolean(apiConnected && session),
  });
}

export function useCurves(apiConnected: boolean) {
  const session = useWorkbenchStore((s) => s.session);
  return useQuery({
    queryKey: [session, "curve"],
    queryFn: () => fetchCurves(session!),
    enabled: Boolean(apiConnected && session),
  });
}

export function useExplain(apiConnected: boolean) {
  const session = useWorkbenchStore((s) => s.session);
  const selectedBondId = useWorkbenchStore((s) => s.selectedBondId);
  const shiftBp = useWorkbenchStore((s) => s.shiftBp);
  const settlementDate = useWorkbenchStore((s) => s.settlementDate);

  return useQuery({
    queryKey: [session, "explain", { bondId: selectedBondId, shiftBp, settlementDate }],
    queryFn: () => fetchExplain(session!, selectedBondId!, shiftBp, settlementDate),
    enabled: Boolean(apiConnected && session && selectedBondId),
  });
}

export function useVerify(apiConnected: boolean, enabled: boolean) {
  const session = useWorkbenchStore((s) => s.session);
  const settlementDate = useWorkbenchStore((s) => s.settlementDate);

  return useQuery({
    queryKey: [session, "verify", { settlementDate }],
    queryFn: () => fetchVerify(session!, settlementDate),
    enabled: Boolean(apiConnected && session && enabled),
  });
}

export function useElasticity(
  apiConnected: boolean,
  controls: string[],
  enabled: boolean
) {
  const session = useWorkbenchStore((s) => s.session);
  const hasDemand = useWorkbenchStore((s) => s.hasDemand);
  const shiftBp = useWorkbenchStore((s) => s.shiftBp);
  const settlementDate = useWorkbenchStore((s) => s.settlementDate);
  const setDataSource = useWorkbenchStore((s) => s.setDataSource);

  const query = useQuery({
    queryKey: [session, "elasticity", { controls, shiftBp, settlementDate }],
    queryFn: () => fetchElasticity(session!, controls, shiftBp, settlementDate),
    enabled: Boolean(apiConnected && session && hasDemand && enabled),
  });

  useEffect(() => {
    if (query.data?.data_source) {
      setDataSource(query.data.data_source);
    }
  }, [query.data, setDataSource]);

  return query;
}

export function useResults(apiConnected: boolean, enabled: boolean) {
  const benchmark = useQuery({
    queryKey: ["static", "results", "benchmark"],
    queryFn: fetchBenchmarkResult,
    enabled: apiConnected && enabled,
  });
  const montecarlo = useQuery({
    queryKey: ["static", "results", "montecarlo"],
    queryFn: fetchMontecarloResult,
    enabled: apiConnected && enabled,
  });
  const oracle = useQuery({
    queryKey: ["static", "results", "oracle_matrix"],
    queryFn: fetchOracleMatrixCsv,
    enabled: apiConnected && enabled,
  });
  return { benchmark, montecarlo, oracle };
}
