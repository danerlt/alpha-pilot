/**
 * Pilot AI 对话流 —— POST /api/agent/chat SSE。
 * 事件序：tool_call → delta → draft? → done {invocation_id, session_id, pending_action_id?}。
 * 多轮上下文由服务端按 session_id 读取新会话表，前端不读旧 history 接口。
 */
import { USE_MOCK } from "./client";
import { config } from "@/config";

export interface AgentDraftEvent {
  draft_id: number;
  session_id: number;
  base_version_id: number | null;
  spec: Record<string, unknown>;
  diff: Array<{ field: string; old: unknown; new: unknown; change: string }>;
}

export interface AgentChatCallbacks {
  onToolCall: (name: string, status: "start" | "done") => void;
  onDelta: (text: string) => void;
  onDraft?: (draft: AgentDraftEvent) => void;
  onDone: (invocationId: string, pendingActionId: string | null, sessionId: string | null) => void;
  onError: (msg: string) => void;
}

export interface AgentChatRequest {
  message: string;
  session_id?: number | null;
  agent_id?: number | null;
}

/** 发起一次对话流；返回中断函数 */
export function streamAgentChat(
  message: string,
  cb: AgentChatCallbacks,
  extra?: Omit<AgentChatRequest, "message">,
): () => void {
  if (USE_MOCK) return mockChat(message, cb, extra);
  return sseChat({ message, ...extra }, cb);
}

const SCRIPTED: Record<
  string,
  { tools: string[]; answer: string; pendingActionId?: string; draft?: boolean }
> = {
  默认: {
    tools: ["get_positions", "get_risk_state"],
    answer:
      "当前持有 BTCUSDT、ETHUSDT 两个多头仓位，合计占权益 12%。日内亏损 -0.48%，距 -3% 熔断线空间充足，风险敞口处于低位。",
  },
  收紧: {
    tools: ["get_risk_limits"],
    answer:
      "建议将 MAX_DAILY_LOSS_PCT 由 3% 收紧至 2%。该修改属于硬风控变更，需要你人工确认后才会生效。",
    pendingActionId: "1",
  },
  草稿: {
    tools: ["get_positions"],
    answer: "已根据对话生成交易智能体草稿，请人工确认后保存为新版本。",
    draft: true,
  },
};

const MOCK_SPEC = {
  name: "BTC 趋势助手",
  prompt: "只观察 BTC 与 ETH，不直接下单。",
  thesis: "均线多头时提高关注。",
  symbols: ["BTCUSDT", "ETHUSDT"],
  market_types: ["spot"],
  timeframe: "1h",
  tools: ["get_positions", "get_risk_state"],
  capital_quota: 1500,
  memory: "偏好回撤后的确认信号",
};

const MOCK_DIFF = [
  { field: "name", old: "", new: "BTC 趋势助手", change: "added" },
  { field: "prompt", old: "", new: MOCK_SPEC.prompt, change: "added" },
  { field: "thesis", old: "", new: MOCK_SPEC.thesis, change: "added" },
  { field: "symbols", old: [], new: MOCK_SPEC.symbols, change: "added" },
  { field: "market_types", old: [], new: MOCK_SPEC.market_types, change: "added" },
  { field: "timeframe", old: "", new: "1h", change: "added" },
  { field: "tools", old: [], new: MOCK_SPEC.tools, change: "added" },
  { field: "capital_quota", old: null, new: 1500, change: "added" },
  { field: "memory", old: "", new: MOCK_SPEC.memory, change: "added" },
];

function mockChat(
  message: string,
  cb: AgentChatCallbacks,
  extra?: Omit<AgentChatRequest, "message">,
): () => void {
  const script = message.includes("收紧")
    ? SCRIPTED.收紧
    : message.includes("草稿") || message.includes("智能体")
      ? SCRIPTED.草稿
      : SCRIPTED.默认;
  const sessionId = extra?.session_id ?? 101;
  const timers: ReturnType<typeof setTimeout>[] = [];
  script.tools.forEach((t, i) => {
    timers.push(setTimeout(() => cb.onToolCall(t, "start"), 300 + i * 500));
    timers.push(setTimeout(() => cb.onToolCall(t, "done"), 650 + i * 500));
  });
  const start = 400 + script.tools.length * 500;
  const chunks = script.answer.match(/.{1,6}/g) ?? [];
  chunks.forEach((c, i) => {
    timers.push(setTimeout(() => cb.onDelta(c), start + i * 60));
  });
  const afterText = start + chunks.length * 60 + 80;
  if (script.draft) {
    timers.push(
      setTimeout(() => {
        cb.onDraft?.({
          draft_id: 11,
          session_id: sessionId,
          base_version_id: extra?.agent_id ? 1 : null,
          spec: MOCK_SPEC,
          diff: MOCK_DIFF,
        });
      }, afterText),
    );
  }
  timers.push(
    setTimeout(
      () => cb.onDone("mock-1", script.pendingActionId ?? null, String(sessionId)),
      afterText + (script.draft ? 40 : 20),
    ),
  );
  return () => timers.forEach(clearTimeout);
}

function sseChat(body: AgentChatRequest, cb: AgentChatCallbacks): () => void {
  const controller = new AbortController();

  void (async () => {
    try {
      const res = await fetch(`${config.apiBaseUrl}/api/agent/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          message: body.message,
          session_id: body.session_id ?? undefined,
          agent_id: body.agent_id ?? undefined,
        }),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        cb.onError(`对话请求失败（${res.status}）`);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let idx: number;
        while ((idx = buf.indexOf("\n\n")) >= 0) {
          const frame = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          const evMatch = frame.match(/^event: (.+)$/m);
          const dataMatch = frame.match(/^data: (.+)$/m);
          if (!evMatch || !dataMatch) continue;
          const data = JSON.parse(dataMatch[1]) as Record<string, unknown>;
          switch (evMatch[1]) {
            case "tool_call":
              cb.onToolCall(
                String(data.name ?? ""),
                data.status === "done" ? "done" : "start",
              );
              break;
            case "delta":
              cb.onDelta(String(data.text ?? ""));
              break;
            case "draft":
              cb.onDraft?.({
                draft_id: Number(data.draft_id),
                session_id: Number(data.session_id),
                base_version_id:
                  data.base_version_id == null ? null : Number(data.base_version_id),
                spec: (data.spec ?? {}) as Record<string, unknown>,
                diff: Array.isArray(data.diff)
                  ? (data.diff as AgentDraftEvent["diff"])
                  : [],
              });
              break;
            case "done":
              cb.onDone(
                String(data.invocation_id ?? ""),
                data.pending_action_id != null
                  ? String(data.pending_action_id)
                  : null,
                data.session_id != null ? String(data.session_id) : null,
              );
              break;
          }
        }
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        cb.onError(e instanceof Error ? e.message : "对话流中断");
      }
    }
  })();

  return () => controller.abort();
}
