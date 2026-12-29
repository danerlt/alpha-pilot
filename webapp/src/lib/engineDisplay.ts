/** G-12 引擎存活展示：只根据 GET /api/engine/heartbeat 的结果，不看 /api/health、kill-switch 或 WS。 */
import type { EngineHeartbeat } from "@/api/types";

export type EngineLiveness = "available" | "starting" | "unavailable" | "unknown" | "pending";

export function resolveEngineLiveness(opts: {
  isError: boolean;
  data: EngineHeartbeat | undefined;
}): EngineLiveness {
  if (opts.isError) return "unknown";
  if (!opts.data) return "pending";
  return opts.data.engineStatus;
}

export function engineLivenessLabel(status: EngineLiveness): string {
  if (status === "available") return "引擎运行中";
  if (status === "starting") return "引擎启动中";
  if (status === "unavailable") return "引擎不可用";
  if (status === "unknown") return "引擎状态未知";
  return "引擎状态读取中";
}

export function formatHeartbeatTime(value: string | null | undefined): string {
  if (!value) return "无";
  return value;
}

export function unavailableHeartbeatMessage(hb: EngineHeartbeat): string {
  const reasons = hb.unavailableReasons.length > 0 ? hb.unavailableReasons.join("、") : "心跳超时";
  return (
    `引擎不可用：止损监控或策略循环已超过设定时间没有心跳（${reasons}）。` +
    `止损监控 last_ok_at=${formatHeartbeatTime(hb.positionMonitor.lastOkAt)}，` +
    `策略循环 last_ok_at=${formatHeartbeatTime(hb.strategyLoop.lastOkAt)}。`
  );
}

export const UNKNOWN_HEARTBEAT_MESSAGE = "引擎状态未知：心跳接口请求失败或超时，不能显示为运行中。";
