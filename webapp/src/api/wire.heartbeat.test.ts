import { describe, expect, it } from "vitest";
import { fromWireEngineHeartbeat, type WireEngineHeartbeat } from "./wire";

const wire: WireEngineHeartbeat = {
  trading_mode: "testnet",
  engine_status: "available",
  checked_at: "2026-12-29T13:00:00+00:00",
  position_monitor: {
    last_ok_at: "2026-12-29T12:59:55+00:00",
    interval_seconds: 10,
    stale_after_seconds: 30,
    age_seconds: 5,
    stale: false,
  },
  strategy_loop: {
    last_ok_at: "2026-12-29T12:50:00+00:00",
    interval_seconds: 900,
    stale_after_seconds: 1920,
    age_seconds: 600,
    stale: false,
    last_result: "skipped_paused",
  },
  unavailable_reasons: [],
  grace_started_at: "2026-12-29T12:00:00+00:00",
};

describe("fromWireEngineHeartbeat", () => {
  it("映射契约字段，包含 grace_started_at", () => {
    const hb = fromWireEngineHeartbeat(wire);
    expect(hb.engineStatus).toBe("available");
    expect(hb.graceStartedAt).toBe("2026-12-29T12:00:00+00:00");
    expect(hb.positionMonitor.lastOkAt).toBe("2026-12-29T12:59:55+00:00");
    expect(hb.strategyLoop.lastResult).toBe("skipped_paused");
  });
});
