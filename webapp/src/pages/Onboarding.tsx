import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { PageShell } from "@/components/shell/PageShell";
import { Card, Pill } from "@/components/ui/atoms";
import { Button } from "@/components/ui/Button";
import { onboardingApi } from "@/api/services";
import { qk } from "@/api/queryClient";
import { useOnboardingStatus } from "@/api/queries";
import { bizErrorMessage } from "@/lib/bizErrors";

const STEPS = ["运行模式核对", "只读环境自检", "标的与硬风控核对", "安全确认"];
const DRAFT_KEY = "ap.onboarding.draft";

export default function Onboarding() {
  const qc = useQueryClient();
  const { data: status, refetch } = useOnboardingStatus();
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState("");
  const [acks, setAcks] = useState({
    ack_trading_mode_verified: false,
    ack_hard_limits_reviewed: false,
    ack_stop_loss_boundary_understood: false,
    ack_manual_recovery_required: false,
  });
  const [ackMainnet, setAckMainnet] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const mode = status?.tradingMode ?? "testnet";

  const resetDraft = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setConfirmation("");
    setError(null);
    setBusy(false);
    setAcks({
      ack_trading_mode_verified: false,
      ack_hard_limits_reviewed: false,
      ack_stop_loss_boundary_understood: false,
      ack_manual_recovery_required: false,
    });
    setAckMainnet(false);
    sessionStorage.removeItem(DRAFT_KEY);
  };

  useEffect(() => {
    resetDraft();
    setStep(0);
    void refetch();
    // trading_mode 切换时同步重置
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  useEffect(() => {
    resetDraft();
    // 切换步骤时清空口令与错误
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  const runCheck = async () => {
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    setBusy(true);
    setError(null);
    try {
      await onboardingApi.selfCheck();
      if (ac.signal.aborted) return;
      await qc.invalidateQueries({ queryKey: qk.onboardingStatus });
      await qc.invalidateQueries({ queryKey: qk.onboardingSummary });
    } catch (e) {
      if (!ac.signal.aborted) setError(bizErrorMessage(e, "自检失败"));
    } finally {
      if (!ac.signal.aborted) setBusy(false);
    }
  };

  const expected = mode === "mainnet" ? "CONFIRM ONBOARDING MAINNET" : "CONFIRM ONBOARDING TESTNET";
  const checklistOk =
    acks.ack_trading_mode_verified &&
    acks.ack_hard_limits_reviewed &&
    acks.ack_stop_loss_boundary_understood &&
    acks.ack_manual_recovery_required &&
    (mode !== "mainnet" || ackMainnet);
  const canSubmit = confirmation === expected && checklistOk;

  const submit = async () => {
    if (!canSubmit) return;
    setBusy(true);
    setError(null);
    try {
      await onboardingApi.complete({
        confirmation,
        checklist_ack: acks,
        ack_mainnet_real_funds: mode === "mainnet" ? ackMainnet : undefined,
        reason: "onboarding_complete",
      });
      sessionStorage.removeItem(DRAFT_KEY);
      await qc.invalidateQueries({ queryKey: qk.onboardingStatus });
      await qc.invalidateQueries({ queryKey: qk.onboardingSummary });
    } catch (e) {
      setError(bizErrorMessage(e, "完成向导失败"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <PageShell title="首次启动向导" sub="ONBOARDING">
      <div className="mb-4 flex gap-2">
        {STEPS.map((label, i) => (
          <button
            key={label}
            onClick={() => setStep(i)}
            className={`rounded-sm border px-3 py-1.5 text-xs ${i === step ? "border-mint text-mint" : "border-line text-fg-3"}`}
          >
            {i + 1}. {label}
          </button>
        ))}
      </div>
      {error && <div className="mb-3 text-xs text-rose">{error}</div>}
      {step === 0 && (
        <Card title="步骤 1 · 运行模式核对（只读）">
          <div className="font-mono text-sm text-fg-1">trading_mode = {mode}</div>
          <div className="mt-2 text-xs text-fg-3">账户 ID = {status?.accountId ?? 1} · 标的池 BTCUSDT / ETHUSDT</div>
          <div className="mt-3 text-xs text-fg-3">
            本步骤不提供切换模式。如需切换请前往 <Link className="text-mint" to="/settings">设置页</Link>。
          </div>
        </Card>
      )}
      {step === 1 && (
        <Card title="步骤 2 · 只读环境自检">
          <Button disabled={busy} onClick={() => void runCheck()}>
            {busy ? "自检中…" : "运行 6 项只读自检"}
          </Button>
          <div className="mt-3 flex flex-col gap-2">
            {(status?.checks ?? []).map((c) => (
              <div key={c.checkKey} className="flex items-center gap-2 text-xs">
                <Pill tone={c.level === "PASS" ? "mint" : c.level === "WARNING" ? "amber" : "rose"}>{c.level}</Pill>
                <span className="font-mono text-fg-2">{c.checkKey}</span>
                <span className="text-fg-3">{c.reason}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
      {step === 2 && (
        <Card title="步骤 3 · 标的与硬风控核对">
          <div className="text-xs text-fg-3">
            硬风控模板对当前账户双模式生效。如需调整阈值，请走风控页独立接口并输入 UPDATE RISK LIMITS。
          </div>
          <Link className="mt-3 inline-block text-xs text-mint" to="/risk">
            前往策略与风控
          </Link>
        </Card>
      )}
      {step === 3 && (
        <Card title="步骤 4 · 安全确认清单">
          {(
            [
              ["ack_trading_mode_verified", "已核对当前 trading_mode"],
              ["ack_hard_limits_reviewed", "已核对硬风控与未实现盈亏熔断红线"],
              ["ack_stop_loss_boundary_understood", "已了解合约 STOP_MARKET 与现货 STOP_LOSS_LIMIT 保护边界"],
              ["ack_manual_recovery_required", "已了解紧急熔断与 CRITICAL 对账异常仅人工恢复"],
            ] as const
          ).map(([k, label]) => (
            <label key={k} className="mb-2 flex items-center gap-2 text-xs text-fg-2">
              <input
                type="checkbox"
                checked={acks[k]}
                onChange={(e) => setAcks((prev) => ({ ...prev, [k]: e.target.checked }))}
              />
              {label}
            </label>
          ))}
          {mode === "mainnet" && (
            <label className="mb-2 flex items-center gap-2 text-xs text-rose">
              <input type="checkbox" checked={ackMainnet} onChange={(e) => setAckMainnet(e.target.checked)} />
              已确认主网真实资金风险
            </label>
          )}
          <input
            value={confirmation}
            onChange={(e) => setConfirmation(e.target.value)}
            placeholder={mode === "mainnet" ? "CONFIRM ONBOARDING MAINNET" : "CONFIRM ONBOARDING TESTNET"}
            className="mt-2 w-full rounded-sm border border-line bg-bg-3 px-2 py-1.5 font-mono text-xs"
          />
          <Button className="mt-3" disabled={busy || !canSubmit} onClick={() => void submit()}>
            提交完成确认
          </Button>
        </Card>
      )}
    </PageShell>
  );
}
