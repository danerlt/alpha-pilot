/** G-12 引擎心跳横幅。存活状态只读 GET /api/engine/heartbeat。 */
import { AlertTriangle } from "lucide-react";
import { useEngineHeartbeat } from "@/api/queries";
import {
  UNKNOWN_HEARTBEAT_MESSAGE,
  resolveEngineLiveness,
  unavailableHeartbeatMessage,
} from "@/lib/engineDisplay";

export function EngineBanner() {
  const heartbeat = useEngineHeartbeat();
  const status = resolveEngineLiveness({ isError: heartbeat.isError, data: heartbeat.data });
  if (status === "available" || status === "starting" || status === "pending") return null;
  const msg =
    status === "unavailable" && heartbeat.data
      ? unavailableHeartbeatMessage(heartbeat.data)
      : UNKNOWN_HEARTBEAT_MESSAGE;
  return (
    <div role="alert" className="mb-4 flex items-center gap-2 rounded-md border border-amber bg-amber-soft px-3 py-2.5 text-xs text-amber">
      <AlertTriangle size={14} />
      <span>{msg}</span>
    </div>
  );
}
