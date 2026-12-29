import { describe, expect, it } from "vitest";
import type { EngineHeartbeat } from "@/api/types";
import {
  engineLivenessLabel,
  resolveEngineLiveness,
  unavailableHeartbeatMessage,
} from "./engineDisplay";

const available: EngineHeartbeat = {
  tradingMode: "testnet",
  engineStatus: "available",
  checkedAt: "2026-12-29T13:00:00+00:00",
  positionMonitor: {
    lastOkAt: "2026-12-29T12:59:55+00:00",
    intervalSeconds: 10,
    staleAfterSeconds: 30,
    ageSeconds: 5,
    stale: false,
  },
  strategyLoop: {
    lastOkAt: "2026-12-29T12:50:00+00:00",
    intervalSeconds: 900,
    staleAfterSeconds: 1920,
    ageSeconds: 600,
    stale: false,
    lastResult: "ran",
  },
  unavailableReasons: [],
  graceStartedAt: "2026-12-29T12:00:00+00:00",
};

describe("resolveEngineLiveness", () => {
  it("请求失败时为 unknown，不显示运行中", () => {
    expect(resolveEngineLiveness({ isError: true, data: available })).toBe("unknown");
    expect(engineLivenessLabel("unknown")).toBe("引擎状态未知");
  });

  it("available / starting / unavailable 按接口状态展示", () => {
    expect(resolveEngineLiveness({ isError: false, data: available })).toBe("available");
    expect(resolveEngineLiveness({ isError: false, data: { ...available, engineStatus: "starting" } })).toBe("starting");
    expect(resolveEngineLiveness({ isError: false, data: { ...available, engineStatus: "unavailable" } })).toBe("unavailable");
  });
});

describe("unavailableHeartbeatMessage", () => {
  it("同时带上两个 last_ok_at", () => {
    const msg = unavailableHeartbeatMessage({
      ...available,
      engineStatus: "unavailable",
      unavailableReasons: ["position_monitor_stale"],
    });
    expect(msg).toContain("止损监控或策略循环已超过设定时间没有心跳");
    expect(msg).toContain("2026-12-29T12:59:55+00:00");
    expect(msg).toContain("2026-12-29T12:50:00+00:00");
  });
});
