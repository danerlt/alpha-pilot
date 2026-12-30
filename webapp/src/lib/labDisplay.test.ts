import { describe, expect, it } from "vitest";
import {
  CANARY_SCOPE_COPY,
  ROLLBACK_CONFIRM_COPY,
  canStartShadow,
  isTerminalLabStage,
  labSourceLabel,
  parseSymbolList,
  showContractFields,
  versionCurrencyLabel,
} from "./labDisplay";

describe("策略实验室展示规则", () => {
  it("人工与自动来源可区分，自动按 auto 前缀展示", () => {
    expect(labSourceLabel("manual")).toBe("人工提交");
    expect(labSourceLabel("auto_cycle")).toBe("自动生成");
    expect(labSourceLabel("auto_triggered")).toBe("自动生成");
  });

  it("现货不展示合约字段", () => {
    expect(showContractFields("SPOT")).toBe(false);
    expect(showContractFields("USDM_PERP")).toBe(true);
  });

  it("历史验证未通过不能开始影子运行", () => {
    expect(canStartShadow("passed")).toBe(true);
    expect(canStartShadow("pending")).toBe(false);
    expect(canStartShadow("failed")).toBe(false);
    expect(canStartShadow(null)).toBe(false);
  });

  it("回滚确认文案遵循已确认 Q9", () => {
    expect(ROLLBACK_CONFIRM_COPY).toContain("回滚只影响之后的决策");
    expect(ROLLBACK_CONFIRM_COPY).toContain("不改写已有持仓的止损止盈");
  });

  it("灰度范围按 symbols 说明现货和永续一起进入", () => {
    expect(CANARY_SCOPE_COPY).toContain("symbols");
    expect(CANARY_SCOPE_COPY).toContain("同一标的的现货和永续一起进入灰度");
  });

  it("解析灰度标的名单", () => {
    expect(parseSymbolList("btcusdt, ethusdt")).toEqual(["BTCUSDT", "ETHUSDT"]);
    expect(parseSymbolList("  ")).toEqual([]);
  });

  it("版本标签区分当前版本和历史版本", () => {
    expect(versionCurrencyLabel({ slot: "live", isCurrentLive: true, isCurrentCanary: false })).toBe("当前上线版本");
    expect(versionCurrencyLabel({ slot: "canary", isCurrentLive: false, isCurrentCanary: true })).toBe("当前灰度版本");
    expect(versionCurrencyLabel({ slot: "live", isCurrentLive: false, isCurrentCanary: false })).toBe("历史上线版本");
    expect(versionCurrencyLabel({ slot: "canary", isCurrentLive: false, isCurrentCanary: false })).toBe("历史灰度版本");
  });

  it("RETIRED 与 ROLLED_BACK 视为终态", () => {
    expect(isTerminalLabStage("RETIRED")).toBe(true);
    expect(isTerminalLabStage("ROLLED_BACK")).toBe(true);
    expect(isTerminalLabStage("SHADOW")).toBe(false);
  });
});
