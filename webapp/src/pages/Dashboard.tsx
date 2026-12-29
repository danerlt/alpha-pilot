/**
 * 主控制台（handoff/02 P2）—— 左主列（AI hero / 权益 / 磁贴 / 持仓）+ 右事件流。
 * 数据全部来自 Query 缓存（实时更新由 streamBridge 直写）；
 * HALTED 场景五件套联动：横幅 / hero 被拒 / 曲线变 rose / 事件流红条 / 顶栏胶囊（Topbar 内）。
 */
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { PageShell } from "@/components/shell/PageShell";
import { Card, Pill, Stat } from "@/components/ui/atoms";
import { StreamingDecision } from "@/components/decision/StreamingDecision";
import { getVariant } from "@/components/decision/variant";
import { HaltBanner } from "@/components/risk/HaltBanner";
import { AnimatedNumber } from "@/components/charts/AnimatedNumber";
import { SparkLive } from "@/components/charts/SparkLive";
import { PositionsTable } from "@/components/positions/PositionsTable";
import { EventRow } from "@/components/events/EventRow";
import { useApp } from "@/context/AppContext";
import {
  useDecisions,
  useEquityHistory,
  useEvents,
  usePerformanceSummary,
  usePositions,
  useKillSwitch,
  useRiskLimits,
} from "@/api/queries";
import { useConnectionState } from "@/hooks/useConnectionState";
import { formatDayLossPct, formatLimitPct } from "@/lib/limits";
import { commandsApi } from "@/api/services";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { bizErrorMessage } from "@/lib/bizErrors";
import { useQueryClient } from "@tanstack/react-query";
import { qk } from "@/api/queryClient";
import type { Decision } from "@/api/types";
import { fmt, fmtPct, fmtSigned } from "@/lib/format";

const RANGES = ["1D", "1W", "1M", "3M", "ALL"] as const;

export default function Dashboard() {
  const { risk, account } = useApp();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data: limits } = useRiskLimits();
  const { data: engine } = useKillSwitch();
  const conn = useConnectionState();
  const { data: decisions = [] } = useDecisions();
  const { data: positions = [] } = usePositions();
  const { data: events = [] } = useEvents();
  const { data: equitySeries = [] } = useEquityHistory();
  const { data: perf } = usePerformanceSummary();
  const [range, setRange] = useState<(typeof RANGES)[number]>("1M");
  const [ackHalt, setAckHalt] = useState(false);
  const [resumeOpen, setResumeOpen] = useState(false);
  const [resumeBusy, setResumeBusy] = useState(false);
  const [resumeError, setResumeError] = useState<string | null>(null);
  const variant = getVariant();

  const halted = risk?.state === "HALTED";

  // 风控状态变化时重置横幅关闭态（再次 WARN/HALTED 要重新出现）
  useEffect(() => {
    setAckHalt(false);
  }, [risk?.state]);

  // HALTED 时 hero 决策显示被拒（设计稿 pages.jsx 同款处理）
  const heroDecision = useMemo<Decision | null>(() => {
    if (decisions.length === 0) return null;
    if (!halted) return decisions[0];
    return {
      ...decisions[0],
      action: "HOLD",
      guard: "REJECT",
      confidence: 0.31,
      strategy: "熔断保护",
      reason:
        "日亏损达到熔断阈值，守卫拒绝所有新开仓，仅允许平仓与风险管理操作。",
      sl: undefined,
    };
  }, [decisions, halted]);

  return (
    <PageShell title="主控制台" sub="COCKPIT">
      {risk && !ackHalt && (
        <HaltBanner
          risk={risk}
          onAck={() => setAckHalt(true)}
          onResolve={() => setResumeOpen(true)}
        />
      )}
      <div className="grid gap-5 min-[1180px]:grid-cols-[minmax(0,1fr)_360px]">
        {/* 左主列 */}
        <div className="flex min-w-0 flex-col gap-5">
          {/* AI hero */}
          {heroDecision && (
            <StreamingDecision d={heroDecision} variant={variant} paused={engine?.state === "paused"} />
          )}

          {/* 权益卡 */}
          <Card
            title="账户权益"
            right={
              <div className="flex gap-1 rounded-sm bg-bg-3 p-[3px]">
                {RANGES.map((r) => (
                  <button
                    key={r}
                    onClick={() => setRange(r)}
                    className={`cursor-pointer rounded-[5px] px-2.5 py-1 font-mono text-xs ${
                      range === r ? "bg-bg-4 text-fg-1" : "text-fg-3"
                    }`}
                  >
                    {r}
                  </button>
                ))}
              </div>
            }
          >
            <div className="mb-4 grid grid-cols-2 gap-6 min-[900px]:grid-cols-4">
              <div className="flex flex-col gap-1">
                <div className="text-[10.5px] font-medium uppercase tracking-[.08em] text-fg-3">
                  当前权益
                </div>
                <AnimatedNumber
                  value={account?.equity ?? 0}
                  prefix="$"
                  format={(v) => fmt(v)}
                  className="text-[28px] font-bold leading-[1.1] tracking-[-.02em] text-fg-1"
                />
                {account && (
                  <div className="font-mono text-[11.5px] text-fg-3">
                    {fmtSigned(account.equityChange)} 今日
                  </div>
                )}
              </div>
              {account && (
                <Stat
                  label="今日"
                  value={fmtPct(account.todayPnlPct)}
                  sub={fmtSigned(account.todayPnl)}
                  tone={account.todayPnl >= 0 ? "pos" : "neg"}
                />
              )}
              {perf && (
                <>
                  <Stat
                    label="近 7 日"
                    value={fmtSigned(perf.weekPnl)}
                    sub="已平仓口径"
                    tone={perf.weekPnl >= 0 ? "pos" : "neg"}
                  />
                  <Stat
                    label="近 30 日"
                    value={fmtSigned(perf.monthPnl)}
                    sub="已平仓口径"
                    tone={perf.monthPnl >= 0 ? "pos" : "neg"}
                  />
                </>
              )}
            </div>
            <div className="relative -mx-[18px] -mb-4">
              <SparkLive
                data={equitySeries.map((s) => s.equity)}
                h={160}
                color={halted ? "var(--ap-rose)" : "var(--ap-mint)"}
              />
            </div>
          </Card>

          {/* 指标磁贴 ×4（绩效接口，缺口#5 已收口） */}
          {perf && (
            <div className="grid grid-cols-2 gap-3 min-[900px]:grid-cols-4">
              <Card dense>
                <Stat label="今日交易" value={perf.todayTrades} sub={`胜率 ${perf.winRate.toFixed(0)}%`} />
              </Card>
              <Card dense>
                <Stat label="Sharpe" value={perf.sharpe.toFixed(2)} sub="risk-adjusted" />
              </Card>
              <Card dense>
                <Stat
                  label="最大回撤"
                  value={fmtPct(perf.maxDD)}
                  sub={limits ? `日亏熔断 −${formatLimitPct(limits.maxDailyLossPct)}` : "阈值取自风控接口"}
                  tone="neg"
                />
              </Card>
              <Card dense>
                <Stat label="平均持仓时长" value={perf.avgHold} sub="已平仓口径" />
              </Card>
            </div>
          )}

          {/* 持仓预览 */}
          <Card
            title="当前持仓"
            right={
              <button
                onClick={() => navigate("/positions")}
                className="cursor-pointer font-mono text-xs text-mint"
              >
                查看全部 →
              </button>
            }
          >
            {positions.length > 0 ? (
              <PositionsTable
                positions={positions}
                onRowClick={() => navigate("/positions")}
              />
            ) : (
              <div className="flex flex-col items-center gap-2 py-8 text-center">
                <div className="text-sm font-semibold text-fg-2">暂无持仓</div>
                <div className="text-xs text-fg-4">AI 正在等待入场信号</div>
              </div>
            )}
          </Card>
        </div>

        {/* 右列：事件流 */}
        <Card
          title="事件流 · 实时"
          right={<Pill tone={conn === "connected" ? "mint" : "amber"}>{conn === "connected" ? "LIVE" : "断线"}</Pill>}
          className="h-fit min-[1180px]:sticky min-[1180px]:top-0"
        >
          <div className="flex max-h-[780px] flex-col overflow-auto">
            {halted && (
              <div className="-mx-1 flex gap-2.5 rounded-xs border-b border-line-soft bg-rose-soft px-1.5 py-2.5">
                <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-xs bg-rose">
                  <AlertTriangle size={12} strokeWidth={2.4} style={{ color: "var(--ap-bg-0)" }} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-semibold leading-normal text-rose">
                    熔断触发 · 新开仓已暂停
                  </div>
                  <div className="mt-0.5 font-mono text-micro text-fg-4">
                    {risk ? `日损 ${formatDayLossPct(risk.dayLossPct)}` : ""}
                  </div>
                </div>
              </div>
            )}
            {events.map((e) => (
              <EventRow key={e.id} e={e} />
            ))}
          </div>
        </Card>
      </div>
      <ConfirmDialog
        open={resumeOpen}
        onClose={() => setResumeOpen(false)}
        onConfirm={async () => {
          setResumeBusy(true);
          setResumeError(null);
          try {
            await commandsApi.resume("manual_resume");
            setResumeOpen(false);
            await queryClient.invalidateQueries({ queryKey: qk.killSwitch });
            await queryClient.invalidateQueries({ queryKey: qk.risk });
          } catch (e) {
            setResumeError(bizErrorMessage(e, "恢复失败"));
          } finally {
            setResumeBusy(false);
          }
        }}
        busy={resumeBusy}
        title="人工恢复引擎"
        confirmLabel="确认恢复"
        requireText="RESUME"
        body={
          <>
            急停或熔断后只允许人工恢复，确认后才会重新开放自动交易。
            {resumeError && <div className="mt-2 text-rose">{resumeError}</div>}
          </>
        }
      />
    </PageShell>
  );
}
