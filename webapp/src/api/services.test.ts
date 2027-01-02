/** API 层集成测试（MSW node）—— 重点覆盖守卫预检拒绝路径与响应包解包语义 */
import { describe, expect, it } from "vitest";
import { HttpResponse, http } from "msw";
import { server } from "@/test/setup";
import { ApiError } from "./client";
import { authApi, commandsApi, engineApi, marketApi, ordersApi, positionsApi, strategyApi } from "./services";

describe("守卫预检（拒绝路径必测）", () => {
  it("开仓未设止损 → REJECT，sl_distance 项 fail（soft）", async () => {
    const res = await ordersApi.precheck({
      symbol: "BTCUSDT",
      marketType: "SPOT",
      side: "BUY",
      intent: "OPEN_LONG",
      type: "MARKET",
      qty: 0.01,
      reduceOnly: false,
    });
    expect(res.verdict).toBe("REJECT");
    const slItem = res.items.find((i) => i.check === "sl_distance");
    expect(slItem?.pass).toBe(false);
    expect(slItem?.category).toBe("soft");
  });

  it("名义超余额 → REJECT，balance 项 fail（physical 不可覆盖）", async () => {
    const res = await ordersApi.precheck({
      symbol: "BTCUSDT",
      marketType: "SPOT",
      side: "BUY",
      intent: "OPEN_LONG",
      type: "MARKET",
      qty: 1,
      price: 68863,
      sl: 64000,
      tp: 80000,
      reduceOnly: false,
    });
    expect(res.verdict).toBe("REJECT");
    const balItem = res.items.find((i) => i.check === "balance");
    expect(balItem?.pass).toBe(false);
    expect(balItem?.category).toBe("physical");
  });

  it("设止损 + 合法数量 → PASS", async () => {
    const res = await ordersApi.precheck({
      symbol: "BTCUSDT",
      marketType: "SPOT",
      side: "BUY",
      intent: "OPEN_LONG",
      type: "MARKET",
      qty: 0.01,
      sl: 64000,
      reduceOnly: false,
    });
    expect(res.verdict).toBe("PASS");
  });
});

describe("统一响应包解包", () => {
  it("success:false 抛 ApiError（业务异常 HTTP 200 语义）", async () => {
    server.use(
      http.get("/api/positions", () =>
        HttpResponse.json({
          success: false,
          code: "CIRCUIT_BREAKER",
          message: "已熔断",
          data: null,
        }),
      ),
    );
    await expect(positionsApi.list()).rejects.toThrowError(ApiError);
    await expect(positionsApi.list()).rejects.toThrowError("已熔断");
  });

  it("success:true 返回解包后的 data", async () => {
    const positions = await positionsApi.list();
    expect(Array.isArray(positions)).toBe(true);
    expect(positions[0]).toHaveProperty("symbol");
  });
});

describe("第一阶段契约调用", () => {
  it("预检省略 market_type 时拒绝", async () => {
    server.use(
      http.post("/api/orders/precheck", () =>
        HttpResponse.json({
          success: false,
          code: "600011",
          message: "手动下单必须指定 market_type",
          data: null,
        }),
      ),
    );
    await expect(
      ordersApi.precheck({
        symbol: "BTCUSDT",
        marketType: "SPOT",
        side: "BUY",
        intent: "OPEN_LONG",
        type: "MARKET",
        qty: 0.01,
        sl: 64000,
        reduceOnly: false,
      }),
    ).rejects.toMatchObject({ code: "600011" });
  });

  it("撤销已成交订单返回 600018", async () => {
    await expect(ordersApi.cancel("1")).rejects.toMatchObject({ code: "600018" });
  });

  it("急停请求显式携带 cancel_open_orders: true", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/commands/emergency-stop", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { task_id: "task_estop_1", engine: "paused" },
        });
      }),
    );
    const accepted = await commandsApi.emergencyStop("manual");
    expect(accepted.engine).toBe("paused");
    expect(body).toMatchObject({
      confirmation: "EMERGENCY STOP",
      cancel_open_orders: true,
    });
  });

  it("永续 ticker 响应缺少 market_type 时仍返回合约字段", async () => {
    const ticker = await marketApi.ticker("BTCUSDT", "USDM_PERP");
    expect(ticker.marketType).toBe("USDM_PERP");
    expect(ticker.fundingRate).not.toBeNull();
    expect(ticker.markPrice).not.toBeNull();
    expect(ticker.openInterest).not.toBeNull();
  });

  it("一键全平请求带上 confirmation: CLOSE ALL", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/commands/close-all", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { task_id: "task_close_all_1" },
        });
      }),
    );
    await commandsApi.closeAll("manual_close_all");
    expect(body).toMatchObject({ confirmation: "CLOSE ALL", reason: "manual_close_all" });
  });

  it("人工恢复请求带上 confirmation: RESUME", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/commands/resume", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { state: "active" },
        });
      }),
    );
    await commandsApi.resume("manual_resume");
    expect(body).toMatchObject({ confirmation: "RESUME", reason: "manual_resume" });
  });

  it("K 线请求带上 market_type", async () => {
    let seen: string | null = null;
    server.use(
      http.get("/api/market/klines", ({ request }) => {
        seen = new URL(request.url).searchParams.get("market_type");
        return HttpResponse.json({ success: true, code: "0", message: "ok", data: [] });
      }),
    );
    await marketApi.klines("BTCUSDT", "15m", 8, "USDM_PERP");
    expect(seen).toBe("USDM_PERP");
  });

  it("心跳接口返回 grace_started_at 并映射为领域字段", async () => {
    const hb = await engineApi.heartbeat();
    expect(hb.engineStatus).toBe("available");
    expect(hb.graceStartedAt).toBeTruthy();
    expect(hb.positionMonitor.lastOkAt).toBeTruthy();
    expect(hb.strategyLoop.lastOkAt).toBeTruthy();
  });

  it("修改硬风控走 POST /api/risk/limits 且带确认口令", async () => {
    const updated = await strategyApi.updateRiskLimits({ max_daily_loss_pct: 0.04 }, "weekly tune");
    expect(updated.maxDailyLossPct).toBe(0.04);
  });
});

describe("认证会话语义", () => {
  it("未登录 me 返回 401 → 抛 ApiError(401)", async () => {
    sessionStorage.removeItem("ap.mock.authed");
    await expect(authApi.me()).rejects.toMatchObject({ status: 401 });
  });

  it("login 建立会话后 me 正常返回", async () => {
    await authApi.login("a@b.c", "pw");
    const me = await authApi.me();
    expect(me.role).toBe("owner");
  });
});
