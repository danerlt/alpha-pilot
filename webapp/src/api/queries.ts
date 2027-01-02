/** 页面数据 hooks —— 页面只用这里，不直接碰 services/fetch。 */
import { useQuery } from "@tanstack/react-query";
import { qk } from "./queryClient";
import {
  accountApi,
  adminApi,
  auditApi,
  commandsApi,
  decisionsApi,
  eventsApi,
  engineApi,
  healthApi,
  labApi,
  marketApi,
  ordersApi,
  onboardingApi,
  performanceApi,
  positionsApi,
  reconciliationApi,
  riskApi,
  settingsApi,
  strategyApi,
  tasksApi,
  tradesApi,
} from "./services";
import type { AttributionDim, MarketType } from "./types";

export const useRiskState = () =>
  useQuery({ queryKey: qk.risk, queryFn: riskApi.state });

export const useOnboardingSummary = () =>
  useQuery({ queryKey: qk.onboardingSummary, queryFn: onboardingApi.summary });

export const useOnboardingStatus = () =>
  useQuery({ queryKey: qk.onboardingStatus, queryFn: onboardingApi.status });

export const useReconciliationRuns = () =>
  useQuery({ queryKey: qk.reconciliationRuns, queryFn: reconciliationApi.list });

export const useUnrealizedPnl = () =>
  useQuery({ queryKey: qk.unrealizedPnl, queryFn: riskApi.unrealizedPnl });

export const useAccount = () =>
  useQuery({ queryKey: qk.account, queryFn: accountApi.overview });

export const useEquityHistory = () =>
  useQuery({ queryKey: qk.equityHistory, queryFn: accountApi.history });

export const usePositions = () =>
  useQuery({ queryKey: qk.positions, queryFn: positionsApi.list });

export const useOrders = () =>
  useQuery({ queryKey: qk.orders, queryFn: () => ordersApi.list() });

export const useTrades = () =>
  useQuery({ queryKey: qk.trades, queryFn: tradesApi.list });

export const useDecisions = () =>
  useQuery({ queryKey: qk.decisions, queryFn: decisionsApi.list });

export const useEvents = () =>
  useQuery({ queryKey: qk.events, queryFn: eventsApi.recent });

export const useMarketSymbols = () =>
  useQuery({ queryKey: qk.marketSymbols, queryFn: marketApi.symbols });

export const useKlines = (symbol: string, tf: string, marketType: MarketType, limit = 64) =>
  useQuery({
    queryKey: qk.klines(symbol, tf, marketType),
    queryFn: () => marketApi.klines(symbol, tf, limit, marketType),
  });

export const useTicker = (symbol: string, marketType: MarketType) =>
  useQuery({
    queryKey: qk.ticker(symbol, marketType),
    queryFn: () => marketApi.ticker(symbol, marketType),
  });

export const usePerformanceSummary = () =>
  useQuery({ queryKey: qk.perfSummary, queryFn: performanceApi.summary });

export const usePerformanceMonthly = () =>
  useQuery({ queryKey: qk.perfMonthly, queryFn: performanceApi.monthly });

export const useAttribution = (dim: AttributionDim) =>
  useQuery({
    queryKey: qk.perfAttribution(dim),
    queryFn: () => performanceApi.attribution(dim),
  });

export const useStrategies = () =>
  useQuery({ queryKey: qk.strategies, queryFn: strategyApi.list });

export const useHardLimits = () =>
  useQuery({ queryKey: qk.hardLimits, queryFn: strategyApi.hardLimits });

export const useRiskLimits = () =>
  useQuery({ queryKey: qk.riskLimits, queryFn: strategyApi.riskLimits });

export const useKillSwitch = () =>
  useQuery({
    queryKey: qk.killSwitch,
    queryFn: commandsApi.killSwitch,
    refetchInterval: 10_000,
    retry: 1,
  });

export const useHealth = () =>
  useQuery({
    queryKey: qk.health,
    queryFn: healthApi.get,
    refetchInterval: 10_000,
    retry: 1,
  });

export const useEngineHeartbeat = () =>
  useQuery({
    queryKey: qk.engineHeartbeat,
    queryFn: engineApi.heartbeat,
    refetchInterval: () => (typeof document !== "undefined" && document.visibilityState === "hidden" ? false : 5_000),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    staleTime: 0,
    retry: 1,
  });

export const useTask = (taskId: string | null) =>
  useQuery({
    queryKey: qk.task(taskId ?? ""),
    queryFn: () => tasksApi.get(taskId!),
    enabled: Boolean(taskId),
    refetchInterval: (q) => {
      const status = q.state.data?.status?.toLowerCase() ?? "";
      if (status === "completed" || status === "partial" || status === "success" || status === "failed") {
        return false;
      }
      return 1000;
    },
  });

export const useSymbolConfigs = () =>
  useQuery({ queryKey: qk.symbolConfigs, queryFn: strategyApi.symbolConfigs });

export const useLabCandidates = () =>
  useQuery({ queryKey: qk.labCandidates, queryFn: labApi.candidates });

export const useLabHistory = () =>
  useQuery({ queryKey: qk.labHistory, queryFn: labApi.history });

export const useLabLearningRecords = () =>
  useQuery({ queryKey: qk.labLearningRecords, queryFn: () => labApi.learningRecords({ limit: 50 }) });

export const useLabVersions = () =>
  useQuery({ queryKey: qk.labVersions, queryFn: () => labApi.versions() });

export const useLabActiveVersions = () =>
  useQuery({ queryKey: qk.labActiveVersions, queryFn: labApi.activeVersions });

export const useLabEvolutionStatus = () =>
  useQuery({ queryKey: qk.labEvolution, queryFn: labApi.evolutionStatus });

export const useLabBacktests = () =>
  useQuery({ queryKey: qk.labBacktests, queryFn: labApi.backtests });

export const useAuditLogs = () =>
  useQuery({ queryKey: qk.auditLogs, queryFn: auditApi.logs });

export const useReports = () =>
  useQuery({ queryKey: qk.reports, queryFn: auditApi.reports });

export const useUsers = () =>
  useQuery({ queryKey: qk.users, queryFn: adminApi.users });

export const usePermissions = () =>
  useQuery({ queryKey: qk.permissions, queryFn: adminApi.permissions });

export const useExchangeSettings = () =>
  useQuery({ queryKey: qk.settingsExchange, queryFn: settingsApi.getExchange });

export const useLlmSettings = () =>
  useQuery({ queryKey: qk.settingsLlm, queryFn: settingsApi.getLlm });

export const useNotificationSettings = () =>
  useQuery({ queryKey: qk.settingsNotify, queryFn: settingsApi.getNotifications });
