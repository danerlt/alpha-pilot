/**
 * 领域类型 —— 基线来自仓库现有 API（positions/trades/decisions/...），
 * 差距接口契约见 AlphaPilot Design System/handoff/03_API_差距与新增接口.md。
 * mock 与真实后端共用同一套类型，后端就绪后切 VITE_API_BASE_URL 即可。
 */
import type {
  AssetClass,
  CloseReason,
  CloseState,
  MarginMode,
  MarketType,
  OrderIntent,
  PositionSide,
} from "@/lib/market";

export type {
  AssetClass,
  CloseReason,
  CloseState,
  MarginMode,
  MarketType,
  OrderIntent,
  PositionSide,
};

// ---------- 全局 / 风控 ----------
export type Regime = "trending_up" | "trending_down" | "ranging" | "chaotic";
export type RiskStateLevel = "OK" | "WARN" | "HALTED";

export interface RiskState {
  state: RiskStateLevel;
  dayLossPct: number;
  positionsPct: number;
  regime: Regime;
  unrealizedLossPct?: number;
  equityDrawdownPct?: number;
  reconciliationBlocked?: boolean;
  unprotectedPositionsCount?: number;
}

// ---------- AI 决策 ----------
export type DecisionAction = "OPEN_LONG" | "CLOSE_LONG" | "OPEN_SHORT" | "CLOSE_SHORT" | "HOLD";
export type GuardVerdict = "PASS" | "REJECT" | "DEGRADE";

export interface DecisionFeature {
  k: string;
  v: string;
  ok: boolean;
}

export interface GuardCheck {
  k: string;
  ok: boolean;
  note: string;
}

export interface Decision {
  id: string;
  ts: string; // HH:mm:ss（mock）/ ISO（真后端）
  symbol: string;
  timeframe: string;
  action: DecisionAction;
  confidence: number;
  strategy: string;
  guard: GuardVerdict;
  reason: string;
  entry?: number;
  sl?: number;
  tp?: number;
  sizePct?: string;
  features?: DecisionFeature[];
  guards?: GuardCheck[];
}

/** WS decision.progress 事件（handoff/03 §3.3） */
export type DecisionStage =
  | "snapshot"
  | "reasoning"
  | "guard"
  | "verdict"
  | "execute";

export interface DecisionProgressEvent {
  decisionId: string;
  stage: DecisionStage;
  status: "start" | "done" | "fail";
  ts: string;
  payload?: Record<string, unknown>;
}

// ---------- 持仓 / 订单 / 交易 ----------
export interface Position {
  id: string;
  symbol: string;
  side: PositionSide;
  qty: number;
  entry: number;
  mark: number;
  pnl: number;
  pnlPct: number;
  marginPct: number;
  sl: number;
  tp: number;
  age: string;
  strategy: string;
  marketType: MarketType;
  assetClass: AssetClass | null;
  markPrice: number | null;
  leverage: number | null;
  marginMode: MarginMode | null;
  marginUsdt: number | null;
  liquidationPrice: number | null;
  closeState: CloseState;
  closeReason: CloseReason;
  slOrderId?: number | null;
  slExchangeOrderId?: string | null;
  slProtectionStatus?: string;
  slLastError?: string | null;
  slSyncedAt?: string | null;
  priceUpdatedAt?: string | null;
}

export type OrderStatus = "FILLED" | "WORKING" | "PARTIAL" | "CANCELED" | "FAILED";
export type OrderType = "MARKET" | "LIMIT" | "STOP" | "TAKE_PROFIT";

export interface Order {
  id: string;
  ts: string;
  symbol: string;
  side: "BUY" | "SELL";
  type: OrderType;
  qty: number;
  price: number;
  status: OrderStatus;
  marketType: MarketType;
  assetClass: AssetClass | null;
  positionSide: PositionSide | null;
  reduceOnly: boolean;
  intent: OrderIntent | null;
  leverage: number | null;
  filledQuantity: number;
}

export interface Trade {
  id: string;
  ts: string;
  symbol: string;
  action: "OPEN_LONG" | "CLOSE_LONG" | "OPEN_SHORT" | "CLOSE_SHORT";
  qty: number;
  entry: number;
  exit?: number;
  pnl?: number;
  pnlPct?: number;
  exitType?: "TP" | "SL" | "MANUAL" | "AI";
  strategy: string;
  marketType: MarketType;
  assetClass: AssetClass | null;
  positionSide: PositionSide;
  leverage: number | null;
  fundingPnl: number | null;
}

// ---------- 守卫预检（handoff/03 §3.2） ----------
export interface PrecheckItem {
  check: string;
  pass: boolean;
  note: string;
  /** 服务端权威分类：physical=物理/资金铁律不可覆盖；breaker=熔断可强口令覆盖；soft=软约束可普通确认覆盖 */
  category: "physical" | "breaker" | "soft";
}

export interface PrecheckResult {
  verdict: GuardVerdict;
  items: PrecheckItem[];
}

export interface OrderTicketPayload {
  symbol: string;
  marketType: MarketType;
  side: "BUY" | "SELL";
  intent: OrderIntent;
  type: "MARKET" | "LIMIT" | "STOP";
  qty: number;
  price?: number;
  sl?: number;
  tp?: number;
  leverage?: number;
  marginMode?: MarginMode;
  reduceOnly: boolean;
  /** 人工覆盖的守卫失败项 key 列表（服务端按 allowlist 交集裁决，物理项与缺 SL 铁律不可覆盖） */
  overrideChecks?: string[];
}

export interface OrderCancelResult {
  orderId: string;
  status: string;
  filledQuantity: number;
  message: string | null;
}

// ---------- 账户 ----------
export interface AccountSnapshot {
  ts: string;
  equity: number;
}

export interface AccountOverview {
  equity: number;
  equityChange: number;
  equityChangePct: number;
  todayPnl: number;
  todayPnlPct: number;
  weekPnl: number;
  weekPnlPct: number;
  mtdPnl: number;
  mtdPnlPct: number;
  tradesToday: number;
  winRate: number;
  sharpe: number;
  maxDD: number;
  avgHold: string;
}

// ---------- 行情（handoff/03 §3.1） ----------
export interface MarketSymbol {
  symbol: string;
  price: number;
  changePct24h: number;
  volume24h: number;
  hasPosition: boolean;
  regime: Regime;
  assetClass: AssetClass | null;
  marketType: MarketType;
  status: string | null;
}

export interface Kline {
  t: number; // epoch ms
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
}

export interface Ticker {
  symbol: string;
  marketType: MarketType;
  lastPrice: number;
  high24h: number;
  low24h: number;
  volume24h: number;
  markPrice: number | null;
  indexPrice: number | null;
  fundingRate: number | null;
  openInterest: number | null;
  nextFundingIn: string;
}

export interface OrderBookLevel {
  price: number;
  qty: number;
}

export interface OrderBook {
  bids: OrderBookLevel[];
  asks: OrderBookLevel[];
}

export interface RecentTrade {
  ts: string;
  price: number;
  qty: number;
  side: "BUY" | "SELL";
}

// ---------- 事件流 ----------
export type EventKind =
  | "ai"
  | "guard"
  | "fill"
  | "order"
  | "breaker"
  | "system";

export type EventTone = "mint" | "rose" | "amber" | "violet" | "cyan" | "fg";

export interface EventItem {
  id: string;
  ts: string;
  kind: EventKind;
  msg: string;
  tone: EventTone;
}

// ---------- 绩效（handoff/03 §3.8） ----------
export interface PerformanceSummary {
  netReturnPct: number;
  hodlBtcReturnPct: number;
  sharpe: number;
  sortino: number;
  maxDD: number;
  winRate: number;
  profitFactor: number;
  trades: number;
  netPnl: number;
  todayTrades: number;
  avgHold: string;
  weekPnl: number;
  monthPnl: number;
  curve: { ts: string; strategy: number; hodl: number }[];
}

export interface MonthlyPnl {
  month: string;
  pnl: number;
  trades?: number;
}

export type AttributionDim = "symbol" | "strategy" | "trigger";

export interface AttributionRow {
  key: string;
  trades: number;
  pnl: number;
  winRate: number;
}

// ---------- 策略与风控 ----------
export interface StrategyCard {
  id: string;
  name: string;
  enabled: boolean;
  regimes: Regime[];
  desc: string;
}

export interface HardLimit {
  key: string;
  label: string;
  value: string;
  desc: string;
}

export interface RiskLimits {
  maxPositionSizePct: number;
  maxDailyLossPct: number;
  maxConsecutiveLosses: number;
  maxSingleRiskPct: number;
  minRrRatio: number | null;
  slAtrMinMult: number | null;
  slAtrMaxMult: number | null;
  maxLeverageCrypto: number | null;
  maxLeverageStockToken: number | null;
  marginModeDefault: MarginMode | null;
  maxFuturesMarginPct: number | null;
  maxFuturesGrossExposurePct: number | null;
  maxFuturesIsolatedUnrealizedLossPct: number | null;
  maxSpotUnrealizedLossPct: number | null;
  maxTotalUnrealizedLossPct: number | null;
  maxTotalEquityDrawdownPct: number | null;
}

export interface OnboardingSummary {
  tradingMode: string;
  status: string;
  completed: boolean;
  completedAt: string | null;
  lastCheckPassed: boolean;
}

export interface OnboardingCheckItem {
  checkKey: string;
  level: "PASS" | "WARNING" | "BLOCKING";
  reason: string;
}

export interface OnboardingStatus {
  id: number;
  accountId: number;
  tradingMode: string;
  status: string;
  completedAt: string | null;
  lastCheckPassed: boolean;
  checks: OnboardingCheckItem[];
  canComplete: boolean;
}

export interface ReconciliationRun {
  id: number;
  tradingMode: string;
  triggerSource: string;
  status: string;
  severity: string;
  discrepancyCount: number;
  criticalCount: number;
  resolved: boolean;
  startedAt: string;
  finishedAt: string | null;
  errorMessage: string | null;
}

export interface ReconciliationItem {
  id: number;
  runId: number;
  category: string;
  symbol: string;
  marketType: string;
  discrepancyType: string;
  severity: string;
  detail: string;
}

export interface UnrealizedPnlRisk {
  tradingMode: string;
  maxSingleFuturesLossPct: number;
  maxSingleSpotLossPct: number;
  totalUnrealizedLossPct: number;
  totalEquityDrawdownPct: number;
  maxFuturesIsolatedUnrealizedLossPct: number;
  maxSpotUnrealizedLossPct: number;
  maxTotalUnrealizedLossPct: number;
  maxTotalEquityDrawdownPct: number;
  state: string;
  marketDataStale: boolean;
  breakerActive: boolean;
  activeBreakerEventId: number | null;
}

export interface RiskLimitChange {
  key: keyof RiskLimits;
  wireKey: string;
  label: string;
  before: string;
  after: string;
}

export interface EmergencyStopAccepted {
  taskId: string;
  engine: "paused";
}

export interface EmergencyStopStepItem {
  id?: string | number;
  symbol?: string;
  reason?: string;
  message?: string;
}

export interface EmergencyStopResult {
  engine: "paused" | string;
  cancelOrders: { ok: EmergencyStopStepItem[]; failed: EmergencyStopStepItem[] };
  closePositions: { ok: EmergencyStopStepItem[]; failed: EmergencyStopStepItem[] };
  status: "completed" | "partial" | string;
}

export interface EngineStatus {
  state: "active" | "paused" | string;
}

export interface HealthStatus {
  status: string;
  tradingMode: string | null;
  version: string | null;
}

export type EngineHeartbeatStatus = "available" | "unavailable" | "starting";

export interface LoopHeartbeat {
  lastOkAt: string | null;
  intervalSeconds: number;
  staleAfterSeconds: number;
  ageSeconds: number | null;
  stale: boolean;
}

export interface EngineHeartbeat {
  tradingMode: string;
  engineStatus: EngineHeartbeatStatus;
  checkedAt: string;
  positionMonitor: LoopHeartbeat;
  strategyLoop: LoopHeartbeat & { lastResult: string | null };
  unavailableReasons: string[];
  graceStartedAt: string;
}

export interface TaskStatus {
  taskId: string;
  status: string;
  result: EmergencyStopResult | null;
  errorMessage: string | null;
}

export interface SymbolConfig {
  symbol: string;
  enabled: boolean;
  maxPositionPct: number;
}

// ---------- 策略实验室（契约 v1，issue #10） ----------
export type LabStage = "QUEUED" | "SHADOW" | "CANARY" | "LIVE" | "RETIRED" | "ROLLED_BACK";
export type LabSource = "manual" | "auto_cycle" | "auto_triggered";
export type HistoryStatus = "pending" | "running" | "passed" | "failed";
export type EvolutionState = "running" | "paused";
export type LabSlot = "live" | "canary";
export type LabChangeType = "lab_canary" | "lab_live" | "lab_rollback" | "manual_overlay";

export interface LabMetricPair {
  k: string;
  shadow: number | string;
  live: number | string;
  better: "shadow" | "live" | "tie";
}

export interface LabMetricGroup {
  assetClass: AssetClass | null;
  marketType: MarketType;
  positionSide: PositionSide;
  metrics: LabMetricPair[];
}

export interface LabParamChange {
  key: string;
  before: unknown;
  after: unknown;
}

export interface LabSampleScope {
  from?: string;
  to?: string;
  tradingMode?: string;
  [key: string]: unknown;
}

export interface LabHistoryResult {
  [key: string]: unknown;
}

export interface LabCandidate {
  id: string;
  title: string;
  description: string | null;
  source: string;
  stage: LabStage;
  params: Record<string, unknown>;
  shadowProgressPct: number;
  shadowDays: number;
  metrics: LabMetricPair[];
  metricGroups: LabMetricGroup[];
  createdAt: string;
  promotable: boolean;
  blockReason?: string;
  rollbackReason: string | null;
  historyStatus: HistoryStatus | null;
  historyResult: LabHistoryResult | null;
  historyCheckedAt: string | null;
  baseVersionId: number | null;
  appliedVersionId: number | null;
  evidenceJson: Record<string, unknown> | null;
  paramChanges: LabParamChange[];
  sampleScope: LabSampleScope | null;
  sampleCount: number | null;
  generatedAt: string | null;
}

export interface LabHistoryItem {
  ts: string;
  kind: "promote" | "rollback" | "retire" | "pause" | "resume" | "history" | "version" | "degrade";
  title: string;
  note?: string;
}

export interface LabLearningRecord {
  id: string;
  tradeId: string;
  symbol: string;
  assetClass: AssetClass | null;
  marketType: MarketType;
  positionSide: PositionSide;
  tradingMode: string;
  regimeAtOpen: string | null;
  regimeAtClose: string | null;
  reasoningText: string | null;
  reasoningMissing: boolean;
  pnl: number | null;
  pnlPct: number | null;
  fundingFeePnl: number | null;
  pnlIncludesFunding: boolean;
  exitReason: string | null;
  parameterVersionId: number | null;
  decisionId: string | null;
  openedAt: string | null;
  closedAt: string | null;
}

export interface LabLearningRecordQuery {
  symbol?: string;
  marketType?: MarketType;
  assetClass?: AssetClass;
  positionSide?: PositionSide;
  from?: string;
  to?: string;
  limit?: number;
}

export interface LabCanaryScope {
  symbols: string[];
}

export interface LabVersion {
  versionId: number;
  tradingMode: string;
  slot: LabSlot;
  changeType: string;
  changes: LabParamChange[];
  previousVersionId: number | null;
  appliedAt: string | null;
  rolledBackAt: string | null;
  triggerSource: string | null;
  approvedBy: string | null;
  candidateId: number | null;
  canaryScope: LabCanaryScope | null;
  isCurrentLive: boolean;
  isCurrentCanary: boolean;
}

export interface LabActiveVersions {
  tradingMode: string;
  live: LabVersion | null;
  canary: LabVersion | null;
}

export interface LabRollbackRequest {
  reason: string;
  slot: LabSlot;
  targetVersionId?: number | null;
}

export interface LabEvolutionStatus {
  state: EvolutionState;
  pausedAt: string | null;
  pausedBy: string | null;
  pauseReason: string | null;
  lastCycleAt: string | null;
  lastCycleResult: string | null;
  tradingMode: string;
}

// ---------- 审计 / 报告 ----------
export interface AuditLog {
  id: string;
  ts: string;
  actor: string;
  action: string;
  detail: string;
  system: boolean;
}

export interface DailyReport {
  id: string;
  date: string;
  narrative: string;
  pnl: number;
  trades: number;
}

// ---------- 认证 / 用户 / RBAC（handoff/03 §3.7） ----------
export type Role = "owner" | "admin" | "trader" | "viewer";
export type UserStatus = "active" | "pending" | "disabled";

export interface User {
  id: string;
  name: string;
  email: string;
  role: Role;
  status: UserStatus;
  twoFa: boolean;
  lastActive: string;
}

export interface PermissionRow {
  key: string;
  label: string;
  group: "trade" | "strategy" | "system";
  granted: Record<Role, boolean>;
}

// ---------- 设置（handoff/03 §3.6，与后端 P4 契约对齐） ----------
export interface ExchangeNetworkState {
  apiKeyMasked: string | null;
  hasSecret: boolean;
}

export interface ExchangeSettings {
  network: "testnet" | "mainnet"; // 当前系统运行网络
  apiKeyMasked: string | null; // 向后兼容：当前网络的
  hasSecret: boolean;
  mainnet: ExchangeNetworkState;
  testnet: ExchangeNetworkState;
}

export interface ExchangeTestResult {
  ok: boolean;
  permissions: { read: boolean; trade: boolean; withdraw: boolean } | null;
  warning: string | null;
  error: string | null;
}

export interface LlmSettings {
  model: string;
  baseUrl: string;
  apiKeyMasked: string | null;
  temperature: number;
  timeoutSeconds: number;
  agentModels: Record<string, string>;
}

export interface LlmTestResult {
  ok: boolean;
  latencyMs: number | null;
  error: string | null;
}

export interface NotificationSettings {
  channels: Record<string, boolean>;
  subscriptions: Record<string, boolean>;
  telegramBotTokenMasked: string | null;
  telegramChatId: string | null;
  minSeverity: string | null;
}

// ---------- Pilot AI 对话（handoff/03 §3.4） ----------
export interface ChatToolCall {
  name: string;
  status: "running" | "done";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  tools?: ChatToolCall[];
  pendingAction?: { id: string; label: string; applied?: boolean };
}
