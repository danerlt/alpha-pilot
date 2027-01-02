/**
 * API service 层 —— 页面只 import 这里，唯一一条真实 fetch 路径。
 * 无后端时由 MSW 在网络层拦截（见 mocks/handlers.ts），业务代码不感知。
 * 路径契约见 handoff/03 与 docs/webapp前端架构.md §3。
 */
import { http } from "./client";
import { envelopeToEventItem, type BackendEnvelope } from "./stream";
import { setWsToken } from "./tokenStore";
import {
  fromWireAccount,
  fromWireAttribution,
  fromWireAuditLog,
  fromWireReport,
  type WireAgentHistoryItem,
  type WireAuditLog,
  type WireReport,
  fromWireMonthly,
  fromWireOrder,
  fromWirePerfSummary,
  fromWireRiskLimits,
  fromWireRiskLimitsRaw,
  fromWireDecision,
  fromWireDecisionDetail,
  fromWireExchangeSettings,
  fromWireExchangeTest,
  fromWireKline,
  fromWireLabActiveVersions,
  fromWireLabCandidate,
  fromWireLabEvolutionStatus,
  fromWireLabHistory,
  fromWireLabLearningRecord,
  fromWireLabVersion,
  fromWireLlmSettings,
  fromWireLlmTest,
  fromWireNotificationSettings,
  fromWireMarketSymbol,
  fromWirePosition,
  fromWirePrecheck,
  fromWireRiskState,
  fromWireRoles,
  fromWireTicker,
  fromWireTrade,
  fromWireUser,
  fromWireOrderCancel,
  fromWireTaskStatus,
  fromWireKillSwitch,
  fromWireHealth,
  fromWireEngineHeartbeat,
  type WireAccount,
  type WireAttribution,
  type WireCatchup,
  type WireDecision,
  type WireDecisionDetail,
  type WireExchangeSettings,
  type WireExchangeTest,
  type WireKline,
  type WireLabActiveVersions,
  type WireLabCandidate,
  type WireLabEvolutionStatus,
  type WireLabHistory,
  type WireLabLearningRecord,
  type WireLabVersion,
  type WireLlmSettings,
  type WireLlmTest,
  type WireLogin,
  type WireMarketSymbol,
  type WireMonthlyPnl,
  type WireNotificationSettings,
  type WireOrder,
  type WirePerfSummary,
  type WirePosition,
  type WirePrecheck,
  type WireRiskLimits,
  type WireRiskState,
  type WireRoles,
  type WireTicker,
  type WireTrade,
  type WireUser,
  type WireOrderCancel,
  type WireEmergencyStopAccepted,
  type WireTaskStatus,
  type WireKillSwitch,
  type WireHealth,
  type WireEngineHeartbeat,
} from "./wire";
import type {
  AccountSnapshot,
  AttributionDim,
  LabCanaryScope,
  LabLearningRecordQuery,
  LabRollbackRequest,
  MarketType,
  OrderTicketPayload,
  RiskLimits,
  StrategyCard,
  SymbolConfig,
  User,
} from "./types";

/** 手动下单 payload → 后端 ManualOrderCreate（snake_case wire 形状） */
function toWireOrder(payload: OrderTicketPayload) {
  const body: Record<string, unknown> = {
    symbol: payload.symbol,
    market_type: payload.marketType,
    side: payload.side,
    intent: payload.intent,
    type: payload.type,
    qty: payload.qty,
    price: payload.price ?? null,
    sl: payload.sl ?? null,
    tp: payload.tp ?? null,
    reduce_only: payload.reduceOnly,
    override_checks: payload.overrideChecks ?? [],
  };
  if (payload.marketType !== "SPOT") {
    body.leverage = payload.leverage ?? null;
    body.margin_mode = payload.marginMode ?? "ISOLATED";
  }
  return body;
}

export const riskApi = {
  state: () =>
    http<WireRiskState>("/api/risk/state").then(fromWireRiskState),
  unrealizedPnl: () =>
    http<{
      trading_mode: string;
      max_single_futures_loss_pct: number;
      max_single_spot_loss_pct: number;
      total_unrealized_loss_pct: number;
      total_equity_drawdown_pct: number;
      max_futures_isolated_unrealized_loss_pct: number;
      max_spot_unrealized_loss_pct: number;
      max_total_unrealized_loss_pct: number;
      max_total_equity_drawdown_pct: number;
      state: string;
      market_data_stale: boolean;
      breaker_active: boolean;
      active_breaker_event_id: number | null;
    }>("/api/risk/unrealized-pnl").then((w) => ({
      tradingMode: w.trading_mode,
      maxSingleFuturesLossPct: w.max_single_futures_loss_pct,
      maxSingleSpotLossPct: w.max_single_spot_loss_pct,
      totalUnrealizedLossPct: w.total_unrealized_loss_pct,
      totalEquityDrawdownPct: w.total_equity_drawdown_pct,
      maxFuturesIsolatedUnrealizedLossPct: w.max_futures_isolated_unrealized_loss_pct,
      maxSpotUnrealizedLossPct: w.max_spot_unrealized_loss_pct,
      maxTotalUnrealizedLossPct: w.max_total_unrealized_loss_pct,
      maxTotalEquityDrawdownPct: w.max_total_equity_drawdown_pct,
      state: w.state,
      marketDataStale: w.market_data_stale,
      breakerActive: w.breaker_active,
      activeBreakerEventId: w.active_breaker_event_id,
    })),
};

export const onboardingApi = {
  summary: () =>
    http<{
      trading_mode: string;
      status: string;
      completed: boolean;
      completed_at: string | null;
      last_check_passed: boolean;
    }>("/api/onboarding/summary").then((w) => ({
      tradingMode: w.trading_mode,
      status: w.status,
      completed: w.completed,
      completedAt: w.completed_at,
      lastCheckPassed: w.last_check_passed,
    })),
  status: () =>
    http<{
      id: number;
      account_id: number;
      trading_mode: string;
      status: string;
      completed_at: string | null;
      last_check_passed: boolean;
      checks: { check_key: string; level: "PASS" | "WARNING" | "BLOCKING"; reason: string }[];
      can_complete: boolean;
    }>("/api/onboarding/status").then((w) => ({
      id: w.id,
      accountId: w.account_id,
      tradingMode: w.trading_mode,
      status: w.status,
      completedAt: w.completed_at,
      lastCheckPassed: w.last_check_passed,
      checks: (w.checks ?? []).map((c) => ({ checkKey: c.check_key, level: c.level, reason: c.reason })),
      canComplete: w.can_complete,
    })),
  selfCheck: () =>
    http<unknown>("/api/onboarding/self-check", { method: "POST", body: JSON.stringify({}) }),
  complete: (payload: {
    confirmation: string;
    checklist_ack: Record<string, boolean>;
    ack_mainnet_real_funds?: boolean;
    reason?: string;
  }) =>
    http<unknown>("/api/onboarding/complete", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

export const reconciliationApi = {
  list: () =>
    http<
      {
        id: number;
        trading_mode: string;
        trigger_source: string;
        status: string;
        severity: string;
        discrepancy_count: number;
        critical_count: number;
        resolved: boolean;
        started_at: string;
        finished_at: string | null;
        error_message: string | null;
      }[]
    >("/api/reconciliation/runs?limit=20").then((rows) =>
      rows.map((w) => ({
        id: w.id,
        tradingMode: w.trading_mode,
        triggerSource: w.trigger_source,
        status: w.status,
        severity: w.severity,
        discrepancyCount: w.discrepancy_count,
        criticalCount: w.critical_count,
        resolved: w.resolved,
        startedAt: w.started_at,
        finishedAt: w.finished_at,
        errorMessage: w.error_message,
      })),
    ),
  detail: (runId: number) =>
    http<{
      run: Record<string, unknown>;
      items: { id: number; run_id: number; category: string; symbol: string; market_type: string; discrepancy_type: string; severity: string; detail: string }[];
    }>(`/api/reconciliation/runs/${runId}`).then((w) => ({
      run: w.run,
      items: w.items.map((i) => ({
        id: i.id,
        runId: i.run_id,
        category: i.category,
        symbol: i.symbol,
        marketType: i.market_type,
        discrepancyType: i.discrepancy_type,
        severity: i.severity,
        detail: i.detail,
      })),
    })),
  trigger: (dryRun = false) =>
    http<unknown>("/api/reconciliation/run", {
      method: "POST",
      body: JSON.stringify({ dry_run: dryRun }),
    }),
  acknowledge: (runId: number, confirmation: string, reason: string) =>
    http<unknown>(`/api/reconciliation/runs/${runId}/acknowledge`, {
      method: "POST",
      body: JSON.stringify({ confirmation, reason }),
    }),
};

export const accountApi = {
  overview: () => http<WireAccount>("/api/account").then(fromWireAccount),
  // 后端暂缺权益序列端点（见 docs/webapp联调-后端待办.md），真实模式下曲线由
  // account.snapshot 事件增量生长
  history: () => http<AccountSnapshot[]>("/api/account/history"),
};

export const positionsApi = {
  list: () =>
    http<WirePosition[]>("/api/positions").then((ws) => ws.map(fromWirePosition)),
  close: (id: string) =>
    http<{ ok: boolean }>(`/api/commands/close-position/${id}`, {
      method: "POST",
    }),
  updateSltp: (id: string, sl: number, tp: number) =>
    http<{ ok: boolean }>(`/api/positions/${id}/sltp`, {
      method: "PATCH",
      body: JSON.stringify({ stop_loss: sl, take_profit: tp }),
    }),
  syncStopLoss: (id: string) =>
    http<{
      position_id: number;
      sl_order_id: number | null;
      sl_exchange_order_id: string | null;
      sl_protection_status: string;
      stop_price: number | null;
      order_type: string | null;
    }>(`/api/positions/${id}/sync-stop-loss`, { method: "POST" }),
};

export const ordersApi = {
  list: (marketType?: MarketType) => {
    const qs = marketType ? `?market_type=${marketType}` : "";
    return http<WireOrder[]>(`/api/orders${qs}`).then((ws) => ws.map(fromWireOrder));
  },
  precheck: (payload: OrderTicketPayload) =>
    http<WirePrecheck>("/api/orders/precheck", {
      method: "POST",
      body: JSON.stringify(toWireOrder(payload)),
    }).then(fromWirePrecheck),
  place: (payload: OrderTicketPayload) =>
    http<{ order_id?: number }>("/api/orders", {
      method: "POST",
      body: JSON.stringify(toWireOrder(payload)),
    }).then(() => ({ ok: true })),
  cancel: (orderId: string, reason = "user_cancel") =>
    http<WireOrderCancel>(`/api/orders/${orderId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ confirmation: "CANCEL ORDER", reason }),
    }).then(fromWireOrderCancel),
};

export const tradesApi = {
  list: () => http<WireTrade[]>("/api/trades").then((ws) => ws.map(fromWireTrade)),
};

export const decisionsApi = {
  list: () =>
    http<WireDecision[]>("/api/decisions").then((ws) => ws.map(fromWireDecision)),
  detail: (id: string) =>
    http<WireDecisionDetail | null>(`/api/decisions/${id}`).then((w) =>
      w ? fromWireDecisionDetail(w) : null,
    ),
};

export const eventsApi = {
  recent: () =>
    http<WireCatchup>("/api/events/catchup").then((o) =>
      o.events.map((e) =>
        envelopeToEventItem(e.envelope as unknown as BackendEnvelope),
      ),
    ),
};

export const marketApi = {
  symbols: () =>
    http<WireMarketSymbol[]>("/api/market/symbols").then((ws) =>
      ws.map(fromWireMarketSymbol),
    ),
  klines: (symbol: string, interval: string, limit = 180, marketType: MarketType = "SPOT") =>
    http<WireKline[]>(
      `/api/market/klines?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&limit=${limit}&market_type=${encodeURIComponent(marketType)}`,
    ).then((ws) => ws.map(fromWireKline)),
  ticker: (symbol: string, marketType: MarketType) =>
    http<WireTicker>(
      `/api/market/ticker?symbol=${encodeURIComponent(symbol)}&market_type=${encodeURIComponent(marketType)}`,
    ).then((w) => fromWireTicker(w, marketType)),
  // 盘口/逐笔走 /ws/market 行情流，见 marketStream.ts
};

export const performanceApi = {
  summary: () =>
    http<WirePerfSummary>("/api/performance/summary").then(fromWirePerfSummary),
  monthly: () =>
    http<WireMonthlyPnl[]>("/api/performance/monthly").then((ws) =>
      ws.map(fromWireMonthly),
    ),
  attribution: (dim: AttributionDim) =>
    http<WireAttribution[]>(`/api/performance/attribution?dim=${dim}`).then(
      (ws) => ws.map(fromWireAttribution),
    ),
};

export const strategyApi = {
  // 受限策略集启停 — 后端 /api/strategies 已落地（守卫 strategy_enabled 真实生效）
  list: () => http<StrategyCard[]>("/api/strategies"),
  toggle: (id: string, enabled: boolean) =>
    http<{ ok: boolean }>(`/api/strategies/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    }),
  hardLimits: () =>
    http<WireRiskLimits>("/api/risk/limits").then(fromWireRiskLimits),
  riskLimits: () =>
    http<WireRiskLimits>("/api/risk/limits").then(fromWireRiskLimitsRaw),
  updateRiskLimits: (changes: Record<string, number | string>, reason: string) =>
    http<WireRiskLimits>("/api/risk/limits", {
      method: "POST",
      body: JSON.stringify({
        confirmation: "UPDATE RISK LIMITS",
        changes,
        reason,
      }),
    }).then(fromWireRiskLimitsRaw),
  symbolConfigs: () => http<SymbolConfig[]>("/api/admin/symbols"),
};

function labLearningQuery(query: LabLearningRecordQuery = {}): string {
  const params = new URLSearchParams();
  if (query.symbol) params.set("symbol", query.symbol);
  if (query.marketType) params.set("market_type", query.marketType);
  if (query.assetClass) params.set("asset_class", query.assetClass);
  if (query.positionSide) params.set("position_side", query.positionSide);
  if (query.from) params.set("from", query.from);
  if (query.to) params.set("to", query.to);
  if (query.limit != null) params.set("limit", String(query.limit));
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

export const labApi = {
  candidates: () =>
    http<WireLabCandidate[]>("/api/lab/candidates").then((ws) =>
      ws.map(fromWireLabCandidate),
    ),
  history: () =>
    http<WireLabHistory[]>("/api/lab/history").then((ws) =>
      ws.map(fromWireLabHistory),
    ),
  start: (id: string) =>
    http<WireLabCandidate>(`/api/lab/candidates/${id}/start`, { method: "POST" }).then(
      fromWireLabCandidate,
    ),
  promote: (id: string, canaryScope?: LabCanaryScope) =>
    http<WireLabCandidate>(`/api/lab/candidates/${id}/promote`, {
      method: "POST",
      body: canaryScope ? JSON.stringify({ canary_scope: { symbols: canaryScope.symbols } }) : undefined,
    }).then(fromWireLabCandidate),
  terminate: (id: string, reason = "") =>
    http<WireLabCandidate>(`/api/lab/candidates/${id}/terminate`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }).then(fromWireLabCandidate),
  historyValidate: (id: string) =>
    http<WireLabCandidate>(`/api/lab/candidates/${id}/history-validate`, {
      method: "POST",
    }).then(fromWireLabCandidate),
  backtests: () => http<Record<string, unknown>[]>("/api/lab/backtests"),
  backtest: (runId: string | number) => http<Record<string, unknown>>(`/api/lab/backtests/${runId}`),
  runBacktest: (body: Record<string, unknown> = {}) =>
    http<Record<string, unknown>>("/api/lab/backtests/run", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  learningRecords: (query: LabLearningRecordQuery = {}) =>
    http<WireLabLearningRecord[]>(`/api/lab/learning-records${labLearningQuery(query)}`).then((ws) =>
      ws.map(fromWireLabLearningRecord),
    ),
  versions: (limit = 50) =>
    http<WireLabVersion[]>(`/api/lab/versions?limit=${limit}`).then((ws) =>
      ws.map(fromWireLabVersion),
    ),
  activeVersions: () =>
    http<WireLabActiveVersions>("/api/lab/versions/active").then(fromWireLabActiveVersions),
  rollback: (payload: LabRollbackRequest) =>
    http<WireLabActiveVersions>("/api/lab/versions/rollback", {
      method: "POST",
      body: JSON.stringify({
        reason: payload.reason,
        slot: payload.slot,
        target_version_id: payload.targetVersionId ?? null,
      }),
    }).then(fromWireLabActiveVersions),
  evolutionStatus: () =>
    http<WireLabEvolutionStatus>("/api/lab/evolution/status").then(fromWireLabEvolutionStatus),
  pauseEvolution: (reason: string) =>
    http<WireLabEvolutionStatus>("/api/lab/evolution/pause", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }).then(fromWireLabEvolutionStatus),
  resumeEvolution: (reason: string) =>
    http<WireLabEvolutionStatus>("/api/lab/evolution/resume", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }).then(fromWireLabEvolutionStatus),
};

export const auditApi = {
  logs: () =>
    http<WireAuditLog[]>("/api/admin/audit-logs").then((ws) =>
      ws.map(fromWireAuditLog),
    ),
  reports: () =>
    http<WireReport[]>("/api/reports").then((ws) => ws.map(fromWireReport)),
};

export interface WireTradingAgentListItem {
  id: number;
  name: string;
  status: string;
  current_version_id: number | null;
  created_by: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface WireTradingAgentMemory {
  id: number;
  content: string;
  created_by: number | null;
  created_at: string | null;
  belongs_to_version: boolean;
}

export interface WireTradingAgentVersion {
  id: number;
  agent_id: number;
  version_no: number;
  parent_version_id: number | null;
  prompt: string;
  thesis: string;
  symbols: string[];
  market_types: string[];
  timeframe: string;
  tools: string[];
  capital_quota: number;
  spec_hash: string;
  created_by: number | null;
  created_at: string | null;
  source_draft_id: number | null;
}

export interface WireTradingAgentDetail {
  id: number;
  name: string;
  status: string;
  current_version_id: number | null;
  current_version: WireTradingAgentVersion | null;
  memories: WireTradingAgentMemory[];
  memory_note: string;
  created_by: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface WireTradingAgentDraft {
  id: number;
  session_id: number;
  agent_id: number | null;
  base_version_id: number | null;
  spec: Record<string, unknown>;
  diff: Array<{ field: string; old: unknown; new: unknown; change: string }>;
  status: string;
  created_by: number | null;
  created_at: string | null;
}

export interface WireTradingAgentSession {
  session_id: number;
  agent_id: number | null;
  messages: Array<{
    id: number;
    role: string;
    content: string;
    draft_id: number | null;
    draft: WireTradingAgentDraft | null;
    occurred_at: string | null;
  }>;
}

export const agentApi = {
  history: (limit = 20) =>
    http<WireAgentHistoryItem[]>(`/api/agent/history?limit=${limit}`),
  confirmAction: (actionId: string) =>
    http<{ action_id: number; status: string; key?: string; value?: string }>(
      `/api/agent/actions/${actionId}/confirm`,
      { method: "POST" },
    ),
  session: (sessionId: string | number) =>
    http<WireTradingAgentSession>(`/api/agent/sessions/${sessionId}`),
  tradingAgents: () => http<WireTradingAgentListItem[]>("/api/agent/trading-agents"),
  tradingAgent: (agentId: string | number) =>
    http<WireTradingAgentDetail>(`/api/agent/trading-agents/${agentId}`),
  tradingAgentVersions: (agentId: string | number) =>
    http<WireTradingAgentVersion[]>(`/api/agent/trading-agents/${agentId}/versions`),
  saveDraft: (draftId: string | number) =>
    http<{
      agent_id: number;
      version_id: number;
      version_no: number;
      parent_version_id: number | null;
      spec_hash: string;
      draft_id: number;
      status: string;
    }>(`/api/agent/drafts/${draftId}/save`, { method: "POST" }),
  discardDraft: (draftId: string | number) =>
    http<{ draft_id: number; status: string }>(`/api/agent/drafts/${draftId}/discard`, {
      method: "POST",
    }),
  submitVersionToLab: (versionId: string | number, proposalId?: number | null) =>
    http<WireLabCandidate>(`/api/agent/trading-agent-versions/${versionId}/submit-lab`, {
      method: "POST",
      body: JSON.stringify(proposalId == null ? {} : { proposal_id: proposalId }),
    }).then(fromWireLabCandidate),
  proposeVersion: (agentId: string | number, body: { candidate_id?: number; focus?: string } = {}) =>
    http<Record<string, unknown>>(`/api/agent/trading-agents/${agentId}/propose-version`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  proposals: (agentId: string | number) =>
    http<Record<string, unknown>[]>(`/api/agent/trading-agents/${agentId}/proposals`),
  acceptProposal: (proposalId: string | number) =>
    http<Record<string, unknown>>(`/api/agent/proposals/${proposalId}/accept`, { method: "POST" }),
  discardProposal: (proposalId: string | number) =>
    http<Record<string, unknown>>(`/api/agent/proposals/${proposalId}/discard`, { method: "POST" }),
};

export const adminApi = {
  users: () =>
    http<WireUser[]>("/api/admin/users").then((ws) => ws.map(fromWireUser)),
  permissions: () =>
    http<WireRoles>("/api/admin/roles").then(fromWireRoles),
  approveUser: (id: string) =>
    http<{ ok: boolean }>(`/api/admin/users/${id}/approve`, { method: "POST" }),
  createUser: (u: {
    username: string;
    email: string;
    password: string;
    role: string;
    status?: string;
  }) =>
    http<WireUser>("/api/admin/users", {
      method: "POST",
      body: JSON.stringify(u),
    }).then(fromWireUser),
  updateUser: (id: string, u: { role?: string; status?: string }) =>
    http<WireUser>(`/api/admin/users/${id}`, {
      method: "PATCH",
      body: JSON.stringify(u),
    }).then(fromWireUser),
};

export interface LoginResult {
  user: User | null;
  requires2fa: boolean;
  twoFaToken: string | null;
}

export const authApi = {
  login: (email: string, password: string): Promise<LoginResult> =>
    http<WireLogin>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }).then((w) => {
      if (w.user) setWsToken(w.access_token ?? null);
      return {
        user: w.user ? fromWireUser(w.user) : null,
        requires2fa: w.requires_2fa ?? false,
        twoFaToken: w.two_fa_token ?? null,
      };
    }),
  /** 2FA 二段式：login 返回 requires_2fa 后，用动态码 + 票据换正式会话 */
  twoFaLogin: (code: string, twoFaToken: string): Promise<User> =>
    http<WireLogin>("/api/auth/2fa/login", {
      method: "POST",
      body: JSON.stringify({ code, two_fa_token: twoFaToken }),
    }).then((w) => {
      setWsToken(w.access_token ?? null);
      return fromWireUser(w.user!);
    }),
  me: () => http<WireUser>("/api/auth/me").then(fromWireUser),
  logout: () =>
    http<{ ok: boolean }>("/api/auth/logout", { method: "POST" }).finally(
      () => setWsToken(null),
    ),
  // 2FA 开启流：setup 返回 secret+otpauth_uri → verify 校验动态码开启
  twoFaSetup: () =>
    http<{ secret: string; otpauth_uri: string }>("/api/auth/2fa/setup", {
      method: "POST",
    }),
  twoFaVerify: (code: string) =>
    http<{ two_fa_enabled: boolean }>("/api/auth/2fa/verify", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  twoFaDisable: (code: string) =>
    http<{ two_fa_enabled: boolean }>("/api/auth/2fa/disable", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
};

export interface ExchangeSettingsUpdate {
  network?: "testnet" | "mainnet";
  apiKey?: string;
  apiSecret?: string;
}

export interface LlmSettingsUpdate {
  model?: string;
  baseUrl?: string;
  apiKey?: string;
  temperature?: number;
  timeoutSeconds?: number;
  agentModels?: Record<string, string>;
}

export const settingsApi = {
  getExchange: () =>
    http<WireExchangeSettings>("/api/settings/exchange").then(
      fromWireExchangeSettings,
    ),
  updateExchange: (u: ExchangeSettingsUpdate) =>
    http<WireExchangeSettings>("/api/settings/exchange", {
      method: "PUT",
      body: JSON.stringify({
        network: u.network,
        api_key: u.apiKey,
        api_secret: u.apiSecret,
      }),
    }).then(fromWireExchangeSettings),
  // 后端 body 必填：用当前表单值测试，未填字段后端回退落库/env 值
  testExchange: (u: ExchangeSettingsUpdate = {}) =>
    http<WireExchangeTest>("/api/settings/exchange/test", {
      method: "POST",
      body: JSON.stringify({
        network: u.network,
        api_key: u.apiKey,
        api_secret: u.apiSecret,
      }),
    }).then(fromWireExchangeTest),
  // 切换系统运行网络（独立重操作，前端二次确认后调用）
  setActiveNetwork: (network: "testnet" | "mainnet") =>
    http<WireExchangeSettings>("/api/settings/exchange/active-network", {
      method: "POST",
      body: JSON.stringify({ network }),
    }).then(fromWireExchangeSettings),
  getLlm: () =>
    http<WireLlmSettings>("/api/settings/llm").then(fromWireLlmSettings),
  updateLlm: (u: LlmSettingsUpdate) =>
    http<WireLlmSettings>("/api/settings/llm", {
      method: "PUT",
      body: JSON.stringify({
        model: u.model,
        base_url: u.baseUrl,
        api_key: u.apiKey,
        temperature: u.temperature,
        timeout_seconds: u.timeoutSeconds,
        agent_models: u.agentModels,
      }),
    }).then(fromWireLlmSettings),
  testLlm: (u: LlmSettingsUpdate = {}) =>
    http<WireLlmTest>("/api/settings/llm/test", {
      method: "POST",
      body: JSON.stringify({
        model: u.model,
        base_url: u.baseUrl,
        api_key: u.apiKey,
      }),
    }).then(fromWireLlmTest),
  getNotifications: () =>
    http<WireNotificationSettings>("/api/settings/notifications").then(
      fromWireNotificationSettings,
    ),
  updateNotifications: (u: {
    channels?: Record<string, boolean>;
    subscriptions?: Record<string, boolean>;
  }) =>
    http<WireNotificationSettings>("/api/settings/notifications", {
      method: "PUT",
      body: JSON.stringify(u),
    }).then(fromWireNotificationSettings),
};

export const commandsApi = {
  closeAll: (reason = "manual_close_all") =>
    http<{ task_id?: string; taskId?: string }>("/api/commands/close-all", {
      method: "POST",
      body: JSON.stringify({ confirmation: "CLOSE ALL", reason }),
    }).then((r) => ({ taskId: r.task_id ?? r.taskId ?? "" })),
  pause: () => http<{ ok: boolean }>("/api/commands/pause", { method: "POST" }),
  resume: (reason = "manual_resume") =>
    http<{ state?: string; ok?: boolean }>("/api/commands/resume", {
      method: "POST",
      body: JSON.stringify({ reason, confirmation: "RESUME" }),
    }),
  killSwitch: () =>
    http<WireKillSwitch>("/api/commands/kill-switch").then(fromWireKillSwitch),
  emergencyStop: (reason = "manual") =>
    http<WireEmergencyStopAccepted>("/api/commands/emergency-stop", {
      method: "POST",
      body: JSON.stringify({
        confirmation: "EMERGENCY STOP",
        reason,
        cancel_open_orders: true,
      }),
    }).then((r) => ({
      taskId: String(r.task_id),
      engine: "paused" as const,
    })),
};

export const tasksApi = {
  get: (taskId: string) =>
    http<WireTaskStatus>(`/api/tasks/${taskId}`).then(fromWireTaskStatus),
};

export const healthApi = {
  get: () => http<WireHealth>("/api/health").then(fromWireHealth),
};

export const engineApi = {
  heartbeat: () =>
    http<WireEngineHeartbeat>("/api/engine/heartbeat", { signal: AbortSignal.timeout(8_000) }).then(fromWireEngineHeartbeat),
};

export type { RiskLimits };
