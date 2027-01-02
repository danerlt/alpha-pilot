import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Card, Pill } from "@/components/ui/atoms";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { reconciliationApi } from "@/api/services";
import { qk } from "@/api/queryClient";
import { useReconciliationRuns } from "@/api/queries";
import { usePermission } from "@/auth/permissions";
import { bizErrorMessage } from "@/lib/bizErrors";
import type { ReconciliationItem } from "@/api/types";

const DRAFT_KEY = "ap.reconcile.ack.draft";

export function ReconciliationPanel() {
  const qc = useQueryClient();
  const { can } = usePermission();
  const canRun = can("system.exchange_config");
  const { data: runs = [] } = useReconciliationRuns();
  const latest = runs[0];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ackOpen, setAckOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [detailId, setDetailId] = useState<number | null>(null);
  const [items, setItems] = useState<ReconciliationItem[]>([]);
  const abortRef = useRef<AbortController | null>(null);

  const resetAck = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setReason("");
    setError(null);
    setBusy(false);
    setAckOpen(false);
    sessionStorage.removeItem(DRAFT_KEY);
  };

  useEffect(() => {
    resetAck();
    setItems([]);
    if (detailId == null) return;
    const ac = new AbortController();
    abortRef.current = ac;
    reconciliationApi
      .detail(detailId)
      .then((d) => {
        if (!ac.signal.aborted) setItems(d.items);
      })
      .catch(() => {
        if (!ac.signal.aborted) setItems([]);
      });
    return () => ac.abort();
    // runId 切换时重置抽屉状态
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailId, latest?.tradingMode]);

  const runNow = async () => {
    setBusy(true);
    setError(null);
    try {
      await reconciliationApi.trigger(false);
      await qc.invalidateQueries({ queryKey: qk.reconciliationRuns });
    } catch (e) {
      setError(bizErrorMessage(e, "对账失败"));
    } finally {
      setBusy(false);
    }
  };

  const ack = async () => {
    if (!latest) return;
    setBusy(true);
    try {
      await reconciliationApi.acknowledge(latest.id, "CONFIRM RECONCILIATION RESOLVED", reason);
      resetAck();
      await qc.invalidateQueries({ queryKey: qk.reconciliationRuns });
    } catch (e) {
      setError(bizErrorMessage(e, "确认恢复失败"));
      setBusy(false);
    }
  };

  return (
    <Card title="持仓与挂单对账">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <span className="text-fg-3">最近时间</span>
        <span className="font-mono text-fg-1">{latest?.startedAt ?? "—"}</span>
        <Pill tone={latest?.severity === "CRITICAL" ? "rose" : latest?.severity === "WARNING" ? "amber" : "mint"}>
          {latest?.severity ?? "NONE"}
        </Pill>
        <span className="font-mono text-fg-2">差异 {latest?.discrepancyCount ?? 0}</span>
        {canRun && (
          <Button disabled={busy} onClick={() => void runNow()}>
            立即对账
          </Button>
        )}
        {latest && (
          <button className="text-mint" onClick={() => setDetailId(latest.id)}>
            查看明细
          </button>
        )}
        {canRun && latest?.severity === "CRITICAL" && !latest.resolved && (
          <Button disabled={busy} onClick={() => setAckOpen(true)}>
            人工确认恢复
          </Button>
        )}
      </div>
      {error && <div className="mt-2 text-xs text-rose">{error}</div>}
      {items.length > 0 && (
        <div className="mt-3 flex flex-col gap-1 text-xs text-fg-2">
          {items.map((i) => (
            <div key={i.id} className="font-mono">
              {i.severity} · {i.discrepancyType} · {i.symbol} · {i.detail}
            </div>
          ))}
        </div>
      )}
      <ConfirmDialog
        open={ackOpen}
        onClose={resetAck}
        onConfirm={() => void ack()}
        title="确认解除对账阻断"
        body={
          <div className="flex flex-col gap-2">
            <div>请输入确认口令 CONFIRM RECONCILIATION RESOLVED，并填写原因。</div>
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="解除原因（4-500 字）"
              className="rounded-sm border border-line bg-bg-3 px-2 py-1.5 text-xs"
            />
          </div>
        }
        requireText="CONFIRM RECONCILIATION RESOLVED"
        busy={busy}
      />
    </Card>
  );
}
