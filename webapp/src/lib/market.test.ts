import { describe, expect, it } from "vitest";
import { effectiveOrderIntent, isHedgeOpenBlocked, orderSideForIntent } from "./market";

describe("orderSideForIntent", () => {
  it("持有多头时 REDUCE 发送 SELL", () => {
    expect(orderSideForIntent("REDUCE", "LONG")).toBe("SELL");
  });

  it("持有空头时 REDUCE 发送 BUY", () => {
    expect(orderSideForIntent("REDUCE", "SHORT")).toBe("BUY");
  });

  it("平多发 SELL，平空发 BUY", () => {
    expect(orderSideForIntent("CLOSE_LONG", "LONG")).toBe("SELL");
    expect(orderSideForIntent("CLOSE_SHORT", "SHORT")).toBe("BUY");
  });

  it("默认 OPEN_LONG + 持有空头 + 只勾 Reduce-Only 时不拦截，并提交 BUY + REDUCE", () => {
    expect(isHedgeOpenBlocked("OPEN_LONG", "SHORT", true, true)).toBe(false);
    const intent = effectiveOrderIntent("OPEN_LONG", true);
    expect(intent).toBe("REDUCE");
    expect(orderSideForIntent(intent, "SHORT")).toBe("BUY");
  });

  it("持有多头只勾 Reduce-Only 仍提交 SELL + REDUCE", () => {
    expect(isHedgeOpenBlocked("OPEN_LONG", "LONG", true, true)).toBe(false);
    expect(orderSideForIntent(effectiveOrderIntent("OPEN_LONG", true), "LONG")).toBe("SELL");
  });

  it("未勾 Reduce-Only 时，持有空头不能开多", () => {
    expect(isHedgeOpenBlocked("OPEN_LONG", "SHORT", true, false)).toBe(true);
  });
});
