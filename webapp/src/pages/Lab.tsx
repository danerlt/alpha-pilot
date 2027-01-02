/**
 * 策略实验室 —— 契约 v1：候选来源、学习记录、历史验证、参数版本、灰度范围、回滚、进化暂停/恢复。
 */
import { useCallback, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, FlaskConical, Layers, Pause } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { PageShell } from "@/components/shell/PageShell";
import { Card, Pill } from "@/components/ui/atoms";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import {
  useLabActiveVersions,
  useLabBacktests,
  useLabCandidates,
  useLabEvolutionStatus,
  useLabHistory,
  useLabLearningRecords,
  useLabVersions,
} from "@/api/queries";
import { qk } from "@/api/queryClient";
import { labApi } from "@/api/services";
import type { LabCandidate, LabLearningRecord, LabSlot, LabStage, LabVersion } from "@/api/types";
import { usePermission } from "@/auth/permissions";
import { assetClassLabel, marketTypeLabel } from "@/lib/market";
import {
  CANARY_SCOPE_COPY,
  EVOLUTION_VS_HALT_COPY,
  ROLLBACK_CONFIRM_COPY,
  canStartShadow,
  evaluationScopeLabel,
  formatParamValue,
  fundingCostLabel,
  historyStatusLabel,
  PROMPT_REPLAY_NOTE,
  labSourceLabel,
  labStageLabel,
  learningMarketLine,
  isTerminalLabStage,
  parseSymbolList,
  positionSideLabel,
  showContractFields,
  versionCurrencyLabel,
} from "@/lib/labDisplay";

const STAGE_TONE: Record<LabStage, "violet" | "default" | "amber" | "mint" | "rose"> = {
  SHADOW: "violet",
  QUEUED: "default",
  CANARY: "amber",
  LIVE: "mint",
  RETIRED: "default",
  ROLLED_BACK: "rose",
};

function VersionSummary({
  version,
  empty,
  loading = false,
}: {
  version: LabVersion | null;
  empty: string;
  loading?: boolean;
}) {
  if (loading) {
    return <div className="text-xs text-fg-4">加载中…</div>;
  }
  if (!version) {
    return <div className="text-xs text-fg-4">{empty}</div>;
  }
  return (
    <div className="flex flex-col gap-1.5 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono font-semibold text-fg-1">版本 {version.versionId}</span>
        {version.isCurrentLive && <Pill tone="mint">当前上线版本</Pill>}
        {version.isCurrentCanary && <Pill tone="amber">当前灰度版本</Pill>}
        {!version.isCurrentLive && !version.isCurrentCanary && (
          <Pill>{version.slot === "canary" ? "历史灰度版本" : "历史上线版本"}</Pill>
        )}
        <Pill>{version.slot}</Pill>
      </div>
      <div className="text-fg-3">
        改动：
        {version.changes.length === 0
          ? "—"
          : version.changes.map((c) => `${c.key} ${formatParamValue(c.before)} → ${formatParamValue(c.after)}`).join("；")}
      </div>
      <div className="font-mono text-fg-4">
        上一版本 {version.previousVersionId ?? "—"} · 生效 {version.appliedAt ?? "—"} · 触发 {version.triggerSource ?? "—"} · 审批 {version.approvedBy ?? "—"}
      </div>
      {version.slot === "canary" && (
        <div className="text-fg-3">
          灰度标的：{(version.canaryScope?.symbols ?? []).join("、") || "—"}
          <div className="mt-1 text-fg-4">{CANARY_SCOPE_COPY}</div>
        </div>
      )}
    </div>
  );
}

function metricText(value: unknown): string {
  if (value == null) return "—";
  if (typeof value === "number") return value.toFixed(4);
  return String(value);
}

function HistoryReplayPanel({ result }: { result: Record<string, unknown> }) {
  const slices = Array.isArray(result.per_slice_results) ? result.per_slice_results as Array<Record<string, unknown>> : [];
  const oos = (result.oos_metrics ?? result.oos ?? {}) as Record<string, unknown>;
  const isMetrics = (result.is_metrics ?? result.is ?? {}) as Record<string, unknown>;
  const scope = result.evaluation_scope ?? "params_only_prompt_not_replayed";
  return (
    <div className="mb-3 rounded-sm border border-line-soft bg-bg-3 px-3 py-2 text-[11px] text-fg-3" data-testid="history-replay-panel">
      <div className="font-mono text-fg-2">
        验证模式 {String(result.validation_mode ?? "—")} · evaluation_scope={evaluationScopeLabel(scope)}
      </div>
      <div className="mt-1 text-fg-4">{PROMPT_REPLAY_NOTE}</div>
      <div className="mt-2 grid gap-1 font-mono">
        <div>IS 净收益 {metricText(isMetrics.net_return_pct)} · 回撤 {metricText(isMetrics.max_drawdown_pct)} · 笔数 {metricText(isMetrics.trade_count)} · 胜率 {metricText(isMetrics.win_rate)} · 盈亏比 {metricText(isMetrics.profit_factor)}</div>
        <div>OOS 净收益 {metricText(oos.net_return_pct ?? result.oos_net_return_pct)} · 盯市回撤 {metricText(oos.max_drawdown_pct ?? result.oos_max_drawdown_pct)} · 笔数 {metricText(oos.trade_count)} · 胜率 {metricText(oos.win_rate)} · 盈亏比 {metricText(oos.profit_factor)}</div>
        <div>剔除极值收益 {metricText(oos.trimmed_net_return_pct)} · 永续资金费率 {fundingCostLabel((result.market_types as string[] | undefined)?.[0], oos.total_funding_cost_pct)}</div>
        {result.reason ? <div>失败原因码 {String(result.reason)}</div> : null}
      </div>
      {slices.length > 0 && (
        <div className="mt-2 flex flex-col gap-1">
          {slices.map((slice, idx) => {
            const sliceOos = (slice.oos ?? {}) as Record<string, unknown>;
            return (
              <div key={`${slice.symbol}-${slice.market_type}-${idx}`} className="font-mono">
                {String(slice.symbol)} / {String(slice.market_type)} · {slice.passed ? "通过" : "未通过"} · OOS {metricText(sliceOos.net_return_pct)} · 资金费率 {fundingCostLabel(slice.market_type, sliceOos.total_funding_cost_pct)}
                {slice.reason ? ` · ${String(slice.reason)}` : ""}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function CandidateCard({
  c,
  canSubmit,
  canApprove,
  onStart,
  onValidate,
  onPromote,
  onTerminate,
}: {
  c: LabCandidate;
  canSubmit: boolean;
  canApprove: boolean;
  onStart: (c: LabCandidate) => void;
  onValidate: (c: LabCandidate) => void;
  onPromote: (c: LabCandidate) => void;
  onTerminate: (c: LabCandidate) => void;
}) {
  const isQueued = c.stage === "QUEUED";
  const isTerminal = isTerminalLabStage(c.stage);
  const better =
    c.metrics.filter((m) => m.better === "shadow").length >
    c.metrics.filter((m) => m.better === "live").length;
  const startReady = canStartShadow(c.historyStatus);
  return (
    <div data-testid={`candidate-${c.stage}-${c.id}`}>
    <Card style={better && !isTerminal ? { borderColor: "rgba(124,92,255,.4)" } : undefined}>
      <div className="mb-3 flex items-start gap-3">
        <div className="flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-[9px] bg-violet-soft">
          <Layers size={16} className="text-violet" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-bold text-fg-1">{c.title}</span>
            <Pill tone={STAGE_TONE[c.stage]}>{labStageLabel(c.stage)}</Pill>
            <Pill tone={c.source === "manual" ? "default" : "violet"}>{labSourceLabel(c.source)}</Pill>
            {c.historyStatus && (
              <Pill tone={c.historyStatus === "passed" ? "mint" : c.historyStatus === "failed" ? "rose" : "amber"}>
                历史验证 {historyStatusLabel(c.historyStatus)}
              </Pill>
            )}
            {better && !isQueued && <Pill tone="mint">优于线上</Pill>}
          </div>
          <div className="mt-0.5 font-mono text-xs text-fg-4">
            {c.id} · 提交于 {c.createdAt} · 来源 {c.source}
            {c.sampleCount != null ? ` · 样本 ${c.sampleCount}` : ""}
            {c.baseVersionId != null ? ` · 基线版本 ${c.baseVersionId}` : ""}
            {c.appliedVersionId != null ? ` · 已应用版本 ${c.appliedVersionId}` : ""}
          </div>
        </div>
      </div>

      {c.paramChanges.length > 0 && (
        <div className="mb-3 text-xs text-fg-3">
          改动：
          {c.paramChanges.map((p) => `${p.key} ${formatParamValue(p.before)} → ${formatParamValue(p.after)}`).join("；")}
        </div>
      )}

      {c.historyResult && <HistoryReplayPanel result={c.historyResult} />}

      {isTerminal ? (
        <div className="text-xs text-fg-4">
          只读归档记录
          {c.rollbackReason ? ` · ${c.rollbackReason}` : ""}
        </div>
      ) : isQueued ? (
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex-1 text-xs text-fg-3">
            {startReady
              ? "历史验证已通过，可开始影子运行"
              : `历史验证${historyStatusLabel(c.historyStatus)}，通过前不能开始影子运行`}
          </div>
          {canSubmit && (
            <button
              onClick={() => onValidate(c)}
              className="cursor-pointer rounded-sm border border-line bg-bg-3 px-3.5 py-2 text-xs font-semibold text-fg-2"
            >
              运行历史验证
            </button>
          )}
          <button
            onClick={() => onStart(c)}
            disabled={!canSubmit || !startReady}
            className="cursor-pointer rounded-sm border border-violet bg-violet-soft px-3.5 py-2 text-xs font-semibold text-violet disabled:cursor-not-allowed disabled:opacity-50"
          >
            立即开始
          </button>
        </div>
      ) : (
        <>
          <div className="mb-3">
            <div className="mb-[5px] flex justify-between font-mono text-[10.5px] text-fg-3">
              <span>影子运行 第 {c.shadowDays}/14 天</span>
              <span>{c.shadowProgressPct}%</span>
            </div>
            <div className="h-[5px] overflow-hidden rounded-[3px] bg-bg-3">
              <div
                className="h-full rounded-[3px] bg-violet"
                style={{
                  width: `${c.shadowProgressPct}%`,
                  boxShadow: "0 0 8px var(--ap-violet-glow)",
                }}
              />
            </div>
          </div>

          <div className="grid grid-cols-[90px_1fr_1fr] gap-2 pb-1.5 pt-1 text-micro uppercase tracking-[.06em] text-fg-4">
            <span />
            <span className="text-violet">影子 (模拟)</span>
            <span>线上 (真实)</span>
          </div>
          {c.metrics.map((m) => (
            <div
              key={m.k}
              className="grid grid-cols-[90px_1fr_1fr] items-center gap-2 border-b border-line-soft py-[7px] text-[11.5px]"
            >
              <span className="text-fg-4">{m.k}</span>
              <span className={`font-mono font-semibold ${m.better === "shadow" ? "text-mint" : "text-fg-1"}`}>
                {m.shadow}
                {m.better === "shadow" && " ▲"}
              </span>
              <span className="font-mono text-fg-3">
                {m.live}
                {m.better === "live" && " ▲"}
              </span>
            </div>
          ))}

          {c.metricGroups.length > 0 && (
            <div className="mt-3 flex flex-col gap-2">
              {c.metricGroups.map((g) => (
                <div
                  key={`${g.assetClass}-${g.marketType}-${g.positionSide}`}
                  className="rounded-sm border border-line-soft px-3 py-2"
                  data-testid={`metric-group-${g.assetClass}-${g.marketType}-${g.positionSide}`}
                >
                  <div className="mb-1 text-xs font-semibold text-fg-2">
                    {learningMarketLine(g.assetClass, g.marketType, g.positionSide)}
                  </div>
                  {g.metrics.map((m) => (
                    <div key={m.k} className="flex justify-between font-mono text-[11px] text-fg-3">
                      <span>{m.k}</span>
                      <span>
                        影 {m.shadow} / 线 {m.live}
                      </span>
                    </div>
                  ))}
                  {showContractFields(g.marketType) ? (
                    <div className="mt-1 text-[11px] text-fg-4">永续分组可对照合约成交，学习记录中的资金费用仅出现在永续行</div>
                  ) : null}
                </div>
              ))}
            </div>
          )}

          {c.stage === "CANARY" && c.evidenceJson && (
            <div className="mt-3 font-mono text-[11px] text-fg-3">灰度证据 {JSON.stringify(c.evidenceJson)}</div>
          )}

          <div className="mt-3.5 flex items-center gap-2">
            {c.promotable && canApprove ? (
              <button
                onClick={() => onPromote(c)}
                className="cursor-pointer rounded-[9px] border-none bg-mint px-4 py-[9px] text-xs font-bold text-bg-0 hover:brightness-110"
              >
                {c.stage === "CANARY" ? "申请上线 →" : "申请灰度上线 →"}
              </button>
            ) : (
              <button
                disabled
                className="cursor-not-allowed rounded-[9px] border border-line bg-bg-3 px-4 py-[9px] text-xs font-semibold text-fg-4"
                title={c.blockReason}
              >
                {c.blockReason ?? "表现未达标"}
              </button>
            )}
            {canSubmit && !isTerminal && (
              <button
                onClick={() => onTerminate(c)}
                className="cursor-pointer rounded-[9px] border border-line bg-transparent px-3.5 py-[9px] text-xs text-fg-3 hover:text-rose"
              >
                终止
              </button>
            )}
            <span className="ml-auto font-mono text-micro text-fg-4">上线需人工批准</span>
          </div>
        </>
      )}
    </Card>
    </div>
  );
}

function LearningRow({ r }: { r: LabLearningRecord }) {
  const futures = showContractFields(r.marketType);
  return (
    <div
      className="border-b border-line-soft py-2.5 text-xs"
      data-testid={`learning-${r.marketType}-${r.symbol}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono font-semibold text-fg-1">{r.symbol}</span>
        <Pill>{assetClassLabel(r.assetClass)}</Pill>
        <Pill>{marketTypeLabel(r.marketType)}</Pill>
        <Pill>{positionSideLabel(r.positionSide)}</Pill>
        <span className="font-mono text-fg-4">{r.tradingMode}</span>
      </div>
      <div className="mt-1 text-fg-3">
        开仓 {r.regimeAtOpen ?? "—"} · 平仓 {r.regimeAtClose ?? "—"} · 盈亏 {r.pnl ?? "—"} · 退出 {r.exitReason ?? "—"} · 版本 {r.parameterVersionId ?? "—"}
      </div>
      <div className="mt-0.5 text-fg-3">
        {r.reasoningMissing ? "决策理由缺失" : (r.reasoningText ?? "—")}
      </div>
      {futures && (
        <div className="mt-0.5 font-mono text-fg-4" data-testid="funding-fee">
          资金费用 {r.fundingFeePnl ?? "—"}
          {r.pnlIncludesFunding ? " · 盈亏口径含资金费用" : ""}
        </div>
      )}
    </div>
  );
}

export default function Lab() {
  const queryClient = useQueryClient();
  const { can } = usePermission();
  const canSubmit = can("lab.submit_candidate");
  const canApprove = can("lab.approve_promote");
  const { data: candidates = [] } = useLabCandidates();
  const { data: history = [] } = useLabHistory();
  const { data: records = [] } = useLabLearningRecords();
  const versionsQuery = useLabVersions();
  const activeQuery = useLabActiveVersions();
  const evolutionQuery = useLabEvolutionStatus();
  const { data: backtests = [] } = useLabBacktests();
  const versions = versionsQuery.data ?? [];
  const active = activeQuery.data;
  const evolution = evolutionQuery.data;
  const [confirm, setConfirm] = useState<
    | { kind: "promote" | "terminate"; c: LabCandidate }
    | { kind: "rollback" }
    | { kind: "pause" | "resume" }
    | null
  >(null);
  const [busy, setBusy] = useState(false);
  const [canarySymbols, setCanarySymbols] = useState("BTCUSDT");
  const [rollbackSlot, setRollbackSlot] = useState<LabSlot | "">("");
  const [rollbackReason, setRollbackReason] = useState("");
  const [evolutionReason, setEvolutionReason] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);

  const parsedSymbols = useMemo(() => parseSymbolList(canarySymbols), [canarySymbols]);
  const promoteNeedsScope = confirm?.kind === "promote" && confirm.c.stage === "SHADOW";
  const rollbackReady = rollbackSlot === "live" || rollbackSlot === "canary";

  const reload = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: qk.labCandidates });
    void queryClient.invalidateQueries({ queryKey: qk.labHistory });
    void queryClient.invalidateQueries({ queryKey: qk.labLearningRecords });
    void queryClient.invalidateQueries({ queryKey: qk.labVersions });
    void queryClient.invalidateQueries({ queryKey: qk.labActiveVersions });
    void queryClient.invalidateQueries({ queryKey: qk.labEvolution });
    void queryClient.invalidateQueries({ queryKey: qk.labBacktests });
  }, [queryClient]);

  const start = async (c: LabCandidate) => {
    setActionError(null);
    try {
      await labApi.start(c.id);
      reload();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "开始影子运行失败");
    }
  };

  const validate = async (c: LabCandidate) => {
    setActionError(null);
    try {
      await labApi.historyValidate(c.id);
      reload();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "历史验证失败");
    }
  };

  const runConfirmed = async () => {
    if (!confirm) return;
    setBusy(true);
    setActionError(null);
    try {
      if (confirm.kind === "promote") {
        if (confirm.c.stage === "SHADOW") {
          await labApi.promote(confirm.c.id, { symbols: parsedSymbols });
        } else {
          await labApi.promote(confirm.c.id);
        }
      } else if (confirm.kind === "terminate") {
        await labApi.terminate(confirm.c.id);
      } else if (confirm.kind === "rollback") {
        if (rollbackSlot !== "live" && rollbackSlot !== "canary") return;
        await labApi.rollback({ reason: rollbackReason, slot: rollbackSlot });
      } else if (confirm.kind === "pause") {
        await labApi.pauseEvolution(evolutionReason || "manual_pause");
      } else if (confirm.kind === "resume") {
        await labApi.resumeEvolution(evolutionReason || "manual_resume");
      }
      setConfirm(null);
      setRollbackSlot("");
      setRollbackReason("");
      setEvolutionReason("");
      reload();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <PageShell title="策略实验室" sub="STRATEGY LAB">
      <div className="mx-auto flex max-w-[1100px] flex-col gap-5">
        {actionError && (
          <div role="alert" className="rounded-md border border-rose bg-rose-soft px-3 py-2 text-xs text-rose">
            {actionError}
          </div>
        )}

        <Card title="自进化状态">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="text-xs leading-relaxed text-fg-3">
              {evolutionQuery.isLoading ? (
                <div className="text-fg-4">加载中…</div>
              ) : (
              <>
              <div className="mb-1 flex items-center gap-2">
                <Pill tone={evolution?.state === "paused" ? "amber" : "mint"}>
                  {evolution?.state === "paused" ? "已暂停" : "运行中"}
                </Pill>
                <span className="font-mono text-fg-4">{evolution?.tradingMode ?? "—"}</span>
              </div>
              <div>最近周期 {evolution?.lastCycleAt ?? "—"} · 结果 {evolution?.lastCycleResult ?? "—"}</div>
              {evolution?.state === "paused" && (
                <div>
                  暂停于 {evolution.pausedAt ?? "—"} · {evolution.pausedBy ?? "—"} · {evolution.pauseReason ?? "—"}
                </div>
              )}
              <div className="mt-1 text-fg-4">{EVOLUTION_VS_HALT_COPY}</div>
              </>
              )}
            </div>
            {canApprove && !evolutionQuery.isLoading && (
              <div className="flex gap-2">
                {evolution?.state === "paused" ? (
                  <button
                    onClick={() => setConfirm({ kind: "resume" })}
                    className="cursor-pointer rounded-sm border border-mint bg-mint-soft px-3.5 py-2 text-xs font-semibold text-mint"
                  >
                    恢复自进化
                  </button>
                ) : (
                  <button
                    onClick={() => setConfirm({ kind: "pause" })}
                    className="cursor-pointer rounded-sm border border-amber bg-amber-soft px-3.5 py-2 text-xs font-semibold text-amber"
                  >
                    暂停自进化
                  </button>
                )}
              </div>
            )}
          </div>
        </Card>

        <div className="grid gap-5 min-[1000px]:grid-cols-2">
          <Card title="当前上线版本">
            <VersionSummary
              version={active?.live ?? null}
              empty="当前没有上线版本，决策使用内置默认参数"
              loading={activeQuery.isLoading}
            />
          </Card>
          <Card title="当前灰度版本">
            <VersionSummary
              version={active?.canary ?? null}
              empty="当前没有灰度版本"
              loading={activeQuery.isLoading}
            />
            {canApprove && (
              <button
                onClick={() => setConfirm({ kind: "rollback" })}
                className="mt-3 cursor-pointer rounded-sm border border-rose bg-transparent px-3.5 py-2 text-xs font-semibold text-rose"
              >
                回滚参数版本
              </button>
            )}
          </Card>
        </div>

        <Card>
          <div className="flex items-start gap-3.5">
            <div className="flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-[9px] bg-violet-soft">
              <FlaskConical size={17} className="text-violet" />
            </div>
            <div className="flex-1">
              <div className="mb-1 text-sm font-bold text-fg-1">受控进化 · Shadow Mode</div>
              <div className="text-xs leading-relaxed text-fg-3">
                人工或自动生成的候选先做历史验证，再以
                <b className="text-violet">影子模式</b>
                并行运行。证据达标后须人工批准进入
                <b className="text-amber">灰度</b>
                ，灰度只作用于名单内标的，最终再人工批准
                <b className="text-mint">上线</b>
                。变差时按槽回滚。
              </div>
              <div className="mt-3 flex max-w-[640px] items-center">
                {(
                  [
                    ["提案", "var(--ap-fg-3)"],
                    ["历史验证", "var(--ap-fg-2)"],
                    ["SHADOW 14d", "var(--ap-violet)"],
                    ["CANARY 灰度", "var(--ap-amber)"],
                    ["人工批准", "var(--ap-fg-2)"],
                    ["LIVE", "var(--ap-mint)"],
                  ] as const
                ).map(([l, c], i, arr) => (
                  <div key={l} className="contents">
                    <div
                      className="whitespace-nowrap rounded-pill border px-3 py-[5px] font-mono text-[10.5px] font-semibold"
                      style={{ borderColor: c, color: c }}
                    >
                      {l}
                    </div>
                    {i < arr.length - 1 && <div className="h-[1.5px] min-w-3 flex-1 bg-line" />}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </Card>

        <div className="grid items-start gap-5 min-[1000px]:grid-cols-2">
          {candidates.map((c) => (
            <CandidateCard
              key={c.id}
              c={c}
              canSubmit={canSubmit}
              canApprove={canApprove}
              onStart={start}
              onValidate={validate}
              onPromote={(x) => setConfirm({ kind: "promote", c: x })}
              onTerminate={(x) => setConfirm({ kind: "terminate", c: x })}
            />
          ))}

          <Card title="进化历史">
            {history.map((h, i) => (
              <div
                key={h.ts + h.title}
                className={`flex gap-3 py-2.5 ${i < history.length - 1 ? "border-b border-line-soft" : ""}`}
              >
                <div
                  className={`flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-full ${
                    h.kind === "promote" ? "bg-mint-soft" : h.kind === "rollback" ? "bg-rose-soft" : "bg-bg-3"
                  }`}
                >
                  {h.kind === "promote" ? (
                    <ArrowUp size={12} strokeWidth={2.2} className="text-mint" />
                  ) : h.kind === "rollback" ? (
                    <ArrowDown size={12} strokeWidth={2.2} className="text-rose" />
                  ) : (
                    <Pause size={12} strokeWidth={2.2} className="text-fg-4" />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-fg-1">{h.title}</span>
                    <Pill tone={h.kind === "promote" ? "mint" : h.kind === "rollback" ? "rose" : "default"}>
                      {h.kind === "promote"
                        ? "上线"
                        : h.kind === "rollback"
                          ? "回滚"
                          : h.kind === "pause"
                            ? "暂停"
                            : h.kind === "resume"
                              ? "恢复"
                              : "记录"}
                    </Pill>
                  </div>
                  <div className="mt-0.5 font-mono text-xs text-fg-4">
                    {h.ts}
                    {h.note ? ` · ${h.note}` : ""}
                  </div>
                </div>
              </div>
            ))}
          </Card>
        </div>

        <Card title="回放历史">
          <div className="mb-2 text-xs text-fg-4">{PROMPT_REPLAY_NOTE}</div>
          {backtests.length === 0 ? (
            <div className="text-xs text-fg-4">暂无回放记录</div>
          ) : (
            backtests.map((run) => (
              <div key={String(run.id)} className="border-b border-line-soft py-2 font-mono text-[11px] text-fg-3" data-testid={`backtest-${run.id}`}>
                #{String(run.id)} · {run.passed ? "通过" : "未通过"} · evaluation_scope={evaluationScopeLabel(run.evaluation_scope)}
                {run.failure_reason ? ` · ${String(run.failure_reason)}` : ""}
              </div>
            ))
          )}
        </Card>

        <Card title="学习记录">
          {records.map((r) => (
            <LearningRow key={r.id} r={r} />
          ))}
        </Card>

        <Card title="参数版本">
          {versionsQuery.isLoading ? (
            <div className="text-xs text-fg-4">加载中…</div>
          ) : (
          <div className="flex flex-col gap-3">
            {versions.map((v) => (
              <div key={v.versionId} className="rounded-sm border border-line-soft px-3 py-2" data-testid={`version-${v.versionId}`}>
                <VersionSummary version={v} empty="" />
                <div className="mt-1 font-mono text-[11px] text-fg-4">
                  {v.changeType} · {versionCurrencyLabel(v)}
                  {v.rolledBackAt ? ` · 已回滚 ${v.rolledBackAt}` : ""}
                </div>
              </div>
            ))}
          </div>
          )}
        </Card>
      </div>

      <ConfirmDialog
        open={confirm !== null}
        onClose={() => setConfirm(null)}
        onConfirm={runConfirmed}
        busy={busy}
        confirmDisabled={
          (promoteNeedsScope && parsedSymbols.length === 0) ||
          (confirm?.kind === "rollback" && (!rollbackReady || rollbackReason.trim().length === 0))
        }
        title={
          confirm?.kind === "promote"
            ? confirm.c.stage === "CANARY"
              ? "申请上线 · 人工批准"
              : "申请灰度上线 · 人工批准"
            : confirm?.kind === "terminate"
              ? "终止候选 · 归档"
              : confirm?.kind === "rollback"
                ? "回滚参数版本"
                : confirm?.kind === "pause"
                  ? "暂停自进化"
                  : "恢复自进化"
        }
        confirmLabel={
          confirm?.kind === "promote"
            ? confirm.c.stage === "CANARY"
              ? "批准上线"
              : "批准进入灰度"
            : confirm?.kind === "terminate"
              ? "确认终止"
              : confirm?.kind === "rollback"
                ? "确认回滚"
                : "确认"
        }
        body={
          confirm &&
          (confirm.kind === "promote" ? (
            <>
              候选 <b className="text-fg-1">{confirm.c.title}</b>{" "}
              {confirm.c.stage === "CANARY" ? (
                <>
                  将进入 <b className="text-mint">LIVE</b>。服务端会再次校验灰度证据。
                  {confirm.c.evidenceJson && (
                    <div className="mt-2 font-mono text-xs">灰度证据 {JSON.stringify(confirm.c.evidenceJson)}</div>
                  )}
                </>
              ) : (
                <>
                  将进入 <b className="text-amber">CANARY 灰度</b>。
                  <div className="mt-2 text-xs text-fg-3">{CANARY_SCOPE_COPY}</div>
                  <label className="mt-2 block text-xs text-fg-3">
                    灰度标的 symbols
                    <input
                      value={canarySymbols}
                      onChange={(e) => setCanarySymbols(e.target.value)}
                      className="mt-1 w-full rounded-sm border border-line bg-bg-4 px-3 py-2 font-mono text-sm text-fg-1"
                      placeholder="BTCUSDT,ETHUSDT"
                    />
                  </label>
                </>
              )}
            </>
          ) : confirm.kind === "terminate" ? (
            <>
              候选 <b className="text-fg-1">{confirm.c.title}</b> 将被终止并归档。若该候选正在生效，需先回滚参数版本。
            </>
          ) : confirm.kind === "rollback" ? (
            <>
              <div>{ROLLBACK_CONFIRM_COPY}</div>
              <div className="mt-2 text-xs text-fg-3">回滚请求必须指定槽位 live 或 canary，不会根据是否存在灰度去猜测。</div>
              <div className="mt-3 flex gap-3 text-xs">
                <label className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="rollback-slot"
                    checked={rollbackSlot === "live"}
                    onChange={() => setRollbackSlot("live")}
                  />
                  live 上线槽
                </label>
                <label className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="rollback-slot"
                    checked={rollbackSlot === "canary"}
                    onChange={() => setRollbackSlot("canary")}
                  />
                  canary 灰度槽
                </label>
              </div>
              <label className="mt-2 block text-xs text-fg-3">
                原因
                <input
                  value={rollbackReason}
                  onChange={(e) => setRollbackReason(e.target.value)}
                  className="mt-1 w-full rounded-sm border border-line bg-bg-4 px-3 py-2 text-sm text-fg-1"
                />
              </label>
            </>
          ) : (
            <>
              <div>{EVOLUTION_VS_HALT_COPY}</div>
              <label className="mt-2 block text-xs text-fg-3">
                原因
                <input
                  value={evolutionReason}
                  onChange={(e) => setEvolutionReason(e.target.value)}
                  className="mt-1 w-full rounded-sm border border-line bg-bg-4 px-3 py-2 text-sm text-fg-1"
                />
              </label>
            </>
          ))
        }
      />
    </PageShell>
  );
}
