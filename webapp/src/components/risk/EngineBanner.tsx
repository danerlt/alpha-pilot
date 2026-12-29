/** 引擎心跳/可用性横幅。调度心跳接口尚未在契约中提供，当前用 /api/health 与 kill-switch 探测。 */
import { AlertTriangle } from "lucide-react";
import { useHealth, useKillSwitch } from "@/api/queries";
import { useConnectionState } from "@/hooks/useConnectionState";
import { ApiError } from "@/api/client";

export function EngineBanner() {
  const health = useHealth();
  const engine = useKillSwitch();
  const conn = useConnectionState();
  const healthDown = health.isError || (health.data != null && health.data.status !== "ok");
  const engineUnknown = engine.isError && !(engine.error instanceof ApiError && engine.error.status === 403);
  if (!healthDown && !engineUnknown && conn !== "disconnected") return null;
  const msg = healthDown
    ? "引擎不可用：健康检查失败或超时，自动交易与软件止损可能已停摆。"
    : engineUnknown
      ? "无法读取引擎状态，请检查权限或后端服务。"
      : "实时连接已断开，界面不再显示 LIVE。";
  return (
    <div role="alert" className="mb-4 flex items-center gap-2 rounded-md border border-amber bg-amber-soft px-3 py-2.5 text-xs text-amber">
      <AlertTriangle size={14} />
      <span>{msg}</span>
    </div>
  );
}
