/**
 * 策略与风控（handoff/02 P7）—— 受限策略集（启停开关）+ 硬风控表（只读 + 修改走确认）
 * + 交易对管理。
 */
import { useMemo, useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { PageShell } from "@/components/shell/PageShell";
import { Card, Dot, Pill } from "@/components/ui/atoms";
import { Switch } from "@/components/ui/form";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { CoinAvatar } from "@/components/positions/PositionsTable";
import { useHardLimits, useRiskLimits, useStrategies, useSymbolConfigs, useUnrealizedPnl } from "@/api/queries";
import { qk } from "@/api/queryClient";
import { strategyApi } from "@/api/services";
import type { RiskLimits, StrategyCard } from "@/api/types";
import { usePermission } from "@/auth/permissions";
import { formatLimitPct, parsePctInput, toPctPoints } from "@/lib/limits";
import { bizErrorMessage } from "@/lib/bizErrors";

const EDITABLE: { key: keyof RiskLimits; wire: string; label: string; kind: "pct" | "int" | "lev" | "mode" }[] = [
  { key: "maxDailyLossPct", wire: "max_daily_loss_pct", label: "日亏损熔断", kind: "pct" },
  { key: "maxPositionSizePct", wire: "max_position_size_pct", label: "单仓位上限", kind: "pct" },
  { key: "maxConsecutiveLosses", wire: "max_consecutive_losses", label: "连续亏损熔断", kind: "int" },
  { key: "maxSingleRiskPct", wire: "max_single_risk_pct", label: "单笔风险上限", kind: "pct" },
  { key: "maxLeverageCrypto", wire: "max_leverage_crypto", label: "加密货币合约杠杆上限", kind: "lev" },
  { key: "maxLeverageStockToken", wire: "max_leverage_stock_token", label: "股票代币合约杠杆上限", kind: "lev" },
  { key: "marginModeDefault", wire: "margin_mode_default", label: "默认保证金模式", kind: "mode" },
  { key: "maxFuturesMarginPct", wire: "max_futures_margin_pct", label: "单仓保证金上限", kind: "pct" },
  { key: "maxFuturesGrossExposurePct", wire: "max_futures_gross_exposure_pct", label: "合约总敞口上限", kind: "pct" },
  { key: "maxFuturesIsolatedUnrealizedLossPct", wire: "max_futures_isolated_unrealized_loss_pct", label: "合约逐仓浮亏上限", kind: "pct" },
  { key: "maxSpotUnrealizedLossPct", wire: "max_spot_unrealized_loss_pct", label: "现货浮亏上限", kind: "pct" },
  { key: "maxTotalUnrealizedLossPct", wire: "max_total_unrealized_loss_pct", label: "总未实现亏损上限", kind: "pct" },
  { key: "maxTotalEquityDrawdownPct", wire: "max_total_equity_drawdown_pct", label: "总权益回撤上限", kind: "pct" },
];

function displayLimit(kind: (typeof EDITABLE)[number]["kind"], value: unknown): string {
  if (value == null || value === "") return "—";
  if (kind === "pct") return formatLimitPct(Number(value));
  if (kind === "lev") return `${value}x`;
  if (kind === "int") return `${value} 笔`;
  return String(value);
}

export default function Risk() {
  const queryClient = useQueryClient();
  const { can } = usePermission();
  const canEditLimits = can("risk.edit_hard_limits");
  const { data: strategies = [] } = useStrategies();
  const { data: limits = [] } = useHardLimits();
  const { data: rawLimits } = useRiskLimits();
  const { data: symbols = [] } = useSymbolConfigs();
  const { data: upnl } = useUnrealizedPnl();
  const [toggling, setToggling] = useState<StrategyCard | null>(null);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [limitError, setLimitError] = useState<string | null>(null);

  const pendingChanges = useMemo(() => {
    if (!rawLimits) return [];
    return EDITABLE.flatMap((f) => {
      const nextRaw = draft[f.wire];
      if (nextRaw == null || nextRaw === "") return [];
      const beforeVal = rawLimits[f.key];
      const afterVal =
        f.kind === "mode"
          ? nextRaw
          : f.kind === "pct"
            ? parsePctInput(nextRaw)
            : Number(nextRaw);
      if (afterVal == null || (typeof afterVal === "number" && !Number.isFinite(afterVal))) return [];
      if (String(beforeVal ?? "") === String(afterVal)) return [];
      return [{
        ...f,
        before: displayLimit(f.kind, beforeVal),
        after: displayLimit(f.kind, afterVal),
        afterVal,
      }];
    });
  }, [draft, rawLimits]);

  const doToggle = async () => {
    if (!toggling) return;
    setBusy(true);
    try {
      await strategyApi.toggle(toggling.id, !toggling.enabled);
      await queryClient.invalidateQueries({ queryKey: qk.strategies });
      setToggling(null);
    } finally {
      setBusy(false);
    }
  };

  const submitLimits = async () => {
    if (pendingChanges.length === 0) return;
    setBusy(true);
    setLimitError(null);
    try {
      const changes: Record<string, number | string> = {};
      for (const c of pendingChanges) changes[c.wire] = c.afterVal;
      await strategyApi.updateRiskLimits(changes, reason || "manual_update");
      await queryClient.invalidateQueries({ queryKey: qk.hardLimits });
      await queryClient.invalidateQueries({ queryKey: qk.riskLimits });
      setDraft({});
      setReason("");
      setConfirmOpen(false);
    } catch (e) {
      setLimitError(bizErrorMessage(e, "修改硬风控失败"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <PageShell title="策略与风控" sub="RISK & STRATEGY">
      <div className="mb-5">
        <Card title="未实现盈亏硬风控">
          <div className="mb-2 text-xs text-fg-3">硬风控模板对当前账户双模式生效。</div>
          {upnl?.marketDataStale && <div className="mb-2 text-xs text-rose">行情过期或缺失，已 fail-closed 阻断新开仓。</div>}
          <div className="grid gap-2 text-xs min-[900px]:grid-cols-2">
            <div>合约最坏单仓浮亏 <span className="font-mono">{((upnl?.maxSingleFuturesLossPct ?? 0) * 100).toFixed(2)}%</span> / 阈值 {((upnl?.maxFuturesIsolatedUnrealizedLossPct ?? 0) * 100).toFixed(2)}%</div>
            <div>现货最坏单仓浮亏 <span className="font-mono">{((upnl?.maxSingleSpotLossPct ?? 0) * 100).toFixed(2)}%</span> / 阈值 {((upnl?.maxSpotUnrealizedLossPct ?? 0) * 100).toFixed(2)}%</div>
            <div>总浮亏占权益 <span className="font-mono">{((upnl?.totalUnrealizedLossPct ?? 0) * 100).toFixed(2)}%</span> / 阈值 {((upnl?.maxTotalUnrealizedLossPct ?? 0) * 100).toFixed(2)}%</div>
            <div>总权益回撤 <span className="font-mono">{((upnl?.totalEquityDrawdownPct ?? 0) * 100).toFixed(2)}%</span> / 阈值 {((upnl?.maxTotalEquityDrawdownPct ?? 0) * 100).toFixed(2)}%</div>
          </div>
        </Card>
      </div>
      <div className="grid gap-5 min-[1100px]:grid-cols-2">
        {/* 策略受限集 */}
        <Card title="策略框架 · 受限集">
          <div className="flex flex-col gap-3">
            {strategies.map((s) => (
              <div
                key={s.id}
                className={`rounded-[10px] border bg-bg-3 p-3.5 ${
                  s.enabled ? "border-mint" : "border-line-soft"
                }`}
              >
                <div className="mb-1.5 flex items-center gap-2.5">
                  <Dot color={s.enabled ? "var(--ap-mint)" : "var(--ap-fg-4)"} glow={s.enabled} />
                  <span className="text-sm font-semibold text-fg-1">{s.name}</span>
                  {s.enabled && <Pill tone="mint">ACTIVE</Pill>}
                  <div className="ml-auto">
                    <Switch on={s.enabled} onToggle={() => setToggling(s)} />
                  </div>
                </div>
                <div className="mb-2 text-xs text-fg-3">{s.desc}</div>
                <div className="flex gap-1.5">
                  {s.regimes.map((r) => (
                    <Pill key={r}>{r}</Pill>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Card>

        {/* 硬风控 */}
        <Card title="硬风控 · 不可 AI 学习">
          <div className="mb-3.5 flex items-start gap-2 rounded-sm border border-amber/20 bg-amber-soft px-3 py-2.5">
            <AlertTriangle size={14} className="mt-px shrink-0 text-amber" />
            <span className="text-xs leading-normal text-fg-2">
              硬风控阈值为系统级保护，AI 不可绕过或自我修改，所有决策必须通过守卫检查。修改需 admin 权限并记录审计日志。
            </span>
          </div>
          {limits.map((r, i) => (
            <div
              key={r.key}
              className={`flex items-center py-2.5 ${i < limits.length - 1 ? "border-b border-line-soft" : ""}`}
            >
              <div className="flex-1">
                <div className="text-sm text-fg-2">{r.label}</div>
                <div className="mt-0.5 text-micro text-fg-4">{r.desc}</div>
              </div>
              <span
                className={`mr-2 font-mono text-sm font-semibold ${
                  r.label.includes("亏损") ? "text-rose" : "text-fg-1"
                }`}
              >
                {r.value}
              </span>
              <span className="font-mono text-micro text-fg-4">{r.key}</span>
            </div>
          ))}
          {canEditLimits && rawLimits && (
            <div className="mt-4 flex flex-col gap-2 border-t border-line-soft pt-3">
              <div className="text-xs font-semibold text-fg-2">修改硬风控（需确认，不走 runtime 配置）</div>
              {EDITABLE.map((f) => (
                <label key={f.wire} className="flex items-center gap-2 text-xs text-fg-3">
                  <span className="w-[160px] shrink-0">{f.label}</span>
                  <input
                    value={draft[f.wire] ?? ""}
                    onChange={(e) => setDraft((prev) => ({ ...prev, [f.wire]: e.target.value }))}
                    placeholder={
                      f.kind === "pct" && rawLimits[f.key] != null
                        ? toPctPoints(Number(rawLimits[f.key])).toFixed(2)
                        : displayLimit(f.kind, rawLimits[f.key])
                    }
                    className="flex-1 rounded-sm border border-line bg-bg-3 px-2 py-1.5 font-mono text-xs text-fg-1 outline-none"
                  />
                  {f.kind === "pct" && <span className="w-4 font-mono text-fg-2">%</span>}
                  {f.kind === "lev" && <span className="w-4 font-mono text-fg-2">x</span>}
                </label>
              ))}
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="修改原因"
                className="rounded-sm border border-line bg-bg-3 px-2 py-1.5 text-xs text-fg-1 outline-none"
              />
              {limitError && <div className="text-xs text-rose">{limitError}</div>}
              <button
                disabled={pendingChanges.length === 0}
                onClick={() => setConfirmOpen(true)}
                className="self-start cursor-pointer rounded-sm border border-amber/40 bg-amber-soft px-3 py-1.5 text-xs font-semibold text-amber disabled:opacity-40"
              >
                提交修改
              </button>
            </div>
          )}
        </Card>

        {/* 交易对管理 */}
        <Card title="交易对" className="min-[1100px]:col-span-2">
          <div className="flex flex-wrap gap-2.5">
            {symbols.map((p) => (
              <div
                key={p.symbol}
                className={`flex min-w-[180px] items-center gap-2.5 rounded-[10px] border bg-bg-3 px-3.5 py-2.5 ${
                  p.enabled ? "border-mint" : "border-line-soft"
                }`}
              >
                <CoinAvatar symbol={p.symbol} size={28} />
                <div className="flex-1">
                  <div className="font-mono text-xs font-semibold text-fg-1">{p.symbol}</div>
                  <div className="font-mono text-micro text-fg-3">
                    仓位上限 {p.maxPositionPct}%
                  </div>
                </div>
                <Pill tone={p.enabled ? "mint" : "default"}>{p.enabled ? "ON" : "OFF"}</Pill>
              </div>
            ))}
            <button className="flex cursor-pointer items-center gap-2 rounded-[10px] border-[1.5px] border-dashed border-line bg-transparent px-3.5 py-2.5 text-xs text-fg-3 hover:text-fg-2">
              <Plus size={13} /> 添加交易对
            </button>
          </div>
        </Card>
      </div>

      <ConfirmDialog
        open={confirmOpen}
        onClose={() => {
          setConfirmOpen(false);
          setDraft({});
        }}
        onConfirm={submitLimits}
        busy={busy}
        title="确认修改硬风控阈值"
        confirmLabel="确认修改"
        requireText="UPDATE RISK LIMITS"
        body={
          <div className="flex flex-col gap-2">
            <div>取消或未确认时不会提交，阈值保持原值。</div>
            {pendingChanges.map((c) => (
              <div key={c.wire} className="flex justify-between gap-3 font-mono text-xs">
                <span className="text-fg-2">{c.label}</span>
                <span>
                  <span className="text-fg-4">{c.before}</span>
                  {" → "}
                  <span className="text-amber">{c.after}</span>
                </span>
              </div>
            ))}
            {limitError && <div className="text-rose">{limitError}</div>}
          </div>
        }
      />

      {/* 策略启停确认 */}
      <ConfirmDialog
        open={toggling !== null}
        onClose={() => setToggling(null)}
        onConfirm={doToggle}
        busy={busy}
        title={toggling ? `${toggling.enabled ? "停用" : "启用"}策略 · ${toggling.name}` : ""}
        confirmLabel={toggling?.enabled ? "确认停用" : "确认启用"}
        body={
          toggling && (
            <>
              {toggling.enabled ? (
                <>
                  停用后 AI 将不再基于 <b className="text-fg-1">{toggling.name}</b>{" "}
                  产生新决策，已有持仓的止损止盈监控不受影响。
                </>
              ) : (
                <>
                  启用后 <b className="text-fg-1">{toggling.name}</b>{" "}
                  将参与决策产生。适用 regime：
                  <span className="font-mono">{toggling.regimes.join(" / ")}</span>。
                </>
              )}
              该操作将记录审计日志。
            </>
          )
        }
      />
    </PageShell>
  );
}
