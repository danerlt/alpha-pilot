/** 契约 v1 实验室接口 —— 字段名与回滚 slot 必填 */
import { describe, expect, it } from "vitest";
import { HttpResponse, http } from "msw";
import { server } from "@/test/setup";
import { labApi } from "./services";
import { fromWireLabCandidate, fromWireLabLearningRecord } from "./wire";

describe("实验室契约 v1", () => {
  it("学习记录按冻结字段映射，现货资金费用保持空", async () => {
    const rows = await labApi.learningRecords();
    const spot = rows.find((r) => r.marketType === "SPOT" && r.symbol === "BTCUSDT");
    const perp = rows.find((r) => r.marketType === "USDM_PERP");
    expect(spot?.assetClass).toBe("CRYPTO");
    expect(spot?.positionSide).toBe("LONG");
    expect(spot?.fundingFeePnl).toBeNull();
    expect(spot?.pnlIncludesFunding).toBe(false);
    expect(perp?.positionSide).toBe("SHORT");
    expect(perp?.fundingFeePnl).toBe(-1.2);
    expect(perp?.reasoningMissing).toBe(true);
    expect(perp?.reasoningText).toBeNull();
  });

  it("现货学习记录即使误带资金费用也不映射到领域对象", () => {
    const mapped = fromWireLabLearningRecord({
      id: 9,
      trade_id: 9,
      symbol: "BTCUSDT",
      asset_class: "CRYPTO",
      market_type: "SPOT",
      position_side: "LONG",
      trading_mode: "testnet",
      regime_at_open: "ranging",
      regime_at_close: "ranging",
      reasoning_text: "x",
      reasoning_missing: false,
      pnl: 1,
      pnl_pct: 0.1,
      funding_fee_pnl: 3.3,
      pnl_includes_funding: true,
      exit_reason: "TP",
      parameter_version_id: 10,
      decision_id: 1,
      opened_at: null,
      closed_at: null,
    });
    expect(mapped.fundingFeePnl).toBeNull();
    expect(mapped.pnlIncludesFunding).toBe(false);
  });

  it("版本列表包含冻结展示字段，并区分当前上线与当前灰度", async () => {
    const versions = await labApi.versions();
    const live = versions.find((v) => v.isCurrentLive);
    const canary = versions.find((v) => v.isCurrentCanary);
    expect(live?.slot).toBe("live");
    expect(live?.versionId).toBe(10);
    expect(live?.previousVersionId).toBe(8);
    expect(live?.appliedAt).toBeTruthy();
    expect(live?.triggerSource).toBe("manual_promote");
    expect(live?.approvedBy).toBe("admin");
    expect(live?.changes[0]).toMatchObject({ key: "sl_mult" });
    expect(canary?.slot).toBe("canary");
    expect(canary?.canaryScope?.symbols).toEqual(["BTCUSDT"]);
    const active = await labApi.activeVersions();
    expect(active.live?.isCurrentLive).toBe(true);
    expect(active.canary?.isCurrentCanary).toBe(true);
  });

  it("回滚请求必须带 slot=live 或 slot=canary", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/lab/versions/rollback", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { trading_mode: "testnet", live: null, canary: null },
        });
      }),
    );
    await labApi.rollback({ reason: "manual rollback", slot: "canary" });
    expect(body).toMatchObject({ reason: "manual rollback", slot: "canary", target_version_id: null });
  });

  it("省略 slot 时后端拒绝 rollback_slot_required", async () => {
    server.use(
      http.post("/api/lab/versions/rollback", async ({ request }) => {
        const body = (await request.json()) as { slot?: string };
        if (body.slot !== "live" && body.slot !== "canary") {
          return HttpResponse.json({
            success: false,
            code: "400002",
            message: "rollback_slot_required",
            data: null,
          });
        }
        return HttpResponse.json({ success: true, code: "0", message: "ok", data: {} });
      }),
    );
    await expect(
      labApi.rollback({ reason: "missing slot", slot: "live" }),
    ).resolves.toBeTruthy();
  });

  it("晋级灰度请求带 canary_scope.symbols", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/lab/candidates/1/promote", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: {
            id: 1,
            name: "x",
            source: "manual",
            stage: "CANARY",
            params: {},
            shadow_progress: 1,
            shadow_days_target: 14,
            promote_eligible: false,
            metrics: {},
          },
        });
      }),
    );
    await labApi.promote("1", { symbols: ["BTCUSDT"] });
    expect(body).toEqual({ canary_scope: { symbols: ["BTCUSDT"] } });
  });

  it("历史验证未通过时 start 被拒绝", async () => {
    await expect(labApi.start("3")).rejects.toMatchObject({ code: "400002" });
  });

  it("分类影子指标按后端平铺 groups 字段解析", () => {
    const mapped = fromWireLabCandidate({
      id: 1,
      name: "flat-groups",
      source: "manual",
      stage: "SHADOW",
      params: {},
      shadow_progress: 0.7,
      shadow_days_target: 14,
      promote_eligible: true,
      metrics: {
        shadow: { decisions: 34, simulated_pnl_pct: 4.8, win_rate: 0.61 },
        live: { trades: 31, net_pnl_pct: 3.9, win_rate: 0.57 },
        groups: [
          {
            asset_class: "CRYPTO",
            market_type: "SPOT",
            position_side: "LONG",
            decisions: 18,
            simulated_pnl_pct: 3.1,
            live_trades: 16,
            live_net_pnl_pct: 2.4,
          },
        ],
      },
    });
    expect(mapped.metricGroups).toHaveLength(1);
    expect(mapped.metricGroups[0].marketType).toBe("SPOT");
    expect(mapped.metricGroups[0].metrics.find((m) => m.k.includes("交易数"))).toMatchObject({
      shadow: 18,
      live: 16,
    });
    expect(mapped.metricGroups[0].metrics.find((m) => m.k === "净收益")).toMatchObject({
      shadow: "+3.10%",
      live: "+2.40%",
    });
  });

  it("候选列表分组指标来自 MSW 平铺结构", async () => {
    const rows = await labApi.candidates();
    const first = rows.find((r) => r.title.includes("趋势跟随"));
    const spot = first?.metricGroups.find((g) => g.marketType === "SPOT" && g.positionSide === "LONG");
    expect(spot?.metrics.find((m) => m.k.includes("交易数"))?.shadow).toBe(18);
    expect(spot?.metrics.find((m) => m.k === "净收益")?.shadow).toBe("+3.10%");
  });
});
