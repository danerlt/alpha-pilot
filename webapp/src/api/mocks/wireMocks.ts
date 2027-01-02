/**
 * 领域 mock 数据 → wire 形状（真实后端契约）。仅 MSW handlers 使用，
 * 保证 mock 响应与真实后端字节级同构（adapter 全链路被 mock 覆盖）。
 */
import type {
  AuditLog,
  DailyReport,
  Decision,
  EventItem,
  Kline,
  LabCandidate,
  LabEvolutionStatus,
  LabHistoryItem,
  LabLearningRecord,
  LabVersion,
  MarketSymbol,
  MonthlyPnl,
  Order,
  PermissionRow,
  Position,
  RiskState,
  Ticker,
  Trade,
  User,
} from "../types";
import type {
  WireAttribution,
  WireCatchup,
  WireDecision,
  WireDecisionDetail,
  WireKline,
  WireMarketSymbol,
  WireMonthlyPnl,
  WireOrder,
  WirePerfSummary,
  WirePosition,
  WireRiskLimits,
  WireRiskState,
  WireRoles,
  WireTicker,
  WireTrade,
  WireUser,
} from "../wire";
import { mockAccount, mockAttribution, mockPerformance } from "../mock/data";

function isoToday(hms: string): string {
  const d = new Date();
  const [h = "0", m = "0", s = "0"] = hms.split(":");
  d.setHours(Number(h), Number(m), Number(s), 0);
  return d.toISOString();
}

export function toWireRiskState(r: RiskState): WireRiskState {
  return {
    state: r.state,
    day_loss_pct: r.dayLossPct,
    positions_pct: r.positionsPct,
    regime: r.regime,
    unrealized_loss_pct: r.unrealizedLossPct ?? 0,
    equity_drawdown_pct: r.equityDrawdownPct ?? 0,
    reconciliation_blocked: r.reconciliationBlocked ?? false,
    unprotected_positions_count: r.unprotectedPositionsCount ?? 0,
  };
}

export function toWireAccount() {
  return {
    total_balance_usdt: mockAccount.equity,
    available_balance_usdt: mockAccount.equity * 0.85,
    unrealized_pnl: 52.82,
    daily_pnl: mockAccount.todayPnl,
    daily_pnl_pct: mockAccount.todayPnlPct,
    snapshot_at: new Date().toISOString(),
    message: null,
  };
}

export function toWirePosition(p: Position): WirePosition {
  return {
    id: Number(p.id.replace(/\D/g, "")) || 1,
    symbol: p.symbol,
    quantity: p.qty,
    entry_price: p.entry,
    current_price: p.mark,
    stop_loss: p.sl,
    take_profit: p.tp,
    unrealized_pnl: p.pnl,
    unrealized_pnl_pct: p.pnlPct,
    opened_at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
    strategy_mode: p.strategy,
    position_pct: p.marginPct,
    side: p.side,
    market_type: p.marketType,
    asset_class: p.assetClass,
    mark_price: p.markPrice,
    leverage: p.leverage,
    margin_mode: p.marginMode,
    margin_usdt: p.marginUsdt,
    liquidation_price: p.liquidationPrice,
    close_state: p.closeState,
    close_reason: p.closeReason,
    sl_order_id: p.slOrderId ?? null,
    sl_exchange_order_id: p.slExchangeOrderId ?? null,
    sl_protection_status: p.slProtectionStatus ?? "PENDING",
    sl_last_error: p.slLastError ?? null,
    sl_synced_at: p.slSyncedAt ?? null,
    price_updated_at: p.priceUpdatedAt ?? null,
  } as WirePosition;
}

export function toWireTrade(t: Trade): WireTrade {
  return {
    id: Number(t.id.replace(/\D/g, "")) || 1,
    symbol: t.symbol,
    quantity: t.qty,
    entry_price: t.entry,
    exit_price: t.exit ?? t.entry,
    pnl: t.pnl ?? 0,
    pnl_pct: t.pnlPct ?? 0,
    exit_reason: t.exitType ?? "AI",
    strategy_mode: t.strategy,
    opened_at: new Date(Date.now() - 5 * 3_600_000).toISOString(),
    closed_at: new Date(Date.now() - 3 * 3_600_000).toISOString(),
    holding_seconds: 7200,
    market_type: t.marketType,
    asset_class: t.assetClass,
    position_side: t.positionSide,
    leverage: t.leverage,
    funding_pnl: t.fundingPnl,
  } as WireTrade;
}

export function toWireDecision(d: Decision): WireDecision {
  return {
    id: Number(d.id.replace(/\D/g, "")) || 1,
    symbol: d.symbol,
    timeframe: d.timeframe,
    action: d.action,
    guard_verdict: d.guard,
    confidence: d.confidence,
    entry_price: d.entry ?? null,
    stop_loss: d.sl ?? null,
    take_profit: d.tp ?? null,
    position_size_pct: d.sizePct ? parseFloat(d.sizePct) : null,
    strategy_mode: d.strategy,
    reasoning: [d.reason],
    risk_note: null,
    is_fallback: d.guard === "DEGRADE",
    decided_at: isoToday(d.ts),
  } as WireDecision;
}

export function toWireDecisionDetail(d: Decision): WireDecisionDetail {
  return {
    ...toWireDecision(d),
    entry_type: "MARKET",
    entry_price: d.entry ?? null,
    stop_loss: d.sl ?? null,
    take_profit: d.tp ?? null,
    position_size_pct: d.sizePct ? parseFloat(d.sizePct) : null,
    source: "ai",
    llm_provider: "deepseek",
    llm_model: "deepseek-v4-pro",
    tokens_used: 1820,
    latency_ms: 940,
    features: Object.fromEntries((d.features ?? []).map((f) => [f.k, f.v])),
    reviews: [],
    guard_events: (d.guards ?? [])
      .filter((g) => !g.ok)
      .map((g, i) => ({
        id: i + 1,
        event_type: g.k,
        description: g.note,
        triggered_at: isoToday(d.ts),
        resolved: false,
      })),
    orders: [],
    position_ids: [],
  } as unknown as WireDecisionDetail;
}

export function toWireMarketSymbol(s: MarketSymbol): WireMarketSymbol {
  return {
    symbol: s.symbol,
    base_asset: s.symbol.replace("USDT", ""),
    last_price: s.price,
    price_change_pct: s.changePct24h,
    quote_volume_24h: s.volume24h,
    has_position: s.hasPosition,
    regime: s.regime,
    asset_class: s.assetClass,
    market_type: s.marketType,
    status: s.status,
  };
}

export function toWireKline(k: Kline): WireKline {
  return {
    open_time: new Date(k.t).toISOString(),
    open: k.o,
    high: k.h,
    low: k.l,
    close: k.c,
    volume: k.v,
  };
}

export function toWireTicker(t: Ticker): WireTicker {
  return {
    symbol: t.symbol,
    last_price: t.lastPrice,
    price_change_pct: null,
    high_24h: t.high24h,
    low_24h: t.low24h,
    volume_24h: t.volume24h,
    quote_volume_24h: null,
    mark_price: t.markPrice,
    index_price: t.indexPrice,
    funding_rate: t.fundingRate,
    next_funding_time: t.marketType === "SPOT" ? null : new Date(Date.now() + 3 * 3_600_000).toISOString(),
    open_interest: t.openInterest,
    market_type: t.marketType,
  };
}

export function toWireOrder(o: Order): WireOrder {
  return {
    id: Number(o.id.replace(/\D/g, "")) || 1,
    symbol: o.symbol,
    side: o.side,
    order_type: o.type,
    status: o.status === "PARTIAL" ? "partially_filled" : o.status === "FAILED" ? "failed" : o.status === "WORKING" ? "pending" : o.status === "CANCELED" ? "cancelled" : "filled",
    quantity: o.qty,
    price: o.price,
    avg_fill_price: o.status === "FILLED" ? o.price : null,
    trace_id: `manual:mock:${o.id}`,
    position_id: null,
    ai_decision_id: null,
    submitted_at: isoToday(o.ts.includes(":") ? o.ts : "14:23:09"),
    filled_at: o.status === "FILLED" ? isoToday("14:23:09") : null,
    market_type: o.marketType,
    asset_class: o.assetClass,
    position_side: o.positionSide,
    reduce_only: o.reduceOnly,
    intent: o.intent,
    leverage: o.leverage,
    filled_quantity: o.filledQuantity,
  } as WireOrder;
}

export function toWireCatchup(events: EventItem[]): WireCatchup {
  return {
    events: events.map((e) => ({
      event_id: e.id,
      event_type: `mock.${e.kind}`,
      envelope: {
        event_id: e.id,
        event_type: `mock.${e.kind}`,
        occurred_at: isoToday(e.ts),
        payload: { message: e.msg },
      },
    })),
    count: events.length,
    limit: 200,
  } as unknown as WireCatchup;
}

export const wireRiskLimits: WireRiskLimits = {
  max_position_size_pct: 0.2,
  max_daily_loss_pct: 0.03,
  max_consecutive_losses: 3,
  max_single_risk_pct: 0.01,
  min_rr_ratio: 1.5,
  sl_atr_min_mult: 1.0,
  sl_atr_max_mult: 3.0,
  max_leverage_crypto: 5,
  max_leverage_stock_token: 3,
  margin_mode_default: "ISOLATED",
  max_futures_margin_pct: 0.15,
  max_futures_gross_exposure_pct: 0.5,
};

export function toWirePerfSummary(): WirePerfSummary {
  const p = mockPerformance;
  const base = 110000;
  return {
    range_days: 90,
    net_return_pct: p.netReturnPct,
    hodl_return_pct: p.hodlBtcReturnPct,
    vs_hodl_pct: p.netReturnPct - p.hodlBtcReturnPct,
    sharpe: p.sharpe,
    sortino: p.sortino,
    max_drawdown_pct: p.maxDD,
    win_rate: p.winRate,
    profit_factor: p.profitFactor,
    trades: 85,
    net_pnl: 8934.5,
    today_trades: 7,
    avg_holding_seconds: 8040,
    week_pnl: 5420.11,
    month_pnl: 8934.5,
    // 后端 curve 为绝对权益 + 归一 HODL；由 mock 百分比曲线反推
    curve: p.curve.map((c) => ({
      ts: c.ts,
      equity: base * (1 + c.strategy / 100),
      hodl: base * (1 + c.hodl / 100),
    })),
  };
}

export function toWireMonthly(m: MonthlyPnl): WireMonthlyPnl {
  return { month: m.month, pnl: m.pnl, trades: m.trades ?? 12 };
}

export function wireAttribution(dim: string): WireAttribution[] {
  return (mockAttribution[dim] ?? []).map((r) => ({
    key: r.key,
    trades: r.trades,
    net_pnl: r.pnl,
    win_rate: r.winRate,
  }));
}

function parsePct(v: string | number): number | null {
  if (typeof v === "number") return v;
  const n = parseFloat(v.replace("%", ""));
  return Number.isNaN(n) ? null : n;
}

function sideFromPairs(metrics: LabCandidate["metrics"], side: "shadow" | "live") {
  const get = (k: string) => metrics.find((m) => m.k.includes(k));
  const trades = get("交易数");
  const pnl = get("净收益");
  const wr = get("胜率");
  const wrNum = (v: string | number | undefined) => {
    const n = v == null ? null : parsePct(v);
    return n == null ? null : n > 1 ? n / 100 : n;
  };
  if (side === "shadow") {
    return {
      decisions: typeof trades?.shadow === "number" ? trades.shadow : 0,
      simulated_pnl_pct: pnl ? parsePct(pnl.shadow) : null,
      win_rate: wrNum(wr?.shadow),
    };
  }
  return {
    trades: typeof trades?.live === "number" ? trades.live : 0,
    net_pnl_pct: pnl ? parsePct(pnl.live) : null,
    win_rate: wrNum(wr?.live),
  };
}

export function toWireLabCandidate(c: LabCandidate) {
  return {
    id: Number(c.id.replace(/\D/g, "")) || 1,
    name: c.title,
    description: c.description,
    source: c.source,
    stage: c.stage,
    params: c.params,
    shadow_progress: c.shadowProgressPct / 100,
    shadow_days_target: 14,
    shadow_started_at: c.stage === "QUEUED" ? null : isoToday("09:00:00"),
    promote_eligible: c.promotable,
    promote_blocked_reason: c.blockReason ?? null,
    metrics: {
      summary: {
        shadow: sideFromPairs(c.metrics, "shadow"),
        live: sideFromPairs(c.metrics, "live"),
      },
      groups: c.metricGroups.map((g) => {
        const shadow = sideFromPairs(g.metrics, "shadow");
        const live = sideFromPairs(g.metrics, "live");
        return {
          asset_class: g.assetClass,
          market_type: g.marketType,
          position_side: g.positionSide,
          decisions: shadow.decisions,
          simulated_pnl_pct: shadow.simulated_pnl_pct,
          live_trades: live.trades,
          live_net_pnl_pct: live.net_pnl_pct,
        };
      }),
      shadow: sideFromPairs(c.metrics, "shadow"),
      live: sideFromPairs(c.metrics, "live"),
    },
    rollback_reason: c.rollbackReason,
    created_at: `${c.createdAt}T09:00:00Z`,
    history_status: c.historyStatus,
    history_result: c.historyResult,
    history_checked_at: c.historyCheckedAt,
    base_version_id: c.baseVersionId,
    applied_version_id: c.appliedVersionId,
    evidence_json: c.evidenceJson,
    param_changes: c.paramChanges,
    sample_scope: c.sampleScope,
    sample_count: c.sampleCount,
    generated_at: c.generatedAt,
  };
}

export function toWireLabLearningRecord(r: LabLearningRecord) {
  return {
    id: Number(r.id.replace(/\D/g, "")) || 1,
    trade_id: r.tradeId,
    symbol: r.symbol,
    asset_class: r.assetClass,
    market_type: r.marketType,
    position_side: r.positionSide,
    trading_mode: r.tradingMode,
    regime_at_open: r.regimeAtOpen,
    regime_at_close: r.regimeAtClose,
    reasoning_text: r.reasoningText,
    reasoning_missing: r.reasoningMissing,
    pnl: r.pnl,
    pnl_pct: r.pnlPct,
    funding_fee_pnl: r.fundingFeePnl,
    pnl_includes_funding: r.pnlIncludesFunding,
    exit_reason: r.exitReason,
    parameter_version_id: r.parameterVersionId,
    decision_id: r.decisionId,
    opened_at: r.openedAt,
    closed_at: r.closedAt,
  };
}

export function toWireLabVersion(v: LabVersion) {
  return {
    version_id: v.versionId,
    trading_mode: v.tradingMode,
    slot: v.slot,
    change_type: v.changeType,
    changes: v.changes,
    previous_version_id: v.previousVersionId,
    applied_at: v.appliedAt,
    rolled_back_at: v.rolledBackAt,
    trigger_source: v.triggerSource,
    approved_by: v.approvedBy,
    candidate_id: v.candidateId,
    canary_scope: v.canaryScope,
    is_current_live: v.isCurrentLive,
    is_current_canary: v.isCurrentCanary,
  };
}

export function toWireLabEvolution(s: LabEvolutionStatus) {
  return {
    state: s.state,
    paused_at: s.pausedAt,
    paused_by: s.pausedBy,
    pause_reason: s.pauseReason,
    last_cycle_at: s.lastCycleAt,
    last_cycle_result: s.lastCycleResult,
    trading_mode: s.tradingMode,
  };
}

export function toWireLabHistory(h: LabHistoryItem) {
  return {
    action: h.kind,
    candidate_id: 1,
    candidate_name: h.title,
    stage: h.kind === "promote" ? "live" : "retired",
    reason: h.note ?? null,
    operator: "admin",
    at: `${h.ts}T09:00:00Z`,
  };
}

export function toWireAuditLog(a: AuditLog) {
  return {
    id: Number(a.id.replace(/\D/g, "")) || 1,
    actor: a.system ? null : a.actor,
    action: a.action,
    resource_type: a.detail.includes("决策") ? "decision" : null,
    resource_id: null,
    created_at: isoToday(a.ts),
  };
}

export function toWireReport(r: DailyReport) {
  return {
    id: Number(r.id.replace(/\D/g, "")) || 1,
    report_date: r.date,
    total_trades: r.trades,
    winning_trades: Math.round(r.trades * 0.57),
    losing_trades: r.trades - Math.round(r.trades * 0.57),
    win_rate: 0.57,
    total_pnl: r.pnl,
    total_pnl_pct: 0.98,
    max_drawdown: -1.2,
    risk_events_count: 1,
  };
}

export function toWireUser(u: User): WireUser {
  return {
    id: Number(u.id.replace(/\D/g, "")) || 1,
    username: u.name,
    email: u.email,
    role: u.role,
    status: u.status,
    two_fa_enabled: u.twoFa,
  } as WireUser;
}

export function toWireRoles(rows: PermissionRow[], currentRole: string): WireRoles {
  const groups: Record<string, PermissionRow[]> = {};
  for (const r of rows) (groups[r.group] ??= []).push(r);
  return {
    roles: ["owner", "admin", "trader", "viewer"],
    matrix: Object.entries(groups).map(([group, items]) => ({
      group,
      items: items.map((it) => ({
        key: it.key,
        label: it.label,
        owner: it.granted.owner,
        admin: it.granted.admin,
        trader: it.granted.trader,
        viewer: it.granted.viewer,
      })),
    })),
    role_aliases: { user: "trader" },
    current_role: currentRole,
  } as WireRoles;
}
