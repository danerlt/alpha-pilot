/**
 * Wire 适配层 —— 真实后端契约（OpenAPI 生成，snake_case）→ 前端领域类型。
 * fromWire*：services 使用（唯一路径，mock 与真实同构）；
 * toWire*：仅 MSW handlers / 测试构造 wire 响应用。
 * 字段缺口见 docs/webapp联调-后端待办.md。
 */
import type { components } from "./generated/schema";
import type {
  AccountOverview,
  AttributionRow,
  AuditLog,
  DailyReport,
  Decision,
  ExchangeSettings,
  ExchangeTestResult,
  GuardCheck,
  GuardVerdict,
  HardLimit,
  Kline,
  HistoryStatus,
  LabActiveVersions,
  LabCandidate,
  LabCanaryScope,
  LabEvolutionStatus,
  LabHistoryItem,
  LabLearningRecord,
  LabMetricGroup,
  LabMetricPair,
  LabParamChange,
  LabSlot,
  LabStage,
  LabVersion,
  LlmSettings,
  LlmTestResult,
  NotificationSettings,
  EmergencyStopResult,
  EngineHeartbeat,
  EngineHeartbeatStatus,
  EngineStatus,
  HealthStatus,
  MarketSymbol,
  MonthlyPnl,
  Order,
  OrderCancelResult,
  PerformanceSummary,
  PermissionRow,
  Position,
  PrecheckResult,
  Regime,
  RiskLimits,
  RiskState,
  TaskStatus,
  Ticker,
  Trade,
  User,
} from "./types";
import {
  asAssetClass,
  asMarketType,
  asPositionSide,
  type MarginMode,
  type MarketType,
  type OrderIntent,
} from "@/lib/market";
import { formatLimitPct } from "@/lib/limits";

type S = components["schemas"];
export type WireRiskState = S["RiskStateOut"];
export type WireAccount = S["AccountSnapshotRead"];
export type WirePosition = S["PositionRead"] & {
  side?: string | null;
  market_type?: string | null;
  asset_class?: string | null;
  mark_price?: number | null;
  leverage?: number | null;
  margin_mode?: string | null;
  margin_usdt?: number | null;
  liquidation_price?: number | null;
  close_state?: string | null;
  close_reason?: string | null;
};
export type WireDecision = S["DecisionRead"];
export type WireDecisionDetail = S["DecisionDetailOut"];
export type WireMarketSymbol = S["MarketSymbolRead"] & {
  asset_class?: string | null;
  market_type?: string | null;
  status?: string | null;
};
export type WireKline = S["KlineRead"];
export type WireTicker = S["TickerOut"] & { market_type?: string | null };
export type WirePrecheck = S["PrecheckOut"];
export type WireUser = S["UserRead"];
export type WireLogin = S["LoginOut"];
export type WireRoles = S["RolesOut"];
export type WireTrade = S["TradeRead"] & {
  market_type?: string | null;
  asset_class?: string | null;
  position_side?: string | null;
  leverage?: number | null;
  funding_pnl?: number | null;
};
export type WireOrder = S["OrderListItemRead"] & {
  market_type?: string | null;
  asset_class?: string | null;
  position_side?: string | null;
  reduce_only?: boolean | null;
  intent?: string | null;
  leverage?: number | null;
  filled_quantity?: number | null;
};
export type WireLabCandidate = S["LabCandidateRead"] & {
  history_status?: string | null;
  history_result?: Record<string, unknown> | null;
  history_checked_at?: string | null;
  base_version_id?: number | null;
  applied_version_id?: number | null;
  evidence_json?: Record<string, unknown> | null;
  param_changes?: Array<{ key: string; before: unknown; after: unknown }> | null;
  sample_scope?: Record<string, unknown> | null;
  sample_count?: number | null;
  generated_at?: string | null;
  agent_version_id?: number | null;
};
export type WireLabHistory = S["LabHistoryItemRead"];
export interface WireLabLearningRecord {
  id: number | string;
  trade_id: number | string;
  symbol: string;
  asset_class: string | null;
  market_type: string;
  position_side: string;
  trading_mode: string;
  regime_at_open: string | null;
  regime_at_close: string | null;
  reasoning_text: string | null;
  reasoning_missing: boolean;
  pnl: number | null;
  pnl_pct: number | null;
  funding_fee_pnl: number | null;
  pnl_includes_funding: boolean;
  exit_reason: string | null;
  parameter_version_id: number | null;
  decision_id: number | string | null;
  opened_at: string | null;
  closed_at: string | null;
}
export interface WireLabVersion {
  version_id: number;
  trading_mode: string;
  slot: string;
  change_type: string;
  changes: Array<{ key: string; before: unknown; after: unknown }>;
  previous_version_id: number | null;
  applied_at: string | null;
  rolled_back_at: string | null;
  trigger_source: string | null;
  approved_by: string | null;
  candidate_id: number | null;
  canary_scope: { symbols?: string[] } | null;
  is_current_live: boolean;
  is_current_canary: boolean;
}
export interface WireLabActiveVersions {
  trading_mode: string;
  live: WireLabVersion | null;
  canary: WireLabVersion | null;
}
export interface WireLabEvolutionStatus {
  state: string;
  paused_at: string | null;
  paused_by: string | null;
  pause_reason: string | null;
  last_cycle_at: string | null;
  last_cycle_result: string | null;
  trading_mode: string;
}
export type WireCatchup = S["CatchupOut"];
export type WireRiskLimits = S["RiskLimitsOut"] & {
  max_leverage_crypto?: number | null;
  max_leverage_stock_token?: number | null;
  margin_mode_default?: string | null;
  max_futures_margin_pct?: number | null;
  max_futures_gross_exposure_pct?: number | null;
};

export interface WireOrderCancel {
  order_id: number;
  status: string;
  filled_quantity: number;
  message?: string | null;
}

export interface WireEmergencyStopAccepted {
  task_id: string | number;
  engine: string;
}

export interface WireTaskStatus {
  id?: number | string;
  task_id?: string | number;
  status?: string;
  error_message?: string | null;
  result?: unknown;
  engine?: string;
  cancel_orders?: { ok?: unknown[]; failed?: unknown[] };
  close_positions?: { ok?: unknown[]; failed?: unknown[] };
}

export interface WireKillSwitch {
  state: string;
}

export interface WireHealth {
  status?: string;
  trading_mode?: string | null;
  version?: string | null;
}

export interface WireLoopHeartbeat {
  last_ok_at?: string | null;
  interval_seconds: number;
  stale_after_seconds: number;
  age_seconds?: number | null;
  stale: boolean;
  last_result?: string | null;
}

export interface WireEngineHeartbeat {
  trading_mode: string;
  engine_status: string;
  checked_at: string;
  position_monitor: WireLoopHeartbeat;
  strategy_loop: WireLoopHeartbeat;
  unavailable_reasons?: string[];
  grace_started_at: string;
}
export type WirePerfSummary = S["PerformanceSummaryOut"];
export type WireMonthlyPnl = S["MonthlyPnlRead"];
export type WireAttribution = S["AttributionBucketRead"];

const REGIMES: Regime[] = ["trending_up", "trending_down", "ranging", "chaotic"];

function asRegime(v: string | null | undefined): Regime {
  return REGIMES.includes(v as Regime) ? (v as Regime) : "ranging";
}

function timePart(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso) : d.toTimeString().slice(0, 8);
}

function ageFrom(iso: string | null | undefined): string {
  if (!iso) return "—";
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms) || ms < 0) return "—";
  const h = Math.floor(ms / 3_600_000);
  const m = Math.floor((ms % 3_600_000) / 60_000);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function countdown(iso: string | null | undefined): string {
  if (!iso) return "—";
  const ms = new Date(iso).getTime() - Date.now();
  if (Number.isNaN(ms) || ms <= 0) return "—";
  const h = String(Math.floor(ms / 3_600_000)).padStart(2, "0");
  const m = String(Math.floor((ms % 3_600_000) / 60_000)).padStart(2, "0");
  const s = String(Math.floor((ms % 60_000) / 1000)).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

// ---------- 风控 / 账户 ----------
export function fromWireRiskState(w: WireRiskState): RiskState {
  return {
    state: w.state,
    dayLossPct: w.day_loss_pct,
    positionsPct: w.positions_pct,
    regime: asRegime(w.regime),
    unrealizedLossPct: w.unrealized_loss_pct ?? 0,
    equityDrawdownPct: w.equity_drawdown_pct ?? 0,
    reconciliationBlocked: Boolean(w.reconciliation_blocked),
    unprotectedPositionsCount: w.unprotected_positions_count ?? 0,
  };
}

/** 账户统计类字段（周/月/Sharpe/胜率等）后端 P6 绩效期才有，先归零展示 */
export function fromWireAccount(w: WireAccount): AccountOverview {
  return {
    equity: w.total_balance_usdt ?? 0,
    equityChange: w.daily_pnl ?? 0,
    equityChangePct: w.daily_pnl_pct ?? 0,
    todayPnl: w.daily_pnl ?? 0,
    todayPnlPct: w.daily_pnl_pct ?? 0,
    weekPnl: 0,
    weekPnlPct: 0,
    mtdPnl: 0,
    mtdPnlPct: 0,
    tradesToday: 0,
    winRate: 0,
    sharpe: 0,
    maxDD: 0,
    avgHold: "—",
  };
}

// ---------- 持仓 / 交易 / 订单 ----------
function asMarginMode(v: string | null | undefined): MarginMode | null {
  if (v === "ISOLATED" || v === "CROSS") return v;
  return null;
}

function asIntent(v: string | null | undefined): OrderIntent | null {
  if (v === "OPEN_LONG" || v === "CLOSE_LONG" || v === "OPEN_SHORT" || v === "CLOSE_SHORT" || v === "REDUCE") {
    return v;
  }
  return null;
}

export function fromWirePosition(w: WirePosition): Position {
  const marketType = asMarketType(w.market_type);
  return {
    id: String(w.id),
    symbol: w.symbol,
    side: asPositionSide(w.side),
    qty: w.quantity,
    entry: w.entry_price,
    mark: w.mark_price ?? w.current_price ?? w.entry_price,
    pnl: w.unrealized_pnl ?? 0,
    pnlPct: w.unrealized_pnl_pct ?? 0,
    marginPct: w.position_pct ?? 0,
    sl: w.stop_loss ?? 0,
    tp: w.take_profit ?? 0,
    age: ageFrom(w.opened_at),
    strategy: w.strategy_mode ?? "—",
    marketType,
    assetClass: asAssetClass(w.asset_class),
    markPrice: w.mark_price ?? (marketType === "SPOT" ? null : w.current_price ?? null),
    leverage: w.leverage ?? null,
    marginMode: asMarginMode(w.margin_mode),
    marginUsdt: w.margin_usdt ?? null,
    liquidationPrice: w.liquidation_price ?? null,
    closeState: w.close_state === "pending_close" ? "pending_close" : null,
    closeReason:
      w.close_reason === "SUSPENSION" || w.close_reason === "SPLIT" || w.close_reason === "DELIST"
        ? w.close_reason
        : null,
    slOrderId: w.sl_order_id ?? null,
    slExchangeOrderId: w.sl_exchange_order_id ?? null,
    slProtectionStatus: w.sl_protection_status ?? "PENDING",
    slLastError: w.sl_last_error ?? null,
    slSyncedAt: w.sl_synced_at ?? null,
    priceUpdatedAt: w.price_updated_at ?? null,
  };
}

const ORDER_TYPE_MAP: Record<string, Order["type"]> = {
  MARKET: "MARKET",
  LIMIT: "LIMIT",
  STOP: "STOP",
  STOP_MARKET: "STOP",
  STOP_LOSS: "STOP",
  TAKE_PROFIT: "TAKE_PROFIT",
  TAKE_PROFIT_MARKET: "TAKE_PROFIT",
};

export function fromWireOrder(w: WireOrder): Order {
  const t = (w.order_type ?? "MARKET").toUpperCase();
  const status = (w.status ?? "").toUpperCase();
  return {
    id: String(w.id),
    ts: timePart(w.submitted_at),
    symbol: w.symbol,
    side: w.side === "SELL" ? "SELL" : "BUY",
    type: ORDER_TYPE_MAP[t] ?? "MARKET",
    qty: w.quantity ?? 0,
    price: w.avg_fill_price ?? w.price ?? 0,
    status:
      status === "FILLED"
        ? "FILLED"
        : status === "CANCELED" || status === "CANCELLED"
          ? "CANCELED"
          : status === "FAILED"
            ? "FAILED"
            : status === "PARTIALLY_FILLED" || status === "PARTIAL"
              ? "PARTIAL"
              : "WORKING",
    marketType: asMarketType(w.market_type),
    assetClass: asAssetClass(w.asset_class),
    positionSide: w.position_side ? asPositionSide(w.position_side) : null,
    reduceOnly: w.reduce_only ?? false,
    intent: asIntent(w.intent),
    leverage: w.leverage ?? null,
    filledQuantity: w.filled_quantity ?? (status === "FILLED" ? w.quantity ?? 0 : 0),
  };
}

export function fromWireTrade(w: WireTrade): Trade {
  const reason = (w.exit_reason ?? "").toUpperCase();
  const side = asPositionSide(w.position_side);
  return {
    id: String(w.id),
    ts: timePart(w.closed_at),
    symbol: w.symbol,
    action: side === "SHORT" ? "CLOSE_SHORT" : "CLOSE_LONG",
    qty: w.quantity,
    entry: w.entry_price,
    exit: w.exit_price,
    pnl: w.pnl,
    pnlPct: w.pnl_pct,
    exitType: reason.includes("TAKE") || reason === "TP"
      ? "TP"
      : reason.includes("STOP") || reason === "SL"
        ? "SL"
        : reason.includes("MANUAL")
          ? "MANUAL"
          : "AI",
    strategy: w.strategy_mode ?? "—",
    marketType: asMarketType(w.market_type),
    assetClass: asAssetClass(w.asset_class),
    positionSide: side,
    leverage: w.leverage ?? null,
    fundingPnl: w.funding_pnl ?? null,
  };
}

// ---------- AI 决策 ----------
/** 后端 reasoning 为分段列表，前端展示拼接 */
function joinReasoning(r: unknown): string {
  if (Array.isArray(r)) return r.map(String).join(" ");
  return r == null ? "" : String(r);
}

const VERDICTS: GuardVerdict[] = ["PASS", "REJECT", "DEGRADE"];

function asVerdict(v: string | null | undefined, fallback: GuardVerdict): GuardVerdict {
  const up = (v ?? "").toUpperCase() as GuardVerdict;
  return VERDICTS.includes(up) ? up : fallback;
}

export function fromWireDecision(w: WireDecision): Decision {
  return {
    id: String(w.id),
    ts: timePart(w.decided_at),
    symbol: w.symbol,
    timeframe: w.timeframe,
    action: w.action as Decision["action"],
    confidence: w.confidence ?? 0,
    strategy: w.strategy_mode ?? "—",
    guard: asVerdict(w.guard_verdict, w.is_fallback ? "DEGRADE" : "PASS"),
    reason: joinReasoning(w.reasoning),
    entry: w.entry_price ?? undefined,
    sl: w.stop_loss ?? undefined,
    tp: w.take_profit ?? undefined,
    sizePct:
      w.position_size_pct != null ? `${w.position_size_pct}%` : undefined,
  };
}

export function fromWireDecisionDetail(w: WireDecisionDetail): Decision {
  const features = Object.entries(
    (w.features ?? {}) as Record<string, unknown>,
  ).map(([k, v]) => ({ k, v: String(v), ok: true }));
  const guards: GuardCheck[] = (w.guard_events ?? []).map((g) => ({
    k: g.event_type,
    ok: g.resolved ?? false,
    note: g.description ?? "",
  }));
  return {
    id: String(w.id),
    ts: timePart(w.decided_at),
    symbol: w.symbol,
    timeframe: w.timeframe,
    action: w.action as Decision["action"],
    confidence: w.confidence ?? 0,
    strategy: w.strategy_mode ?? "—",
    guard: w.is_fallback ? "DEGRADE" : guards.some((g) => !g.ok) ? "REJECT" : "PASS",
    reason: joinReasoning(w.reasoning),
    entry: w.entry_price ?? undefined,
    sl: w.stop_loss ?? undefined,
    tp: w.take_profit ?? undefined,
    sizePct: w.position_size_pct != null ? `${w.position_size_pct}%` : undefined,
    features: features.length > 0 ? features : undefined,
    guards: guards.length > 0 ? guards : undefined,
  };
}

// ---------- 行情 ----------
export function fromWireMarketSymbol(w: WireMarketSymbol): MarketSymbol {
  return {
    symbol: w.symbol,
    price: w.last_price ?? 0,
    changePct24h: w.price_change_pct ?? 0,
    volume24h: w.quote_volume_24h ?? 0,
    hasPosition: w.has_position ?? false,
    regime: asRegime(w.regime),
    assetClass: asAssetClass(w.asset_class),
    marketType: asMarketType(w.market_type),
    status: w.status ?? null,
  };
}

export function fromWireKline(w: WireKline): Kline {
  return {
    t: new Date(w.open_time).getTime(),
    o: w.open,
    h: w.high,
    l: w.low,
    c: w.close,
    v: w.volume,
  };
}

export function fromWireTicker(w: WireTicker, requestMarketType: MarketType = "SPOT"): Ticker {
  // 契约 §6.9 用查询参数 market_type 区分市场；响应可以不带回该字段。
  const marketType = requestMarketType;
  const futures = marketType !== "SPOT";
  return {
    symbol: w.symbol,
    marketType,
    lastPrice: w.last_price,
    high24h: w.high_24h ?? 0,
    low24h: w.low_24h ?? 0,
    volume24h: w.volume_24h ?? 0,
    markPrice: futures ? (w.mark_price ?? w.last_price) : null,
    indexPrice: futures ? (w.index_price ?? w.last_price) : null,
    fundingRate: futures ? (w.funding_rate ?? null) : null,
    openInterest: futures ? (w.open_interest ?? null) : null,
    nextFundingIn: futures ? countdown(w.next_funding_time) : "—",
  };
}

// ---------- 守卫预检 ----------
export function fromWirePrecheck(w: WirePrecheck): PrecheckResult {
  return {
    verdict: w.verdict as PrecheckResult["verdict"],
    items: (w.checks ?? []).map((c) => ({
      check: c.check,
      pass: c.pass,
      note: c.note ?? "",
      category: (c.category as PrecheckResult["items"][number]["category"]) ?? "soft",
    })),
  };
}

// ---------- 风控阈值 ----------
export function fromWireRiskLimitsRaw(w: WireRiskLimits): RiskLimits {
  return {
    maxPositionSizePct: w.max_position_size_pct,
    maxDailyLossPct: w.max_daily_loss_pct,
    maxConsecutiveLosses: w.max_consecutive_losses,
    maxSingleRiskPct: w.max_single_risk_pct,
    minRrRatio: w.min_rr_ratio ?? null,
    slAtrMinMult: w.sl_atr_min_mult ?? null,
    slAtrMaxMult: w.sl_atr_max_mult ?? null,
    maxLeverageCrypto: w.max_leverage_crypto ?? null,
    maxLeverageStockToken: w.max_leverage_stock_token ?? null,
    marginModeDefault: asMarginMode(w.margin_mode_default),
    maxFuturesMarginPct: w.max_futures_margin_pct ?? null,
    maxFuturesGrossExposurePct: w.max_futures_gross_exposure_pct ?? null,
    maxFuturesIsolatedUnrealizedLossPct: w.max_futures_isolated_unrealized_loss_pct ?? null,
    maxSpotUnrealizedLossPct: w.max_spot_unrealized_loss_pct ?? null,
    maxTotalUnrealizedLossPct: w.max_total_unrealized_loss_pct ?? null,
    maxTotalEquityDrawdownPct: w.max_total_equity_drawdown_pct ?? null,
  };
}

export function fromWireRiskLimits(w: WireRiskLimits): HardLimit[] {
  const raw = fromWireRiskLimitsRaw(w);
  const rows: HardLimit[] = [
    { key: "MAX_POSITION_SIZE_PCT", label: "单仓位上限", value: formatLimitPct(raw.maxPositionSizePct), desc: "任一持仓占权益比例上限" },
    { key: "MAX_DAILY_LOSS_PCT", label: "日亏损熔断", value: formatLimitPct(raw.maxDailyLossPct), desc: "当日亏损超过即熔断，全天禁止开仓" },
    { key: "MAX_CONSECUTIVE_LOSSES", label: "连续亏损熔断", value: `${raw.maxConsecutiveLosses} 笔`, desc: "连续亏损达到阈值触发熔断" },
    { key: "MAX_SINGLE_RISK_PCT", label: "单笔风险上限", value: formatLimitPct(raw.maxSingleRiskPct), desc: "单笔交易最大可亏损占权益比例" },
    { key: "MIN_RR_RATIO", label: "最小盈亏比", value: `${raw.minRrRatio ?? "—"}`, desc: "开仓要求的最低风险收益比" },
    { key: "SL_ATR_MULT", label: "止损 ATR 倍数", value: `${raw.slAtrMinMult ?? "—"}–${raw.slAtrMaxMult ?? "—"}x`, desc: "止损距离相对 ATR 的允许区间" },
  ];
  if (raw.maxLeverageCrypto != null) {
    rows.push({ key: "MAX_LEVERAGE_CRYPTO", label: "加密货币合约杠杆上限", value: `${raw.maxLeverageCrypto}x`, desc: "超过上限的开仓一律拒绝" });
  }
  if (raw.maxLeverageStockToken != null) {
    rows.push({ key: "MAX_LEVERAGE_STOCK_TOKEN", label: "股票代币合约杠杆上限", value: `${raw.maxLeverageStockToken}x`, desc: "美股/港股代币合约杠杆上限" });
  }
  if (raw.marginModeDefault) {
    rows.push({ key: "MARGIN_MODE_DEFAULT", label: "默认保证金模式", value: raw.marginModeDefault, desc: "系统开仓强制使用的保证金模式" });
  }
  if (raw.maxFuturesMarginPct != null) {
    rows.push({ key: "MAX_FUTURES_MARGIN_PCT", label: "单仓保证金上限", value: formatLimitPct(raw.maxFuturesMarginPct), desc: "单仓保证金占权益比例上限" });
  }
  if (raw.maxFuturesGrossExposurePct != null) {
    rows.push({ key: "MAX_FUTURES_GROSS_EXPOSURE_PCT", label: "合约总敞口上限", value: formatLimitPct(raw.maxFuturesGrossExposurePct), desc: "合约总名义敞口占权益比例上限" });
  }
  return rows;
}

export function fromWireOrderCancel(w: WireOrderCancel): OrderCancelResult {
  return {
    orderId: String(w.order_id),
    status: w.status,
    filledQuantity: w.filled_quantity ?? 0,
    message: w.message ?? null,
  };
}

function asStepItems(v: unknown): EmergencyStopResult["cancelOrders"]["ok"] {
  if (!Array.isArray(v)) return [];
  return v.map((item) => {
    if (item && typeof item === "object") return item as EmergencyStopResult["cancelOrders"]["ok"][number];
    return { id: String(item) };
  });
}

export function fromWireEmergencyStopResult(raw: unknown): EmergencyStopResult | null {
  if (!raw || typeof raw !== "object") return null;
  const w = raw as WireTaskStatus;
  if (!w.cancel_orders && !w.close_positions && w.status !== "completed" && w.status !== "partial" && !w.engine) {
    return null;
  }
  return {
    engine: w.engine ?? "paused",
    cancelOrders: { ok: asStepItems(w.cancel_orders?.ok), failed: asStepItems(w.cancel_orders?.failed) },
    closePositions: { ok: asStepItems(w.close_positions?.ok), failed: asStepItems(w.close_positions?.failed) },
    status: w.status ?? "completed",
  };
}

export function fromWireTaskStatus(w: WireTaskStatus): TaskStatus {
  const nested = w.result ?? w;
  return {
    taskId: String(w.task_id ?? w.id ?? ""),
    status: String(w.status ?? ""),
    result: fromWireEmergencyStopResult(nested),
    errorMessage: w.error_message ?? null,
  };
}

export function fromWireKillSwitch(w: WireKillSwitch): EngineStatus {
  return { state: w.state };
}

export function fromWireHealth(w: WireHealth): HealthStatus {
  return {
    status: w.status ?? "unknown",
    tradingMode: w.trading_mode ?? null,
    version: w.version ?? null,
  };
}

function asEngineStatus(v: string | null | undefined): EngineHeartbeatStatus {
  if (v === "available" || v === "unavailable" || v === "starting") return v;
  return "unavailable";
}

function fromWireLoop(w: WireLoopHeartbeat) {
  return {
    lastOkAt: w.last_ok_at ?? null,
    intervalSeconds: w.interval_seconds,
    staleAfterSeconds: w.stale_after_seconds,
    ageSeconds: w.age_seconds ?? null,
    stale: w.stale,
  };
}

export function fromWireEngineHeartbeat(w: WireEngineHeartbeat): EngineHeartbeat {
  return {
    tradingMode: w.trading_mode,
    engineStatus: asEngineStatus(w.engine_status),
    checkedAt: w.checked_at,
    positionMonitor: fromWireLoop(w.position_monitor),
    strategyLoop: { ...fromWireLoop(w.strategy_loop), lastResult: w.strategy_loop.last_result ?? null },
    unavailableReasons: w.unavailable_reasons ?? [],
    graceStartedAt: w.grace_started_at,
  };
}

// ---------- 绩效 ----------
function humanizeSeconds(s: number | null | undefined): string {
  if (!s || s <= 0) return "—";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

interface CurvePoint {
  ts?: unknown;
  equity?: unknown;
  hodl?: unknown;
}

/** 后端 curve 为绝对权益（HODL 已归一到同起点），前端换算为相对首点的收益率 % */
export function fromWirePerfSummary(w: WirePerfSummary): PerformanceSummary {
  const raw = (w.curve ?? []) as CurvePoint[];
  const first = raw.find((p) => typeof p.equity === "number");
  const base = typeof first?.equity === "number" ? first.equity : 0;
  const curve = base
    ? raw
        .filter((p) => typeof p.equity === "number")
        .map((p) => ({
          ts: String(p.ts ?? ""),
          strategy: ((p.equity as number) / base - 1) * 100,
          hodl:
            typeof p.hodl === "number" ? (p.hodl / base - 1) * 100 : 0,
        }))
    : [];
  return {
    netReturnPct: w.net_return_pct ?? 0,
    hodlBtcReturnPct: w.hodl_return_pct ?? 0,
    sharpe: w.sharpe ?? 0,
    sortino: w.sortino ?? 0,
    maxDD: w.max_drawdown_pct ?? 0,
    winRate: w.win_rate ?? 0,
    profitFactor: w.profit_factor ?? 0,
    trades: w.trades,
    netPnl: w.net_pnl,
    todayTrades: w.today_trades,
    avgHold: humanizeSeconds(w.avg_holding_seconds),
    weekPnl: w.week_pnl,
    monthPnl: w.month_pnl,
    curve,
  };
}

export function fromWireMonthly(w: WireMonthlyPnl): MonthlyPnl {
  return { month: w.month, pnl: w.pnl, trades: w.trades };
}

export function fromWireAttribution(w: WireAttribution): AttributionRow {
  return {
    key: w.key,
    trades: w.trades,
    pnl: w.net_pnl,
    winRate: w.win_rate ?? 0,
  };
}

// ---------- 策略实验室 ----------
interface LabSideMetrics {
  decisions?: number;
  trades?: number;
  simulated_pnl_pct?: number | null;
  net_pnl_pct?: number | null;
  win_rate?: number | null;
}

const LAB_STAGES: LabStage[] = ["QUEUED", "SHADOW", "CANARY", "LIVE", "RETIRED", "ROLLED_BACK"];
const HISTORY_STATUSES: HistoryStatus[] = ["pending", "running", "passed", "failed"];

function asLabStage(v: string | null | undefined): LabStage {
  const upper = (v ?? "").toUpperCase() as LabStage;
  return LAB_STAGES.includes(upper) ? upper : "QUEUED";
}

function asHistoryStatus(v: string | null | undefined): HistoryStatus | null {
  if (!v) return null;
  return HISTORY_STATUSES.includes(v as HistoryStatus) ? (v as HistoryStatus) : null;
}

function asLabSlot(v: string | null | undefined): LabSlot {
  return v === "canary" ? "canary" : "live";
}

function metricPairs(shadow: LabSideMetrics, live: LabSideMetrics): LabMetricPair[] {
  const pct = (v: number | null | undefined) =>
    v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
  const wr = (v: number | null | undefined) =>
    v == null ? "—" : `${(v * 100).toFixed(0)}%`;
  const better = (
    a: number | null | undefined,
    b: number | null | undefined,
  ): "shadow" | "live" | "tie" =>
    a == null || b == null ? "tie" : a > b ? "shadow" : a < b ? "live" : "tie";
  return [
    { k: "决策数(影)/交易数(线)", shadow: shadow.decisions ?? 0, live: live.trades ?? 0, better: "tie" },
    { k: "净收益", shadow: pct(shadow.simulated_pnl_pct), live: pct(live.net_pnl_pct), better: better(shadow.simulated_pnl_pct, live.net_pnl_pct) },
    { k: "胜率", shadow: wr(shadow.win_rate), live: wr(live.win_rate), better: better(shadow.win_rate, live.win_rate) },
  ];
}

function asNumber(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function parseMetricGroups(metrics: Record<string, unknown>): LabMetricGroup[] {
  const rawGroups = metrics.groups;
  const rows: unknown[] = Array.isArray(rawGroups)
    ? rawGroups
    : rawGroups && typeof rawGroups === "object"
      ? Object.values(rawGroups as Record<string, unknown>)
      : [];
  return rows.flatMap((row) => {
    if (!row || typeof row !== "object") return [];
    const g = row as Record<string, unknown>;
    const marketType = asMarketType(typeof g.market_type === "string" ? g.market_type : null);
    // 后端 PR #16 compare_metrics.groups[] 为平铺字段，不是 nested shadow/live。
    return [{
      assetClass: asAssetClass(typeof g.asset_class === "string" ? g.asset_class : null),
      marketType,
      positionSide: asPositionSide(typeof g.position_side === "string" ? g.position_side : null),
      metrics: metricPairs(
        {
          decisions: asNumber(g.decisions) ?? 0,
          simulated_pnl_pct: asNumber(g.simulated_pnl_pct),
        },
        {
          trades: asNumber(g.live_trades) ?? 0,
          net_pnl_pct: asNumber(g.live_net_pnl_pct),
        },
      ),
    }];
  });
}

function parseParamChanges(raw: unknown): LabParamChange[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const row = item as { key?: unknown; before?: unknown; after?: unknown };
    if (typeof row.key !== "string") return [];
    return [{ key: row.key, before: row.before, after: row.after }];
  });
}

export function fromWireLabCandidate(w: WireLabCandidate): LabCandidate {
  const metrics = (w.metrics ?? {}) as Record<string, unknown>;
  const summary = (metrics.summary && typeof metrics.summary === "object"
    ? metrics.summary
    : metrics) as { shadow?: LabSideMetrics; live?: LabSideMetrics };
  const progress = w.shadow_progress ?? 0;
  const target = w.shadow_days_target ?? 14;
  return {
    id: String(w.id),
    title: w.name,
    description: w.description ?? null,
    source: w.source,
    stage: asLabStage(w.stage),
    params: (w.params ?? {}) as Record<string, unknown>,
    shadowProgressPct: Math.round(progress * 100),
    shadowDays: Math.round(progress * target),
    metrics: metricPairs(summary.shadow ?? {}, summary.live ?? {}),
    metricGroups: parseMetricGroups(metrics),
    createdAt: (w.created_at ?? "").slice(0, 10),
    promotable: w.promote_eligible,
    blockReason: w.promote_blocked_reason ?? undefined,
    rollbackReason: w.rollback_reason ?? null,
    historyStatus: asHistoryStatus(w.history_status),
    historyResult: w.history_result ?? null,
    historyCheckedAt: w.history_checked_at ?? null,
    baseVersionId: w.base_version_id ?? null,
    appliedVersionId: w.applied_version_id ?? null,
    evidenceJson: w.evidence_json ?? null,
    paramChanges: parseParamChanges(w.param_changes),
    sampleScope: w.sample_scope ?? null,
    sampleCount: w.sample_count ?? null,
    generatedAt: w.generated_at ?? null,
  };
}

export function fromWireLabHistory(w: WireLabHistory): LabHistoryItem {
  const a = (w.action ?? "").toLowerCase();
  const kind: LabHistoryItem["kind"] = a.includes("promote")
    ? "promote"
    : a.includes("rollback")
      ? "rollback"
      : a.includes("pause")
        ? "pause"
        : a.includes("resume")
          ? "resume"
          : a.includes("history")
            ? "history"
            : a.includes("version")
              ? "version"
              : a.includes("degrade")
                ? "degrade"
                : "retire";
  return {
    ts: (w.at ?? "").slice(0, 10),
    kind,
    title: w.candidate_name ?? `候选 #${w.candidate_id}`,
    note: [w.reason, w.operator].filter(Boolean).join(" · ") || undefined,
  };
}

export function fromWireLabLearningRecord(w: WireLabLearningRecord): LabLearningRecord {
  const marketType = asMarketType(w.market_type);
  const futures = marketType !== "SPOT";
  return {
    id: String(w.id),
    tradeId: String(w.trade_id),
    symbol: w.symbol,
    assetClass: asAssetClass(w.asset_class),
    marketType,
    positionSide: asPositionSide(w.position_side),
    tradingMode: w.trading_mode,
    regimeAtOpen: w.regime_at_open,
    regimeAtClose: w.regime_at_close,
    reasoningText: w.reasoning_missing ? null : w.reasoning_text,
    reasoningMissing: Boolean(w.reasoning_missing),
    pnl: w.pnl,
    pnlPct: w.pnl_pct,
    fundingFeePnl: futures ? w.funding_fee_pnl : null,
    pnlIncludesFunding: futures ? Boolean(w.pnl_includes_funding) : false,
    exitReason: w.exit_reason,
    parameterVersionId: w.parameter_version_id,
    decisionId: w.decision_id == null ? null : String(w.decision_id),
    openedAt: w.opened_at,
    closedAt: w.closed_at,
  };
}

function asCanaryScope(raw: { symbols?: string[] } | null | undefined): LabCanaryScope | null {
  if (!raw || !Array.isArray(raw.symbols)) return null;
  return { symbols: raw.symbols.filter((s) => typeof s === "string") };
}

export function fromWireLabVersion(w: WireLabVersion): LabVersion {
  return {
    versionId: w.version_id,
    tradingMode: w.trading_mode,
    slot: asLabSlot(w.slot),
    changeType: w.change_type,
    changes: parseParamChanges(w.changes),
    previousVersionId: w.previous_version_id,
    appliedAt: w.applied_at,
    rolledBackAt: w.rolled_back_at,
    triggerSource: w.trigger_source,
    approvedBy: w.approved_by,
    candidateId: w.candidate_id,
    canaryScope: asCanaryScope(w.canary_scope),
    isCurrentLive: Boolean(w.is_current_live),
    isCurrentCanary: Boolean(w.is_current_canary),
  };
}

export function fromWireLabActiveVersions(w: WireLabActiveVersions): LabActiveVersions {
  return {
    tradingMode: w.trading_mode,
    live: w.live ? fromWireLabVersion(w.live) : null,
    canary: w.canary ? fromWireLabVersion(w.canary) : null,
  };
}

export function fromWireLabEvolutionStatus(w: WireLabEvolutionStatus): LabEvolutionStatus {
  return {
    state: w.state === "paused" ? "paused" : "running",
    pausedAt: w.paused_at,
    pausedBy: w.paused_by,
    pauseReason: w.pause_reason,
    lastCycleAt: w.last_cycle_at,
    lastCycleResult: w.last_cycle_result,
    tradingMode: w.trading_mode,
  };
}

// ---------- 审计 / 日报（无 response_model 的端点，手写 wire 接口） ----------
export interface WireAuditLog {
  id: number;
  actor: string | null;
  action: string;
  resource_type?: string | null;
  resource_id?: string | number | null;
  created_at?: string | null;
}

export function fromWireAuditLog(w: WireAuditLog): AuditLog {
  const res = [w.resource_type, w.resource_id].filter(Boolean).join(" #");
  return {
    id: String(w.id),
    ts: timePart(w.created_at),
    actor: w.actor ?? "system",
    action: w.action,
    detail: res ? `${w.action} · ${res}` : w.action,
    system: w.actor == null,
  };
}

export interface WireReport {
  id: number;
  report_date: string;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate?: number | null;
  total_pnl: number;
  total_pnl_pct: number;
  max_drawdown?: number | null;
  risk_events_count?: number | null;
}

export function fromWireReport(w: WireReport): DailyReport {
  const wr = w.win_rate != null ? `${(w.win_rate * 100).toFixed(0)}%` : "—";
  return {
    id: String(w.id),
    date: w.report_date,
    // 后端日报暂无 LLM 叙述字段，由统计合成（待 AI 日报叙述落地后替换）
    narrative:
      `本日执行 ${w.total_trades} 笔交易（盈 ${w.winning_trades} / 亏 ${w.losing_trades}，胜率 ${wr}），` +
      `净盈亏 ${w.total_pnl >= 0 ? "+" : ""}${w.total_pnl.toFixed(2)} USDT（${w.total_pnl_pct >= 0 ? "+" : ""}${w.total_pnl_pct.toFixed(2)}%）。` +
      (w.max_drawdown != null ? `当日最大回撤 ${w.max_drawdown.toFixed(2)}%。` : "") +
      (w.risk_events_count ? `风控事件 ${w.risk_events_count} 次。` : "风控无异常。"),
    pnl: w.total_pnl,
    trades: w.total_trades,
  };
}

// ---------- Agent（handoff 3.4） ----------
export interface WireAgentHistoryItem {
  invocation_id: number;
  message: string;
  answer: string;
  tools?: string[] | null;
  pending_action_id?: number | null;
  occurred_at?: string | null;
}

// ---------- 设置 ----------
export type WireExchangeSettings = S["ExchangeSettingsOut"];
export type WireExchangeTest = S["ExchangeTestOut"];
export type WireLlmSettings = S["LlmSettingsOut"];
export type WireLlmTest = S["LlmTestOut"];
export type WireNotificationSettings = S["NotificationSettingsOut"];

export function fromWireExchangeSettings(
  w: WireExchangeSettings,
): ExchangeSettings {
  const net = (n?: { api_key_masked?: string | null; has_secret?: boolean }) => ({
    apiKeyMasked: n?.api_key_masked ?? null,
    hasSecret: n?.has_secret ?? false,
  });
  return {
    network: w.network === "mainnet" ? "mainnet" : "testnet",
    apiKeyMasked: w.api_key_masked ?? null,
    hasSecret: w.has_secret ?? false,
    mainnet: net(w.mainnet),
    testnet: net(w.testnet),
  };
}

export function fromWireExchangeTest(w: WireExchangeTest): ExchangeTestResult {
  const p = (w.permissions ?? null) as
    | { read?: boolean; trade?: boolean; withdraw?: boolean }
    | null;
  return {
    ok: w.ok,
    permissions: p
      ? {
          read: p.read ?? false,
          trade: p.trade ?? false,
          withdraw: p.withdraw ?? false,
        }
      : null,
    warning: w.warning ?? null,
    error: w.error ?? null,
  };
}

export function fromWireLlmSettings(w: WireLlmSettings): LlmSettings {
  return {
    model: w.model ?? "",
    baseUrl: w.base_url ?? "",
    apiKeyMasked: w.api_key_masked ?? null,
    temperature: w.temperature ?? 0.3,
    timeoutSeconds: w.timeout_seconds ?? 30,
    agentModels: w.agent_models ?? {},
  };
}

export function fromWireLlmTest(w: WireLlmTest): LlmTestResult {
  return { ok: w.ok, latencyMs: w.latency_ms ?? null, error: w.error ?? null };
}

export function fromWireNotificationSettings(
  w: WireNotificationSettings,
): NotificationSettings {
  return {
    channels: w.channels ?? {},
    subscriptions: w.subscriptions ?? {},
    telegramBotTokenMasked: w.telegram_bot_token_masked ?? null,
    telegramChatId: w.telegram_chat_id ?? null,
    minSeverity: w.min_severity ?? null,
  };
}

// ---------- 用户 / 权限 ----------
const ROLE_ALIAS: Record<string, User["role"]> = {
  owner: "owner",
  admin: "admin",
  trader: "trader",
  viewer: "viewer",
  user: "trader", // 后端过渡别名（permissions.py role_aliases）
};

export function fromWireUser(w: WireUser): User {
  return {
    id: String(w.id),
    name: w.username,
    email: w.email ?? "",
    role: ROLE_ALIAS[w.role] ?? "viewer",
    status: (w.status as User["status"]) ?? "active",
    twoFa: w.two_fa_enabled ?? false,
    lastActive: "—",
  };
}

const GROUP_KEY: Record<string, PermissionRow["group"]> = {
  交易: "trade",
  策略: "strategy",
  系统: "system",
  trade: "trade",
  strategy: "strategy",
  system: "system",
};

export function fromWireRoles(w: WireRoles): PermissionRow[] {
  return w.matrix.flatMap((g) =>
    g.items.map((it) => ({
      key: it.key,
      label: it.label,
      group: GROUP_KEY[g.group] ?? "system",
      granted: {
        owner: it.owner,
        admin: it.admin,
        trader: it.trader,
        viewer: it.viewer,
      },
    })),
  );
}
