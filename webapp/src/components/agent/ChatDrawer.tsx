/**
 * Pilot AI 对话抽屉 —— 多轮会话、草稿 Diff、人工保存版本，以及实验室一键入口。
 * 会话展示只读 /api/agent/sessions/{id}，不读旧的 /api/agent/history。
 */
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { BrainCircuit, Check, Loader2, Send, X } from "lucide-react";
import type { ChatMessage, LabCandidate, LabSlot } from "@/api/types";
import { agentApi } from "@/api/services";
import { streamAgentChat, type AgentDraftEvent } from "@/api/agentStream";
import { labApi } from "@/api/services";
import { stream } from "@/api/stream";
import { Pill } from "@/components/ui/atoms";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";

const QUICK = [
  "当前持仓风险敞口多大？",
  "解释最近一次决策",
  "帮我生成一个 BTC/ETH 交易智能体草稿",
  "帮我收紧日亏损阈值",
];

const SESSION_KEY = "ap.pilot.session_id";

type DraftCard = AgentDraftEvent & { status: string; savedVersionId?: number };

function formatDiffValue(value: unknown): string {
  if (value == null || value === "") return "—";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function ChatDrawer({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [agentId, setAgentId] = useState<number | null>(null);
  const [agents, setAgents] = useState<Array<{ id: number; name: string }>>([]);
  const [draft, setDraft] = useState<DraftCard | null>(null);
  const [savedVersionId, setSavedVersionId] = useState<number | null>(null);
  const [candidate, setCandidate] = useState<LabCandidate | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [memoryNote, setMemoryNote] = useState<string | null>(null);
  const [memories, setMemories] = useState<Array<{ id: number; content: string }>>([]);
  const [confirming, setConfirming] = useState<{ msgId: string; actionId: string } | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<
    null | "save" | "discard" | "submit" | "start" | "canary" | "live" | "rollback" | "propose" | "accept-proposal" | "discard-proposal"
  >(null);
  const [proposals, setProposals] = useState<Array<Record<string, unknown>>>([]);
  const [activeProposalId, setActiveProposalId] = useState<number | null>(null);
  const [rollbackSlot, setRollbackSlot] = useState<LabSlot | "">("");
  const [rollbackReason, setRollbackReason] = useState("drawer rollback");
  const bodyRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<(() => void) | null>(null);
  const seqRef = useRef(0);

  useEffect(() => {
    if (!open) return;
    agentApi.tradingAgents().then((rows) => {
      setAgents(rows.map((r) => ({ id: r.id, name: r.name })));
    }).catch(() => {});
    const stored = sessionStorage.getItem(SESSION_KEY);
    if (!stored) return;
    const sid = Number(stored);
    if (!Number.isFinite(sid)) return;
    agentApi
      .session(sid)
      .then((payload) => {
        setSessionId(payload.session_id);
        setAgentId(payload.agent_id);
        const restored: ChatMessage[] = payload.messages.map((m) => ({
          id: `s_${m.id}`,
          role: m.role === "user" ? "user" : "assistant",
          text: m.content,
        }));
        setMessages(restored);
        const lastDraft = [...payload.messages].reverse().find((m) => m.draft)?.draft;
        if (lastDraft) {
          setDraft({
            draft_id: lastDraft.id,
            session_id: lastDraft.session_id,
            base_version_id: lastDraft.base_version_id,
            spec: lastDraft.spec,
            diff: lastDraft.diff,
            status: lastDraft.status,
          });
        }
      })
      .catch(() => {
        sessionStorage.removeItem(SESSION_KEY);
      });
  }, [open]);

  useEffect(() => {
    if (!agentId) {
      setMemories([]);
      setMemoryNote(null);
      setProposals([]);
      setActiveProposalId(null);
      return;
    }
    agentApi.tradingAgent(agentId).then((detail) => {
      setMemoryNote(detail.memory_note);
      setMemories(detail.memories.map((m) => ({ id: m.id, content: m.content })));
      if (detail.current_version_id) setSavedVersionId(detail.current_version_id);
    }).catch(() => {});
    agentApi.proposals(agentId).then((rows) => {
      setProposals(rows);
    }).catch(() => setProposals([]));
  }, [agentId]);

  useEffect(() => {
    const el = bodyRef.current;
    if (el && typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight });
    } else if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, draft]);

  useEffect(() => () => abortRef.current?.(), []);

  const resetConversation = () => {
    abortRef.current?.();
    abortRef.current = null;
    setBusy(false);
    setSessionId(null);
    sessionStorage.removeItem(SESSION_KEY);
    setMessages([]);
    setDraft(null);
    setSavedVersionId(null);
    setCandidate(null);
    setActionError(null);
    setPendingConfirm(null);
  };

  const switchAgent = (nextAgentId: number | null) => {
    if (nextAgentId === agentId) return;
    resetConversation();
    setProposals([]);
    setActiveProposalId(null);
    setAgentId(nextAgentId);
  };

  const send = (text: string) => {
    if (!text.trim() || busy) return;
    const n = ++seqRef.current;
    const aiId = `m_${n}_a`;
    setMessages((m) => [
      ...m,
      { id: `m_${n}_u`, role: "user", text },
      { id: aiId, role: "assistant", text: "", tools: [] },
    ]);
    setInput("");
    setBusy(true);
    setActionError(null);

    const patch = (fn: (msg: ChatMessage) => ChatMessage) =>
      setMessages((m) => m.map((msg) => (msg.id === aiId ? fn(msg) : msg)));

    abortRef.current = streamAgentChat(
      text,
      {
        onToolCall: (name, status) =>
          patch((msg) => {
            const st = status === "done" ? ("done" as const) : ("running" as const);
            const tools = [...(msg.tools ?? [])];
            const i = tools.findIndex((t) => t.name === name);
            if (i >= 0) tools[i] = { name, status: st };
            else tools.push({ name, status: st });
            return { ...msg, tools };
          }),
        onDelta: (text_) => patch((msg) => ({ ...msg, text: msg.text + text_ })),
        onDraft: (ev) => {
          setDraft({ ...ev, status: "draft" });
          setSavedVersionId(null);
        },
        onDone: (_invocationId, pendingActionId, sid) => {
          setBusy(false);
          if (sid) {
            const next = Number(sid);
            setSessionId(next);
            sessionStorage.setItem(SESSION_KEY, String(next));
          }
          if (pendingActionId) {
            patch((msg) => ({
              ...msg,
              pendingAction: { id: pendingActionId, label: "待确认的配置修改" },
            }));
          }
        },
        onError: (err) => {
          setBusy(false);
          patch((msg) => ({
            ...msg,
            text: msg.text || `⚠ ${err}`,
          }));
        },
      },
      { session_id: sessionId, agent_id: agentId },
    );
  };

  const applyPending = async () => {
    if (!confirming) return;
    try {
      const r = await agentApi.confirmAction(confirming.actionId);
      setMessages((m) =>
        m.map((msg) =>
          msg.id === confirming.msgId && msg.pendingAction
            ? {
                ...msg,
                pendingAction: {
                  ...msg.pendingAction,
                  label: r.key ? `${r.key} → ${r.value}` : msg.pendingAction.label,
                  applied: true,
                },
              }
            : msg,
        ),
      );
      stream.emitEvent({
        kind: "system",
        msg: `Agent 配置修改已人工确认 · ${r.key ?? confirming.actionId} · 已落审计`,
        tone: "amber",
      });
    } catch (e) {
      stream.emitEvent({
        kind: "system",
        msg: `Agent 配置确认失败 · ${e instanceof Error ? e.message : "未知错误"}`,
        tone: "rose",
      });
    } finally {
      setConfirming(null);
    }
  };

  const runConfirmed = async () => {
    if (!pendingConfirm) return;
    setActionError(null);
    try {
      if (pendingConfirm === "save" && draft) {
        const saved = await agentApi.saveDraft(draft.draft_id);
        setDraft({ ...draft, status: "saved", savedVersionId: saved.version_id });
        setSavedVersionId(saved.version_id);
        setAgentId(saved.agent_id);
        const rows = await agentApi.tradingAgents();
        setAgents(rows.map((r) => ({ id: r.id, name: r.name })));
      } else if (pendingConfirm === "discard" && draft) {
        await agentApi.discardDraft(draft.draft_id);
        setDraft({ ...draft, status: "discarded" });
      } else if (pendingConfirm === "submit" && savedVersionId) {
        const row = await agentApi.submitVersionToLab(savedVersionId);
        setCandidate(row);
      } else if (pendingConfirm === "start" && candidate) {
        const row = await labApi.start(candidate.id);
        setCandidate(row);
      } else if (pendingConfirm === "canary" && candidate) {
        const symbols = Array.isArray(draft?.spec.symbols)
          ? (draft?.spec.symbols as string[])
          : ["BTCUSDT"];
        const row = await labApi.promote(candidate.id, { symbols });
        setCandidate(row);
      } else if (pendingConfirm === "live" && candidate) {
        const row = await labApi.promote(candidate.id);
        setCandidate(row);
      } else if (pendingConfirm === "propose" && agentId) {
        await agentApi.proposeVersion(agentId);
        const rows = await agentApi.proposals(agentId);
        setProposals(rows);
      } else if (pendingConfirm === "accept-proposal" && activeProposalId) {
        try {
          const accepted = await agentApi.acceptProposal(activeProposalId);
          const versionId = Number(accepted.version_id);
          if (Number.isFinite(versionId)) setSavedVersionId(versionId);
          if (agentId) setProposals(await agentApi.proposals(agentId));
        } catch (e) {
          const message = e instanceof Error ? e.message : "确认提案失败";
          setActionError(message.includes("proposal_stale") || message.includes("过期") ? "提案已过期，请重新生成" : message);
          return;
        }
      } else if (pendingConfirm === "discard-proposal" && activeProposalId) {
        await agentApi.discardProposal(activeProposalId);
        if (agentId) setProposals(await agentApi.proposals(agentId));
      } else if (pendingConfirm === "rollback") {
        if (rollbackSlot !== "live" && rollbackSlot !== "canary") {
          setActionError("回滚必须指定 slot");
          return;
        }
        await labApi.rollback({ reason: rollbackReason, slot: rollbackSlot });
      }
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setPendingConfirm(null);
    }
  };

  if (!open) return null;
  const canSubmitLab = Boolean(savedVersionId) && draft?.status === "saved";
  const canStart = candidate?.stage === "QUEUED" && candidate.historyStatus === "passed";

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-bg-0/40"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="flex h-full w-[480px] flex-col border-l border-line bg-bg-1 shadow-3">
        <div className="flex items-center gap-2.5 border-b border-line-soft px-4 py-3.5">
          <BrainCircuit size={16} className="text-violet" />
          <div className="flex-1">
            <div className="text-sm font-semibold text-fg-1">Pilot AI</div>
            <div className="font-mono text-micro text-fg-4">
              多轮构建器 · 草稿需人工确认 · 不驱动下单
            </div>
          </div>
          <button
            onClick={onClose}
            className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-xs border border-line-soft text-fg-4 hover:text-fg-1"
          >
            <X size={14} />
          </button>
        </div>

        <div className="flex items-center gap-2 border-b border-line-soft px-4 py-2">
          <label className="font-mono text-micro text-fg-4">智能体</label>
          <select
            data-testid="agent-select"
            value={agentId ?? ""}
            onChange={(e) => switchAgent(e.target.value ? Number(e.target.value) : null)}
            className="flex-1 rounded-xs border border-line bg-bg-3 px-2 py-1 text-xs text-fg-1"
          >
            <option value="">新建智能体</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>{a.name}</option>
            ))}
          </select>
        </div>

        <div ref={bodyRef} className="flex flex-1 flex-col gap-3 overflow-auto px-4 py-4">
          {messages.length === 0 && (
            <div className="mt-6 flex flex-col items-center gap-3 text-center">
              <BrainCircuit size={28} className="text-violet" />
              <div className="text-sm text-fg-3">
                多轮对话可生成交易智能体草稿。保存、送入实验室和晋级都需要人工确认。
              </div>
            </div>
          )}
          {messages.map((m) =>
            m.role === "user" ? (
              <div
                key={m.id}
                className="ml-10 self-end rounded-md rounded-br-xs bg-bg-3 px-3 py-2 text-sm text-fg-1"
              >
                {m.text}
              </div>
            ) : (
              <div key={m.id} className="mr-6 flex flex-col gap-1.5">
                {m.tools && m.tools.length > 0 && (
                  <div className="flex flex-col gap-1">
                    {m.tools.map((t) => (
                      <div
                        key={t.name}
                        className="flex items-center gap-1.5 font-mono text-micro text-fg-3"
                      >
                        {t.status === "done" ? (
                          <Check size={10} className="text-mint" />
                        ) : (
                          <Loader2 size={10} className="animate-spin text-violet" />
                        )}
                        {t.name}
                      </div>
                    ))}
                  </div>
                )}
                {(m.text || busy) && (
                  <div className="rounded-md rounded-bl-xs border border-violet/20 bg-bg-2 px-3 py-2 text-sm leading-relaxed text-fg-1">
                    {m.text}
                    {busy && m.text.length === 0 && (
                      <span className="font-mono text-fg-4">…</span>
                    )}
                  </div>
                )}
                {m.pendingAction && (
                  <div
                    className={`flex items-center justify-between rounded-sm border px-3 py-2 ${
                      m.pendingAction.applied
                        ? "border-mint/30 bg-mint-soft"
                        : "border-amber/30 bg-amber-soft"
                    }`}
                  >
                    <span
                      className={`font-mono text-xs ${m.pendingAction.applied ? "text-mint" : "text-amber"}`}
                    >
                      {m.pendingAction.label}
                    </span>
                    {m.pendingAction.applied ? (
                      <span className="flex items-center gap-1 font-mono text-micro font-semibold text-mint">
                        <Check size={11} strokeWidth={2.6} /> 已确认生效
                      </span>
                    ) : (
                      <button
                        onClick={() =>
                          setConfirming({ msgId: m.id, actionId: m.pendingAction!.id })
                        }
                        className="cursor-pointer rounded-xs bg-amber px-2 py-1 text-micro font-semibold text-bg-0 hover:brightness-110"
                      >
                        应用修改（需确认）
                      </button>
                    )}
                  </div>
                )}
              </div>
            ),
          )}

          {agentId && (
            <div className="rounded-sm border border-violet/30 bg-bg-2 p-3" data-testid="proposal-panel">
              <div className="mb-2 flex items-center justify-between">
                <div className="text-sm font-semibold text-fg-1">版本提案</div>
                <button
                  data-testid="propose-version"
                  onClick={() => setPendingConfirm("propose")}
                  className="cursor-pointer rounded-xs bg-violet px-2 py-1 text-micro font-semibold text-bg-0"
                >
                  基于证据生成版本提案
                </button>
              </div>
              <div className="mb-2 text-micro text-fg-4">
                evaluation_scope=params_only_prompt_not_replayed。确定性回放仅验证标的/市场/周期与可学习参数，提示词/思路变更的真实效果须由影子运行验证
              </div>
              {proposals.filter((p) => p.status === "draft").length === 0 ? (
                <div className="text-micro text-fg-4">暂无待确认提案</div>
              ) : (
                proposals.filter((p) => p.status === "draft").map((proposal) => (
                  <div key={String(proposal.id)} className="mt-2 rounded-xs border border-line-soft p-2" data-testid={`proposal-${proposal.id}`}>
                    <div className="text-micro text-fg-2">{String(proposal.rationale ?? "")}</div>
                    <div className="mt-1 font-mono text-micro text-fg-4">客观证据已由服务端聚合，模型不得自评。</div>
                    <table className="mt-2 w-full text-left text-micro">
                      <thead className="font-mono text-fg-4">
                        <tr><th>规格字段</th><th>当前</th><th>提案</th><th>变化</th></tr>
                      </thead>
                      <tbody>
                        {(Array.isArray(proposal.spec_diff) ? proposal.spec_diff as Array<Record<string, unknown>> : []).map((row) => (
                          <tr key={String(row.field)} className="border-t border-line-soft">
                            <td className="py-1 font-mono">{String(row.field)}</td>
                            <td>{formatDiffValue(row.old)}</td>
                            <td>{formatDiffValue(row.new)}</td>
                            <td>{String(row.change)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <table className="mt-2 w-full text-left text-micro">
                      <thead className="font-mono text-fg-4">
                        <tr><th>参数</th><th>基线</th><th>提案后</th></tr>
                      </thead>
                      <tbody>
                        {(Array.isArray(proposal.params_diff) ? proposal.params_diff as Array<Record<string, unknown>> : []).map((row) => (
                          <tr key={String(row.key)} className="border-t border-line-soft">
                            <td className="py-1 font-mono">{String(row.key)}</td>
                            <td>{formatDiffValue(row.before)}</td>
                            <td>{formatDiffValue(row.after)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <div className="mt-2 flex gap-1.5">
                      <button
                        data-testid={`accept-proposal-${proposal.id}`}
                        onClick={() => { setActiveProposalId(Number(proposal.id)); setPendingConfirm("accept-proposal"); }}
                        className="cursor-pointer rounded-xs bg-violet px-2 py-1 text-micro font-semibold text-bg-0"
                      >
                        确认保存为新版本
                      </button>
                      <button
                        data-testid={`discard-proposal-${proposal.id}`}
                        onClick={() => { setActiveProposalId(Number(proposal.id)); setPendingConfirm("discard-proposal"); }}
                        className="cursor-pointer rounded-xs border border-line px-2 py-1 text-micro text-fg-2"
                      >
                        丢弃
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {draft && (
            <div className="rounded-sm border border-violet/30 bg-bg-2 p-3" data-testid="draft-card">
              <div className="mb-2 flex items-center justify-between">
                <div className="text-sm font-semibold text-fg-1">智能体草稿</div>
                <Pill tone="violet">{draft.status}</Pill>
              </div>
              <table className="w-full text-left text-micro">
                <thead className="font-mono text-fg-4">
                  <tr>
                    <th className="py-1">字段</th>
                    <th>当前版本</th>
                    <th>草稿</th>
                    <th>变化</th>
                  </tr>
                </thead>
                <tbody>
                  {draft.diff.map((row) => (
                    <tr key={row.field} className="border-t border-line-soft align-top">
                      <td className="py-1 font-mono text-fg-2">{row.field}</td>
                      <td className="py-1 text-fg-3">{formatDiffValue(row.old)}</td>
                      <td className="py-1 text-fg-1">{formatDiffValue(row.new)}</td>
                      <td className="py-1 font-mono text-fg-3">{row.change}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="mt-3 flex flex-wrap gap-1.5">
                <button
                  disabled={draft.status !== "draft"}
                  onClick={() => setPendingConfirm("save")}
                  className="cursor-pointer rounded-xs bg-violet px-2 py-1 text-micro font-semibold text-bg-0 disabled:opacity-40"
                >
                  保存为新版本
                </button>
                <button
                  disabled={draft.status !== "draft"}
                  onClick={() => setPendingConfirm("discard")}
                  className="cursor-pointer rounded-xs border border-line px-2 py-1 text-micro text-fg-2 disabled:opacity-40"
                >
                  丢弃草稿
                </button>
                <button
                  data-testid="submit-lab"
                  disabled={!canSubmitLab}
                  onClick={() => setPendingConfirm("submit")}
                  className="cursor-pointer rounded-xs border border-violet/40 px-2 py-1 text-micro text-violet disabled:opacity-40"
                >
                  送入实验室
                </button>
              </div>
            </div>
          )}

          {candidate && (
            <div className="rounded-sm border border-line bg-bg-2 p-3 text-xs" data-testid="lab-candidate">
              <div className="font-mono text-fg-2">
                候选 #{candidate.id} · {candidate.stage} · 历史验证 {candidate.historyStatus ?? "—"}
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <button
                  disabled={!canStart}
                  onClick={() => setPendingConfirm("start")}
                  className="cursor-pointer rounded-xs border border-line px-2 py-1 text-micro disabled:opacity-40"
                >
                  开始影子运行
                </button>
                <button
                  disabled={candidate.stage !== "SHADOW"}
                  onClick={() => setPendingConfirm("canary")}
                  className="cursor-pointer rounded-xs border border-line px-2 py-1 text-micro disabled:opacity-40"
                >
                  申请灰度
                </button>
                <button
                  disabled={candidate.stage !== "CANARY"}
                  onClick={() => setPendingConfirm("live")}
                  className="cursor-pointer rounded-xs border border-line px-2 py-1 text-micro disabled:opacity-40"
                >
                  申请上线
                </button>
                <Link to="/lab" className="rounded-xs border border-line px-2 py-1 text-micro text-violet">
                  打开实验室
                </Link>
              </div>
            </div>
          )}

          <div className="rounded-sm border border-line-soft p-3 text-xs">
            <div className="mb-1 font-semibold text-fg-2">实验室参数版本回滚</div>
            <div className="mb-2 text-fg-4">只回滚实验室参数版本，必须指定 slot。本步不提供智能体版本回滚。</div>
            <div className="flex gap-2">
              <label className="flex items-center gap-1">
                <input type="radio" name="drawer-rollback-slot" checked={rollbackSlot === "live"} onChange={() => setRollbackSlot("live")} />
                live
              </label>
              <label className="flex items-center gap-1">
                <input type="radio" name="drawer-rollback-slot" checked={rollbackSlot === "canary"} onChange={() => setRollbackSlot("canary")} />
                canary
              </label>
            </div>
            <input
              value={rollbackReason}
              onChange={(e) => setRollbackReason(e.target.value)}
              placeholder="回滚原因"
              className="mt-2 w-full rounded-xs border border-line bg-bg-3 px-2 py-1 text-xs text-fg-1"
            />
            <button
              disabled={rollbackSlot !== "live" && rollbackSlot !== "canary"}
              onClick={() => setPendingConfirm("rollback")}
              className="mt-2 cursor-pointer rounded-xs border border-rose/40 px-2 py-1 text-micro text-rose disabled:opacity-40"
            >
              回滚
            </button>
          </div>

          {(memoryNote || memories.length > 0) && (
            <div className="rounded-sm border border-line-soft p-3 text-xs text-fg-3">
              <div>{memoryNote ?? "记忆独立保存，不属于某一个智能体版本。"}</div>
              {memories.map((item) => (
                <div key={`memory-${item.id}`} className="mt-1 text-fg-2">{item.content}</div>
              ))}
            </div>
          )}

          {actionError && (
            <div className="rounded-sm border border-rose/30 bg-rose-soft px-3 py-2 text-xs text-rose" data-testid="drawer-error">
              {actionError}
            </div>
          )}
        </div>

        {messages.length === 0 && (
          <div className="flex flex-wrap gap-1.5 px-4 pb-2">
            {QUICK.map((qq) => (
              <button key={qq} onClick={() => send(qq)} className="cursor-pointer">
                <Pill tone="violet">{qq}</Pill>
              </button>
            ))}
          </div>
        )}

        <ConfirmDialog
          open={confirming !== null}
          onClose={() => setConfirming(null)}
          onConfirm={applyPending}
          title="确认应用 AI 建议的配置修改"
          confirmLabel="确认应用"
          body={
            <>
              将执行 Agent 提议的配置变更（服务端白名单复核）。硬风控修改需人工确认后才生效，
              操作将记录审计日志。
            </>
          }
        />

        <ConfirmDialog
          open={pendingConfirm !== null}
          onClose={() => setPendingConfirm(null)}
          onConfirm={runConfirmed}
          title="确认执行人工操作"
          confirmLabel="确认"
          confirmDisabled={pendingConfirm === "rollback" && rollbackSlot !== "live" && rollbackSlot !== "canary"}
          body="该动作需要人工确认。对话本身不能保存版本、不能晋级，也不能回滚。"
        />

        <div className="flex items-center gap-2 border-t border-line-soft px-4 py-3">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send(input)}
            placeholder="输入问题或描述想构建的智能体…"
            className="flex-1 rounded-sm border border-line bg-bg-3 px-3 py-2 text-sm text-fg-1 outline-none placeholder:text-fg-4 focus:border-violet"
          />
          <button
            aria-label="发送"
            onClick={() => send(input)}
            disabled={busy || !input.trim()}
            className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-sm bg-violet-soft text-violet disabled:opacity-40"
          >
            <Send size={15} />
          </button>
        </div>
      </div>
    </div>
  );
}
