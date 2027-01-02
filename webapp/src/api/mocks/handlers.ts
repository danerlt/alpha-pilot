/**
 * MSW handlers —— dev（无后端）与测试共用的网络层 mock。
 * 响应形状与后端统一响应包严格一致（{success, code, message, data}），
 * 对应真实端点落地后：删除这里的 handler 即可，业务代码零改动。
 */
import { HttpResponse, delay, http } from "msw";
import * as mock from "../mock/data";
import * as wire from "./wireMocks";

/** 后端 ManualOrderCreate wire 形状（precheck / 下单入参） */
interface WireOrderBody {
  symbol: string;
  market_type?: string | null;
  side: "BUY" | "SELL";
  intent?: string | null;
  type: string;
  qty: number;
  price?: number | null;
  sl?: number | null;
  tp?: number | null;
  leverage?: number | null;
  margin_mode?: string | null;
  reduce_only: boolean;
}

function fail(code: string, message: string) {
  return HttpResponse.json({
    success: false,
    code,
    message,
    data: null,
    request_id: "mock",
  });
}

const engineState = { state: "active" as "active" | "paused" };
const mockAgentState = {
  agentId: null as number | null,
  draftStatus: "draft" as string,
  agents: [] as Array<Record<string, unknown>>,
  proposals: [] as Array<Record<string, unknown>>,
  versions: [] as Array<Record<string, unknown>>,
  memories: [] as Array<Record<string, unknown>>,
  messages: [] as Array<Record<string, unknown>>,
};
const cancelledOrderIds = new Set<string>();
const emergencyTasks = new Map<string, Record<string, unknown>>();

function ok(data: unknown) {
  return HttpResponse.json({
    success: true,
    code: "0",
    message: "ok",
    data,
    request_id: "mock",
  });
}

function findLabCandidate(id: string) {
  return mock.mockLabCandidates.find(
    (x) => x.id === id || String(Number(x.id.replace(/\D/g, "")) || 1) === id,
  );
}

/** 模拟网络延迟，让 loading 态可见 */
const LATENCY = 160;

/** 设置分区的会话内模块态（形状 = 后端 P4 wire 契约） */
const settingsState = {
  exchange: {
    network: "testnet" as string,
    // 两网络各自独立的脱敏（与后端 wire 契约同构）
    mainnet: { api_key_masked: "****9zK1" as string | null, has_secret: true },
    testnet: { api_key_masked: "****3f2a" as string | null, has_secret: true },
  },
  llm: {
    model: "deepseek-v4-pro",
    base_url: "https://api.deepseek.com/v1",
    api_key_masked: "****a1b2" as string | null,
    temperature: 0.3,
    timeout_seconds: 30,
    agent_models: {
      decision: "deepseek-reasoner",
      signal: "deepseek-chat",
      review: "deepseek-chat",
    } as Record<string, string>,
  },
  notify: {
    channels: { telegram: true, discord: false } as Record<string, boolean>,
    subscriptions: {
      circuit_breaker: true,
      order_filled: true,
      position_closed: true,
      daily_report: false,
    } as Record<string, boolean>,
    telegram_bot_token_masked: "****bot9",
    telegram_chat_id: "-100123456",
    min_severity: "info",
  },
};

/** 交易所设置出参：两网络各自脱敏 + 向后兼容当前网络字段（与后端 wire 同构） */
function exchangeOut() {
  const ex = settingsState.exchange;
  const cur = ex.network === "mainnet" ? ex.mainnet : ex.testnet;
  return {
    network: ex.network,
    api_key_masked: cur.api_key_masked,
    has_secret: cur.has_secret,
    mainnet: { ...ex.mainnet },
    testnet: { ...ex.testnet },
  };
}

export const handlers = [
  // ---------- 风控 / 账户（wire 形状，与真实后端同构） ----------
  http.get("/api/risk/state", async () => {
    await delay(LATENCY);
    return ok(wire.toWireRiskState(mock.mockRiskState));
  }),
  http.get("/api/account", async () => {
    await delay(LATENCY);
    return ok(wire.toWireAccount());
  }),
  http.get("/api/account/history", async () => {
    await delay(LATENCY);
    return ok([...mock.mockEquitySeries]);
  }),

  // ---------- 持仓 / 订单 / 交易 ----------
  http.get("/api/positions", async () => {
    await delay(LATENCY);
    return ok(mock.mockPositions.map(wire.toWirePosition));
  }),
  http.post("/api/commands/close-position/:id", async ({ params }) => {
    await delay(400);
    const i = mock.mockPositions.findIndex(
      (p) => String(Number(p.id.replace(/\D/g, "")) || 1) === params.id,
    );
    if (i >= 0) mock.mockPositions.splice(i, 1);
    return ok({ ok: true });
  }),
  http.patch("/api/positions/:id/sltp", async ({ params, request }) => {
    await delay(300);
    const body = (await request.json()) as { stop_loss: number; take_profit: number };
    const p = mock.mockPositions.find(
      (x) => String(Number(x.id.replace(/\D/g, "")) || 1) === params.id,
    );
    if (p) {
      p.sl = body.stop_loss;
      p.tp = body.take_profit;
    }
    return ok({ position_id: params.id, stop_loss: body.stop_loss, take_profit: body.take_profit });
  }),
  http.get("/api/orders", async ({ request }) => {
    await delay(LATENCY);
    const marketType = new URL(request.url).searchParams.get("market_type");
    const rows = mock.mockOrders.filter((o) => !marketType || o.marketType === marketType);
    return ok(rows.map(wire.toWireOrder));
  }),
  http.post("/api/orders/:id/cancel", async ({ params, request }) => {
    await delay(280);
    const body = (await request.json()) as { confirmation?: string; reason?: string };
    if (body.confirmation !== "CANCEL ORDER") {
      return fail("400002", "撤单确认口令不正确");
    }
    const id = String(params.id);
    const order = mock.mockOrders.find((o) => String(Number(o.id.replace(/\D/g, "")) || 1) === id);
    if (!order) return fail("400005", "订单不存在，无法撤销");
    if (order.status === "FILLED") return fail("600018", "订单已成交，无法撤销");
    if (order.status === "FAILED") return fail("600018", "订单已失败，无法撤销");
    if (order.status === "CANCELED" || cancelledOrderIds.has(id)) {
      return ok({ order_id: Number(id), status: "cancelled", filled_quantity: order.filledQuantity, message: null });
    }
    order.status = "CANCELED";
    cancelledOrderIds.add(id);
    const protective = order.type === "STOP" || order.type === "TAKE_PROFIT";
    return ok({
      order_id: Number(id),
      status: "cancelled",
      filled_quantity: order.filledQuantity,
      message: protective ? "已撤销止损/止盈类条件单，该持仓将失去对应保护" : null,
    });
  }),
  http.post("/api/orders/precheck", async ({ request }) => {
    await delay(350);
    const payload = (await request.json()) as WireOrderBody;
    if (!payload.market_type) return fail("600011", "手动下单必须指定 market_type");
    const price = payload.price ?? 68863;
    const notional = payload.qty * price;
    const isReduce = payload.reduce_only || payload.intent === "CLOSE_LONG" || payload.intent === "CLOSE_SHORT" || payload.intent === "REDUCE";
    // 盈亏比 (仅在止损止盈都填时才可评估)
    const rr = (() => {
      if (payload.sl == null || payload.tp == null) return null;
      const riskAmt = Math.abs(price - payload.sl);
      return riskAmt > 0 ? Math.abs(payload.tp - price) / riskAmt : null;
    })();
    // check key / category 与后端 manual_trade._category_for 同源:
    //   physical=balance/position_exists/close_quantity/duplicate_position (不可覆盖)
    //   breaker=kill_switch/daily_loss/consecutive_losses (强口令覆盖)
    //   soft=review/chaotic_regime/rr_ratio/sl_distance/position_size/single_risk/strategy_enabled (普通确认覆盖)
    const checks = [
      { check: "kill_switch", pass: true, note: "系统运行中", category: "breaker" },
      { check: "daily_loss", pass: true, note: "当日亏损 -0.48% > -3.0%", category: "breaker" },
      { check: "consecutive_losses", pass: true, note: "连亏 1/3", category: "breaker" },
      {
        check: "balance",
        pass: isReduce || notional < 25000,
        note: isReduce || notional < 25000 ? "可用余额充足" : "可用余额不足",
        category: "physical",
      },
      {
        check: "duplicate_position",
        pass: true,
        note: isReduce ? "持有可平仓位" : "无同向持仓",
        category: "physical",
      },
      {
        check: "position_size",
        pass: isReduce || notional < 20000,
        note: isReduce || notional < 20000 ? "未超单仓上限 20%" : "超出单仓上限 20%",
        category: "soft",
      },
      { check: "single_risk", pass: true, note: "单笔风险合规", category: "soft" },
      {
        check: "sl_distance",
        pass: payload.sl != null || isReduce,
        note: payload.sl != null || isReduce ? "止损距离合理" : "no sl/atr",
        category: payload.market_type !== "SPOT" && !isReduce ? "physical" : "soft",
      },
      {
        check: "asset_scope",
        pass: true,
        note: `${payload.market_type} 在第一阶段范围内`,
        category: "physical",
      },
      {
        check: "leverage_cap",
        pass: payload.market_type === "SPOT" || (payload.leverage ?? 3) <= 5,
        note: payload.market_type === "SPOT" ? "现货无杠杆" : `杠杆 ${payload.leverage ?? 3}x 未超上限`,
        category: "physical",
      },
      {
        check: "rr_ratio",
        pass: rr == null ? true : rr >= 1.5,
        note:
          rr == null
            ? "缺止损止盈, 暂不评估"
            : rr >= 1.5
              ? `盈亏比 ${rr.toFixed(2)} ≥ 1.5`
              : `盈亏比 ${rr.toFixed(2)} < 1.5`,
        category: "soft",
      },
    ];
    const pass = checks.every((i) => i.pass);
    return ok({
      verdict: pass ? "PASS" : "REJECT",
      halted: false,
      checks,
      context: {},
    });
  }),
  http.post("/api/orders", async ({ request }) => {
    await delay(500);
    const payload = (await request.json()) as WireOrderBody;
    if (!payload.market_type) return fail("600011", "手动下单必须指定 market_type");
    mock.mockOrders.unshift({
      id: `o_m${mock.mockOrders.length + 1}`,
      ts: "刚刚",
      symbol: payload.symbol,
      side: payload.side,
      type: payload.type as (typeof mock.mockOrders)[0]["type"],
      qty: payload.qty,
      price: payload.price ?? 0,
      status: payload.type === "MARKET" ? "FILLED" : "WORKING",
      marketType: (payload.market_type as (typeof mock.mockOrders)[0]["marketType"]) ?? "SPOT",
      assetClass: "CRYPTO",
      positionSide: payload.intent === "OPEN_SHORT" || payload.intent === "CLOSE_SHORT" ? "SHORT" : "LONG",
      reduceOnly: payload.reduce_only,
      intent: (payload.intent as (typeof mock.mockOrders)[0]["intent"]) ?? null,
      leverage: payload.market_type === "SPOT" ? null : payload.leverage ?? 3,
      filledQuantity: payload.type === "MARKET" ? payload.qty : 0,
    });
    return ok({
      order_id: mock.mockOrders.length,
      trace_id: "manual:mock",
      status: "FILLED",
      position_id: null,
      trade_id: null,
    });
  }),
  http.get("/api/trades", async () => {
    await delay(LATENCY);
    return ok(mock.mockTrades.map(wire.toWireTrade));
  }),

  // ---------- AI 决策 / 事件 ----------
  http.get("/api/decisions", async () => {
    await delay(LATENCY);
    return ok(mock.mockDecisions.map(wire.toWireDecision));
  }),
  http.get("/api/decisions/:id", async ({ params }) => {
    await delay(LATENCY);
    const d = mock.mockDecisions.find(
      (x) => String(Number(x.id.replace(/\D/g, "")) || 1) === params.id,
    );
    return ok(d ? wire.toWireDecisionDetail(d) : null);
  }),
  http.get("/api/events/catchup", async () => {
    await delay(LATENCY);
    return ok(wire.toWireCatchup(mock.mockEvents));
  }),

  // ---------- 行情 ----------
  http.get("/api/market/symbols", async () => {
    await delay(LATENCY);
    return ok(mock.mockSymbols.map(wire.toWireMarketSymbol));
  }),
  http.get("/api/market/klines", async ({ request }) => {
    await delay(220);
    const url = new URL(request.url);
    const symbol = url.searchParams.get("symbol") ?? "BTCUSDT";
    const limit = Number(url.searchParams.get("limit") ?? 180);
    const marketType = url.searchParams.get("market_type") ?? "SPOT";
    return ok(mock.genKlines(symbol, limit, marketType).map(wire.toWireKline));
  }),
  http.get("/api/market/ticker", async ({ request }) => {
    await delay(LATENCY);
    const url = new URL(request.url);
    const symbol = url.searchParams.get("symbol") ?? "BTCUSDT";
    const marketType = (url.searchParams.get("market_type") ?? "SPOT") as "SPOT" | "USDM_PERP" | "USDM_DELIVERY";
    const ticker = wire.toWireTicker(mock.genTicker(symbol, marketType));
    const { market_type: _ignored, ...withoutMarketType } = ticker;
    return ok(withoutMarketType);
  }),
  // 盘口/逐笔走 /ws/market（marketStream.ts 的 mock 分支），无 REST 端点

  // ---------- 绩效 ----------
  http.get("/api/performance/summary", async () => {
    await delay(LATENCY);
    return ok(wire.toWirePerfSummary());
  }),
  http.get("/api/performance/monthly", async () => {
    await delay(LATENCY);
    return ok(mock.mockMonthlyPnl.map(wire.toWireMonthly));
  }),
  http.get("/api/performance/attribution", async ({ request }) => {
    await delay(LATENCY);
    const dim = new URL(request.url).searchParams.get("dim") ?? "symbol";
    return ok(wire.wireAttribution(dim));
  }),

  // ---------- 策略与风控 ----------
  http.get("/api/strategies", async () => {
    await delay(LATENCY);
    return ok(mock.mockStrategies.map((s) => ({ ...s })));
  }),
  http.patch("/api/strategies/:id", async ({ params, request }) => {
    await delay(250);
    const body = (await request.json()) as { enabled: boolean };
    const s = mock.mockStrategies.find((x) => x.id === params.id);
    if (s) s.enabled = body.enabled;
    return ok({ ok: true });
  }),
  http.get("/api/risk/limits", async () => {
    await delay(LATENCY);
    return ok({ ...wire.wireRiskLimits });
  }),
  http.post("/api/risk/limits", async ({ request }) => {
    await delay(280);
    const body = (await request.json()) as {
      confirmation?: string;
      changes?: Record<string, number | string>;
      reason?: string;
    };
    if (body.confirmation !== "UPDATE RISK LIMITS") {
      return fail("600019", "硬风控修改缺少确认");
    }
    Object.assign(wire.wireRiskLimits, body.changes ?? {});
    return ok({ ...wire.wireRiskLimits });
  }),
  http.get("/api/admin/symbols", async () => {
    await delay(LATENCY);
    return ok(mock.mockSymbolConfigs.map((s) => ({ ...s })));
  }),

  // ---------- 策略实验室 ----------
  http.get("/api/lab/candidates", async () => {
    await delay(LATENCY);
    return ok(mock.mockLabCandidates.map(wire.toWireLabCandidate));
  }),
  http.get("/api/lab/history", async () => {
    await delay(LATENCY);
    return ok(mock.mockLabHistory.map(wire.toWireLabHistory));
  }),
  http.post("/api/lab/candidates/:id/start", async ({ params }) => {
    await delay(350);
    const c = findLabCandidate(String(params.id));
    if (!c) return fail("400005", "候选不存在");
    if (c.historyStatus !== "passed") {
      return fail("400002", "历史验证未通过，不能开始影子运行");
    }
    c.stage = "SHADOW";
    c.shadowProgressPct = 2;
    c.shadowDays = 0;
    c.blockReason = "影子期进度 2% < 60%，继续观察";
    c.promotable = false;
    return ok(wire.toWireLabCandidate(c));
  }),
  http.post("/api/lab/candidates/:id/promote", async ({ params, request }) => {
    await delay(400);
    const c = findLabCandidate(String(params.id));
    if (!c) return fail("400005", "候选不存在");
    if (c.stage === "SHADOW") {
      const body = (await request.json().catch(() => ({}))) as {
        canary_scope?: { symbols?: string[] };
      };
      const symbols = body.canary_scope?.symbols ?? [];
      if (!Array.isArray(symbols) || symbols.length === 0) {
        return fail("400002", "灰度必须带 canary_scope.symbols");
      }
      c.stage = "CANARY";
      c.promotable = false;
      c.blockReason = "灰度持续不足 7 日";
      const versionId = mock.mockLabVersions.reduce((m, v) => Math.max(m, v.versionId), 0) + 1;
      mock.mockLabVersions.forEach((v) => {
        if (v.slot === "canary") v.isCurrentCanary = false;
      });
      mock.mockLabVersions.unshift({
        versionId,
        tradingMode: "testnet",
        slot: "canary",
        changeType: "lab_canary",
        changes: c.paramChanges,
        previousVersionId: mock.mockLabActiveVersions.canary?.versionId ?? null,
        appliedAt: new Date().toISOString(),
        rolledBackAt: null,
        triggerSource: "manual_promote",
        approvedBy: "admin",
        candidateId: Number(c.id.replace(/\D/g, "")) || 1,
        canaryScope: { symbols },
        isCurrentLive: false,
        isCurrentCanary: true,
      });
      mock.mockLabActiveVersions.canary = mock.mockLabVersions[0];
    } else if (c.stage === "CANARY") {
      c.stage = "LIVE";
    }
    return ok(wire.toWireLabCandidate(c));
  }),
  http.post("/api/lab/candidates/:id/terminate", async ({ params }) => {
    await delay(350);
    const i = mock.mockLabCandidates.findIndex(
      (x) => x.id === params.id || String(Number(x.id.replace(/\D/g, "")) || 1) === String(params.id),
    );
    if (i >= 0) {
      const [c] = mock.mockLabCandidates.splice(i, 1);
      mock.mockLabHistory.unshift({
        ts: "刚刚",
        kind: "retire",
        title: `${c.title.slice(0, 20)}… 终止归档`,
        note: "人工终止",
      });
      return ok(wire.toWireLabCandidate({ ...c, stage: "RETIRED" }));
    }
    return fail("400005", "候选不存在");
  }),
  http.post("/api/lab/candidates/:id/history-validate", async ({ params }) => {
    await delay(350);
    const c = findLabCandidate(String(params.id));
    if (!c) return fail("400005", "候选不存在");
    c.historyStatus = "passed";
    c.historyCheckedAt = new Date().toISOString();
    c.historyResult = {
      sample_count: c.sampleCount ?? 30,
      window: "14d",
      passed: true,
      validation_mode: "candle_replay",
      evaluation_scope: "params_only_prompt_not_replayed",
      oos_metrics: { net_return_pct: 0.02, max_drawdown_pct: 0.05, trade_count: 6, win_rate: 0.5, profit_factor: 1.2, trimmed_net_return_pct: 0.01, total_funding_cost_pct: null },
      is_metrics: { net_return_pct: 0.03, max_drawdown_pct: 0.04, trade_count: 8, win_rate: 0.6, profit_factor: 1.4 },
    };
    c.blockReason = undefined;
    return ok(wire.toWireLabCandidate(c));
  }),
  http.get("/api/lab/backtests", async () => {
    await delay(LATENCY);
    return ok([
      {
        id: 1,
        trading_mode: "testnet",
        passed: false,
        failure_reason: "insufficient_candle_samples",
        evaluation_scope: "params_only_prompt_not_replayed",
        symbols: ["BTCUSDT"],
        market_types: ["SPOT"],
        timeframe: "1h",
      },
    ]);
  }),
  http.get("/api/lab/backtests/:id", async ({ params }) => {
    await delay(LATENCY);
    return ok({
      id: Number(params.id),
      trading_mode: "testnet",
      passed: false,
      evaluation_scope: "params_only_prompt_not_replayed",
      symbols: ["BTCUSDT"],
      market_types: ["SPOT"],
      timeframe: "1h",
    });
  }),
  http.post("/api/lab/backtests/run", async () => {
    await delay(LATENCY);
    return ok({
      id: 2,
      backtest_run_id: 2,
      passed: false,
      evaluation_scope: "params_replay",
      symbols: ["BTCUSDT"],
      market_types: ["SPOT"],
      timeframe: "1h",
      trading_mode: "testnet",
    });
  }),
  http.get("/api/lab/learning-records", async ({ request }) => {
    await delay(LATENCY);
    const url = new URL(request.url);
    const symbol = url.searchParams.get("symbol");
    const marketType = url.searchParams.get("market_type");
    const assetClass = url.searchParams.get("asset_class");
    const positionSide = url.searchParams.get("position_side");
    const rows = mock.mockLabLearningRecords.filter((r) => {
      if (symbol && r.symbol !== symbol) return false;
      if (marketType && r.marketType !== marketType) return false;
      if (assetClass && r.assetClass !== assetClass) return false;
      if (positionSide && r.positionSide !== positionSide) return false;
      return true;
    });
    return ok(rows.map(wire.toWireLabLearningRecord));
  }),
  http.get("/api/lab/versions/active", async () => {
    await delay(LATENCY);
    return ok({
      trading_mode: mock.mockLabActiveVersions.tradingMode,
      live: mock.mockLabActiveVersions.live ? wire.toWireLabVersion(mock.mockLabActiveVersions.live) : null,
      canary: mock.mockLabActiveVersions.canary ? wire.toWireLabVersion(mock.mockLabActiveVersions.canary) : null,
    });
  }),
  http.get("/api/lab/versions", async () => {
    await delay(LATENCY);
    return ok(mock.mockLabVersions.map(wire.toWireLabVersion));
  }),
  http.post("/api/lab/versions/rollback", async ({ request }) => {
    await delay(350);
    const body = (await request.json()) as {
      reason?: string;
      slot?: string;
      target_version_id?: number | null;
    };
    if (body.slot !== "live" && body.slot !== "canary") {
      return fail("400002", "rollback_slot_required");
    }
    if (!body.reason || body.reason.length < 1) {
      return fail("400002", "reason required");
    }
    if (body.slot === "live") {
      const current = mock.mockLabActiveVersions.live;
      const previous = mock.mockLabVersions.find((v) => v.versionId === current?.previousVersionId) ?? null;
      if (current) {
        current.isCurrentLive = false;
        current.rolledBackAt = new Date().toISOString();
      }
      if (previous) previous.isCurrentLive = true;
      mock.mockLabActiveVersions.live = previous;
    } else {
      const current = mock.mockLabActiveVersions.canary;
      if (current) {
        current.isCurrentCanary = false;
        current.rolledBackAt = new Date().toISOString();
      }
      mock.mockLabActiveVersions.canary = null;
    }
    mock.mockLabHistory.unshift({
      ts: "刚刚",
      kind: "rollback",
      title: `${body.slot} 槽回滚`,
      note: body.reason,
    });
    return ok({
      trading_mode: mock.mockLabActiveVersions.tradingMode,
      live: mock.mockLabActiveVersions.live ? wire.toWireLabVersion(mock.mockLabActiveVersions.live) : null,
      canary: mock.mockLabActiveVersions.canary ? wire.toWireLabVersion(mock.mockLabActiveVersions.canary) : null,
    });
  }),
  http.get("/api/lab/evolution/status", async () => {
    await delay(LATENCY);
    return ok(wire.toWireLabEvolution(mock.mockLabEvolution));
  }),
  http.post("/api/lab/evolution/pause", async ({ request }) => {
    await delay(250);
    const body = (await request.json()) as { reason?: string };
    mock.mockLabEvolution.state = "paused";
    mock.mockLabEvolution.pausedAt = new Date().toISOString();
    mock.mockLabEvolution.pausedBy = "admin";
    mock.mockLabEvolution.pauseReason = body.reason ?? null;
    return ok(wire.toWireLabEvolution(mock.mockLabEvolution));
  }),
  http.post("/api/lab/evolution/resume", async ({ request }) => {
    await delay(250);
    const body = (await request.json()) as { reason?: string };
    mock.mockLabEvolution.state = "running";
    mock.mockLabEvolution.pausedAt = null;
    mock.mockLabEvolution.pausedBy = null;
    mock.mockLabEvolution.pauseReason = body.reason ?? null;
    return ok(wire.toWireLabEvolution(mock.mockLabEvolution));
  }),

  // ---------- 审计 / 报告 ----------
  http.get("/api/admin/audit-logs", async () => {
    await delay(LATENCY);
    return ok(mock.mockAuditLogs.map(wire.toWireAuditLog));
  }),
  http.get("/api/reports", async () => {
    await delay(LATENCY);
    return ok(mock.mockReports.map(wire.toWireReport));
  }),

  // ---------- Agent（chat 流在 agentStream.ts mock 分支，不走 MSW） ----------
  http.get("/api/agent/history", async () => {
    await delay(LATENCY);
    return ok([]);
  }),
  http.post("/api/agent/actions/:id/confirm", async ({ params }) => {
    await delay(400);
    return ok({
      action_id: Number(params.id),
      status: "applied",
      key: "MAX_DAILY_LOSS_PCT",
      value: "2",
    });
  }),
  http.get("/api/agent/sessions/:id", async ({ params }) => {
    await delay(LATENCY);
    return ok({
      session_id: Number(params.id),
      agent_id: mockAgentState.agentId,
      messages: mockAgentState.messages,
    });
  }),
  http.get("/api/agent/trading-agents", async () => {
    await delay(LATENCY);
    return ok(mockAgentState.agents);
  }),
  http.get("/api/agent/trading-agents/:id/versions", async () => {
    await delay(LATENCY);
    return ok(mockAgentState.versions);
  }),
  http.get("/api/agent/trading-agents/:id", async ({ params }) => {
    await delay(LATENCY);
    const agent = mockAgentState.agents.find((a) => a.id === Number(params.id));
    if (!agent) return fail("400005", "智能体不存在");
    return ok({
      ...agent,
      current_version: mockAgentState.versions[0] ?? null,
      memories: mockAgentState.memories,
      memory_note: "记忆独立保存，不属于某一个智能体版本。",
    });
  }),
  http.post("/api/agent/drafts/:id/save", async ({ params }) => {
    await delay(LATENCY);
    mockAgentState.draftStatus = "saved";
    mockAgentState.agentId = 7;
    mockAgentState.agents = [
      {
        id: 7,
        name: "BTC 趋势助手",
        status: "active",
        current_version_id: 21,
        created_by: 1,
        created_at: "2027-01-02T00:00:00Z",
        updated_at: "2027-01-02T00:00:00Z",
      },
    ];
    mockAgentState.versions = [
      {
        id: 21,
        agent_id: 7,
        version_no: 1,
        parent_version_id: null,
        prompt: "只观察 BTC 与 ETH，不直接下单。",
        thesis: "均线多头时提高关注。",
        symbols: ["BTCUSDT", "ETHUSDT"],
        market_types: ["spot"],
        timeframe: "1h",
        tools: ["get_positions", "get_risk_state"],
        capital_quota: 1500,
        spec_hash: "abc",
        created_by: 1,
        created_at: "2027-01-02T00:00:00Z",
        source_draft_id: Number(params.id),
      },
    ];
    mockAgentState.memories = [
      {
        id: 1,
        content: "偏好回撤后的确认信号",
        created_by: 1,
        created_at: "2027-01-02T00:00:00Z",
        belongs_to_version: false,
      },
    ];
    return ok({
      agent_id: 7,
      version_id: 21,
      version_no: 1,
      parent_version_id: null,
      spec_hash: "abc",
      draft_id: Number(params.id),
      status: "saved",
    });
  }),
  http.post("/api/agent/drafts/:id/discard", async ({ params }) => {
    await delay(LATENCY);
    mockAgentState.draftStatus = "discarded";
    return ok({ draft_id: Number(params.id), status: "discarded" });
  }),
  http.post("/api/agent/trading-agents/:id/propose-version", async ({ params }) => {
    await delay(LATENCY);
    mockAgentState.proposals = [
      {
        id: 31,
        agent_id: Number(params.id),
        status: "draft",
        rationale: "根据回放证据收紧止损。",
        evaluation_scope: "params_only_prompt_not_replayed",
        spec_diff: [{ field: "thesis", old: "均线多头时提高关注。", new: "回撤后确认再提高关注。", change: "modified" }],
        params_diff: [{ key: "sl_mult", before: 1.0, after: 1.2 }],
      },
    ];
    return ok(mockAgentState.proposals[0]);
  }),
  http.get("/api/agent/trading-agents/:id/proposals", async ({ params }) => {
    await delay(LATENCY);
    const rows = (mockAgentState.proposals ?? []).filter((p) => Number(p.agent_id) === Number(params.id));
    return ok(rows);
  }),
  http.post("/api/agent/proposals/:id/accept", async ({ params }) => {
    await delay(LATENCY);
    mockAgentState.proposals = (mockAgentState.proposals ?? []).map((p) =>
      Number(p.id) === Number(params.id) ? { ...p, status: "accepted" } : p,
    );
    return ok({
      proposal: { id: Number(params.id), status: "accepted" },
      agent_id: 7,
      version_id: 22,
      version_no: 2,
      source_proposal_id: Number(params.id),
    });
  }),
  http.post("/api/agent/proposals/:id/discard", async ({ params }) => {
    await delay(LATENCY);
    mockAgentState.proposals = (mockAgentState.proposals ?? []).map((p) =>
      Number(p.id) === Number(params.id) ? { ...p, status: "discarded" } : p,
    );
    return ok({ id: Number(params.id), status: "discarded" });
  }),
  http.post("/api/agent/trading-agent-versions/:id/submit-lab", async ({ params }) => {
    await delay(LATENCY);
    if (mockAgentState.draftStatus !== "saved") {
      return fail("400002", "未保存草稿不能送入实验室");
    }
    return ok({
      id: 88,
      name: "BTC 趋势助手 v1",
      description: "pilot trading agent version",
      source: "pilot_agent",
      stage: "QUEUED",
      params: { size_scale: 1.0 },
      shadow_progress: 0,
      shadow_days_target: 14,
      shadow_started_at: null,
      promote_eligible: false,
      promote_blocked_reason: "历史验证未完成",
      metrics: {},
      rollback_reason: null,
      created_at: "2027-01-02T00:00:00Z",
      history_status: "failed",
      history_result: { reason: "insufficient_history_samples" },
      history_checked_at: "2027-01-02T00:00:00Z",
      base_version_id: null,
      applied_version_id: null,
      evidence_json: null,
      param_changes: [],
      sample_scope: null,
      sample_count: 0,
      generated_at: "2027-01-02T00:00:00Z",
      agent_version_id: Number(params.id),
    });
  }),

  // ---------- 用户 / RBAC ----------
  http.get("/api/admin/users", async () => {
    await delay(LATENCY);
    return ok(mock.mockUsers.map(wire.toWireUser));
  }),
  http.get("/api/admin/roles", async () => {
    await delay(LATENCY);
    return ok(wire.toWireRoles(mock.mockPermissions, "owner"));
  }),
  http.post("/api/admin/users/:id/approve", async ({ params }) => {
    await delay(300);
    const u = mock.mockUsers.find(
      (x) => String(Number(x.id.replace(/\D/g, "")) || 1) === params.id,
    );
    if (u) u.status = "active";
    return ok({ ok: true });
  }),
  http.post("/api/admin/users", async ({ request }) => {
    await delay(400);
    const b = (await request.json()) as {
      username: string;
      email: string;
      role: string;
      status?: string;
    };
    const user = {
      id: `u_${mock.mockUsers.length + 1}`,
      name: b.username,
      email: b.email,
      role: b.role as (typeof mock.mockUsers)[0]["role"],
      status: (b.status ?? "active") as (typeof mock.mockUsers)[0]["status"],
      twoFa: false,
      lastActive: "刚刚",
    };
    mock.mockUsers.push(user);
    return ok(wire.toWireUser(user));
  }),
  http.patch("/api/admin/users/:id", async ({ params, request }) => {
    await delay(300);
    const b = (await request.json()) as { role?: string; status?: string };
    const u = mock.mockUsers.find(
      (x) => String(Number(x.id.replace(/\D/g, "")) || 1) === params.id,
    );
    if (u) {
      if (b.role) u.role = b.role as typeof u.role;
      if (b.status) u.status = b.status as typeof u.status;
    }
    return ok(wire.toWireUser(u ?? mock.mockUsers[0]));
  }),

  // ---------- 认证（会话用 sessionStorage 模拟 httpOnly cookie） ----------
  http.post("/api/auth/login", async ({ request }) => {
    await delay(400);
    const body = (await request.json()) as { email: string; password: string };
    if (!body.email || !body.password) {
      return HttpResponse.json({
        success: false,
        code: "AUTH_INVALID",
        message: "邮箱或密码错误",
        data: null,
      });
    }
    sessionStorage.setItem("ap.mock.authed", "1");
    return ok({
      access_token: "mock-token",
      token_type: "bearer",
      user: wire.toWireUser(mock.mockUsers[0]),
      requires_2fa: false,
      two_fa_token: null,
    });
  }),
  http.post("/api/auth/2fa/login", async () => {
    await delay(300);
    sessionStorage.setItem("ap.mock.authed", "1");
    return ok({
      access_token: "mock-token",
      token_type: "bearer",
      user: wire.toWireUser(mock.mockUsers[0]),
      requires_2fa: false,
      two_fa_token: null,
    });
  }),
  http.get("/api/auth/me", async () => {
    await delay(80);
    if (sessionStorage.getItem("ap.mock.authed") !== "1") {
      return HttpResponse.json(
        { success: false, code: "UNAUTHORIZED", message: "未登录", data: null },
        { status: 401 },
      );
    }
    return ok(wire.toWireUser(mock.mockUsers[0]));
  }),
  http.post("/api/auth/logout", async () => {
    await delay(120);
    sessionStorage.removeItem("ap.mock.authed");
    return ok({ ok: true });
  }),
  http.post("/api/auth/2fa/setup", async () => {
    await delay(300);
    return ok({
      secret: "JBSWY3DPEHPK3PXP",
      otpauth_uri:
        "otpauth://totp/AlphaPilot:admin?secret=JBSWY3DPEHPK3PXP&issuer=AlphaPilot",
    });
  }),
  http.post("/api/auth/2fa/verify", async () => {
    await delay(300);
    mock.mockUsers[0].twoFa = true;
    return ok({ two_fa_enabled: true });
  }),
  http.post("/api/auth/2fa/disable", async () => {
    await delay(300);
    mock.mockUsers[0].twoFa = false;
    return ok({ two_fa_enabled: false });
  }),

  // ---------- 设置（P4，模块态持久到会话内） ----------
  http.get("/api/settings/exchange", async () => {
    await delay(LATENCY);
    return ok(exchangeOut());
  }),
  http.put("/api/settings/exchange", async ({ request }) => {
    await delay(300);
    const b = (await request.json()) as { network?: string; api_key?: string };
    const target =
      b.network === "mainnet" || b.network === "testnet"
        ? b.network
        : settingsState.exchange.network;
    settingsState.exchange.network = target;
    const slot =
      target === "mainnet"
        ? settingsState.exchange.mainnet
        : settingsState.exchange.testnet;
    if (b.api_key) {
      slot.api_key_masked = `****${b.api_key.slice(-4)}`;
      slot.has_secret = true;
    }
    return ok(exchangeOut());
  }),
  http.post("/api/settings/exchange/active-network", async ({ request }) => {
    await delay(300);
    const b = (await request.json()) as { network?: string };
    if (b.network === "mainnet" || b.network === "testnet")
      settingsState.exchange.network = b.network;
    return ok(exchangeOut());
  }),
  http.post("/api/settings/exchange/test", async () => {
    await delay(1000);
    return ok({
      ok: true,
      permissions: { read: true, trade: true, withdraw: false },
      warning: null,
      error: null,
    });
  }),
  http.get("/api/settings/llm", async () => {
    await delay(LATENCY);
    return ok({ ...settingsState.llm });
  }),
  http.put("/api/settings/llm", async ({ request }) => {
    await delay(300);
    const b = (await request.json()) as Record<string, unknown>;
    const llm = settingsState.llm;
    if (typeof b.model === "string") llm.model = b.model;
    if (typeof b.base_url === "string") llm.base_url = b.base_url;
    if (typeof b.api_key === "string" && b.api_key)
      llm.api_key_masked = `****${(b.api_key as string).slice(-4)}`;
    if (typeof b.temperature === "number") llm.temperature = b.temperature;
    if (typeof b.timeout_seconds === "number")
      llm.timeout_seconds = b.timeout_seconds;
    return ok({ ...llm });
  }),
  http.post("/api/settings/llm/test", async () => {
    await delay(900);
    return ok({ ok: true, latency_ms: 842, error: null });
  }),
  http.get("/api/settings/notifications", async () => {
    await delay(LATENCY);
    return ok({ ...settingsState.notify });
  }),
  http.put("/api/settings/notifications", async ({ request }) => {
    await delay(250);
    const b = (await request.json()) as {
      channels?: Record<string, boolean>;
      subscriptions?: Record<string, boolean>;
    };
    if (b.channels)
      settingsState.notify.channels = { ...settingsState.notify.channels, ...b.channels };
    if (b.subscriptions)
      settingsState.notify.subscriptions = {
        ...settingsState.notify.subscriptions,
        ...b.subscriptions,
      };
    return ok({ ...settingsState.notify });
  }),

  // ---------- 命令 / 任务 / 健康 ----------
  http.get("/api/health", async () => {
    await delay(80);
    return ok({ status: "ok", trading_mode: "testnet", version: "0.1.0" });
  }),
  http.get("/api/engine/heartbeat", async () => {
    await delay(80);
    const now = Date.now();
    const iso = (ms: number) => new Date(ms).toISOString();
    return ok({
      trading_mode: "testnet",
      engine_status: "available",
      checked_at: iso(now),
      position_monitor: {
        last_ok_at: iso(now - 5_000),
        interval_seconds: 10,
        stale_after_seconds: 30,
        age_seconds: 5,
        stale: false,
      },
      strategy_loop: {
        last_ok_at: iso(now - 600_000),
        interval_seconds: 900,
        stale_after_seconds: 1920,
        age_seconds: 600,
        stale: false,
        last_result: engineState.state === "paused" ? "skipped_paused" : "ran",
      },
      unavailable_reasons: [],
      grace_started_at: iso(now - 3_600_000),
    });
  }),
  http.get("/api/commands/kill-switch", async () => {
    await delay(80);
    return ok({ state: engineState.state });
  }),
  http.post("/api/commands/close-all", async ({ request }) => {
    await delay(600);
    const body = (await request.json()) as { confirmation?: string; reason?: string };
    if (body.confirmation !== "CLOSE ALL") {
      return fail("400002", "must confirm with 'CLOSE ALL'");
    }
    mock.mockPositions.splice(0, mock.mockPositions.length);
    return ok({ taskId: "task_mock_1" });
  }),
  http.post("/api/commands/pause", async () => {
    await delay(300);
    engineState.state = "paused";
    return ok({ ok: true });
  }),
  http.post("/api/commands/resume", async ({ request }) => {
    await delay(300);
    const body = (await request.json()) as { confirmation?: string; reason?: string };
    if (body.confirmation !== "RESUME") {
      return fail("400002", "must confirm with 'RESUME'");
    }
    engineState.state = "active";
    return ok({ state: "active" });
  }),
  http.post("/api/commands/emergency-stop", async ({ request }) => {
    await delay(350);
    const body = (await request.json()) as {
      confirmation?: string;
      reason?: string;
      cancel_open_orders?: unknown;
    };
    if (body.confirmation !== "EMERGENCY STOP") {
      return fail("400002", "急停确认口令不正确");
    }
    if (typeof body.cancel_open_orders !== "boolean") {
      return fail("400002", "cancel_open_orders 必须为布尔值");
    }
    engineState.state = "paused";
    const taskId = `task_estop_${emergencyTasks.size + 1}`;
    const cancelOk = body.cancel_open_orders
      ? mock.mockOrders
          .filter((o) => o.status === "WORKING" || o.status === "PARTIAL")
          .map((o) => ({ id: o.id, symbol: o.symbol }))
      : [];
    if (body.cancel_open_orders) {
      mock.mockOrders.forEach((o) => {
        if (o.status === "WORKING" || o.status === "PARTIAL") o.status = "CANCELED";
      });
    }
    const closeOk = mock.mockPositions.map((p) => ({ id: p.id, symbol: p.symbol }));
    mock.mockPositions.splice(0, mock.mockPositions.length);
    emergencyTasks.set(taskId, {
      engine: "paused",
      cancel_orders: { ok: cancelOk, failed: [] },
      close_positions: { ok: closeOk, failed: [] },
      status: "completed",
    });
    return ok({ task_id: taskId, engine: "paused" });
  }),
  http.get("/api/onboarding/summary", async () => {
    await delay(LATENCY);
    return ok({ trading_mode: "testnet", status: "COMPLETED", completed: true, completed_at: new Date().toISOString(), last_check_passed: true });
  }),
  http.get("/api/onboarding/status", async () => {
    await delay(LATENCY);
    return ok({
      id: 1, account_id: 1, trading_mode: "testnet", status: "IN_PROGRESS",
      completed_at: null, completed_by_user_id: null, last_verified_at: null, last_verified_by_user_id: null,
      last_check_passed: true, last_check_snapshot_json: null, checklist_ack_json: null,
      checks: [
        { check_key: "trading_mode_safety", level: "PASS", reason: "testnet" },
        { check_key: "exchange_connectivity", level: "PASS", reason: "connected" },
        { check_key: "exchange_filters_ready", level: "PASS", reason: "filters ready" },
        { check_key: "hard_risk_limits_valid", level: "PASS", reason: "limits valid" },
        { check_key: "initial_reconciliation", level: "PASS", reason: "severity=NONE" },
        { check_key: "kill_switch_and_breaker_state", level: "PASS", reason: "active" },
      ],
      can_complete: true,
    });
  }),
  http.post("/api/onboarding/self-check", async () => {
    await delay(LATENCY);
    return ok({
      id: 1, account_id: 1, trading_mode: "testnet", status: "IN_PROGRESS",
      completed_at: null, last_check_passed: true, checks: [], can_complete: true,
    });
  }),
  http.post("/api/onboarding/complete", async () => {
    await delay(LATENCY);
    return ok({
      id: 1, account_id: 1, trading_mode: "testnet", status: "COMPLETED",
      completed_at: new Date().toISOString(), last_check_passed: true, checks: [], can_complete: true,
    });
  }),
  http.get("/api/reconciliation/runs", async () => {
    await delay(LATENCY);
    return ok([]);
  }),
  http.get("/api/reconciliation/runs/:runId", async ({ params }) => {
    await delay(LATENCY);
    return ok({ run: { id: Number(params.runId) }, items: [] });
  }),
  http.post("/api/reconciliation/run", async () => {
    await delay(LATENCY);
    return ok({ run: { id: 1, status: "completed", severity: "NONE" }, items: [] });
  }),
  http.post("/api/reconciliation/runs/:runId/acknowledge", async ({ params }) => {
    await delay(LATENCY);
    return ok({ run_id: Number(params.runId), resolved: true, reverify_run_id: 2, resolved_at: new Date().toISOString() });
  }),
  http.get("/api/risk/unrealized-pnl", async () => {
    await delay(LATENCY);
    return ok({
      trading_mode: "testnet",
      max_single_futures_loss_pct: 0, max_single_spot_loss_pct: 0,
      total_unrealized_loss_pct: 0, total_equity_drawdown_pct: 0,
      max_futures_isolated_unrealized_loss_pct: 0.3, max_spot_unrealized_loss_pct: 0.08,
      max_total_unrealized_loss_pct: 0.03, max_total_equity_drawdown_pct: 0.05,
      state: "NORMAL", market_data_stale: false, breaker_active: false, active_breaker_event_id: null,
    });
  }),
  http.post("/api/positions/:id/sync-stop-loss", async ({ params }) => {
    await delay(LATENCY);
    return ok({
      position_id: Number(params.id), sl_order_id: 1, sl_exchange_order_id: "ex-1",
      sl_protection_status: "PROTECTED", stop_price: 1, order_type: "STOP_LOSS_LIMIT",
    });
  }),
  http.get("/api/tasks/:taskId", async ({ params }) => {
    await delay(200);
    const result = emergencyTasks.get(String(params.taskId));
    if (!result) return fail("400005", "任务不存在");
    return ok({
      id: params.taskId,
      task_id: params.taskId,
      status: result.status,
      result,
      ...result,
    });
  }),
];
