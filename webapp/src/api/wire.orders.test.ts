import { describe, expect, it } from "vitest";
import { fromWireOrder, type WireOrder } from "./wire";

function wire(status: string): WireOrder {
  return {
    id: 1,
    symbol: "BTCUSDT",
    side: "BUY",
    order_type: "LIMIT",
    status,
    quantity: 1,
    price: 100,
    avg_fill_price: null,
    trace_id: "t",
    position_id: null,
    ai_decision_id: null,
    submitted_at: "2026-12-29T00:00:00Z",
    filled_at: null,
    market_type: "SPOT",
    reduce_only: false,
    filled_quantity: 0,
  };
}

describe("订单状态映射", () => {
  it("pending 映射为可撤挂单 WORKING", () => {
    expect(fromWireOrder(wire("pending")).status).toBe("WORKING");
  });

  it("partially_filled 映射为 PARTIAL，仍可撤单", () => {
    expect(fromWireOrder(wire("partially_filled")).status).toBe("PARTIAL");
  });

  it("failed 映射为 FAILED，不能当成挂单", () => {
    expect(fromWireOrder(wire("failed")).status).toBe("FAILED");
  });
});
