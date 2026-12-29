import { describe, expect, it } from "vitest";
import { orderSideForIntent } from "./market";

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
});
