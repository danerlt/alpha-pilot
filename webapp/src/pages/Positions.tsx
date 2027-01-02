/**
 * 持仓与订单（handoff/02 P5）—— 4 磁贴 + 持仓表（编辑 SL/TP 走守卫预检、平仓二次确认）
 * + 订单簿表 + 空态。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Layers } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { PageShell } from "@/components/shell/PageShell";
import { Card, Dot, Pill, Stat } from "@/components/ui/atoms";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { PositionsTable } from "@/components/positions/PositionsTable";
import { ReconciliationPanel } from "@/components/positions/ReconciliationPanel";
import { useOrders, usePositions } from "@/api/queries";
import { usePermission } from "@/auth/permissions";
import { qk } from "@/api/queryClient";
import { ordersApi, positionsApi } from "@/api/services";
import type { Order, Position, PrecheckResult } from "@/api/types";
import { fmt, fmtSigned } from "@/lib/format";
import { guardDisplay } from "@/lib/guardLabels";
import { bizErrorMessage, cancelErrorMessage } from "@/lib/bizErrors";

export default function Positions() {
  const queryClient = useQueryClient();
  const { can } = usePermission();
  const canTrade = can("trade.manual_order");
  const { data: positions = [] } = usePositions();
  const { data: orders = [] } = useOrders();
  const [editing, setEditing] = useState<Position | null>(null);
  const [closing, setClosing] = useState<Position | null>(null);
  const [cancelling, setCancelling] = useState<Order | null>(null);
  const [busy, setBusy] = useState(false);
  const [sl, setSl] = useState("");
  const [tp, setTp] = useState("");
  const [precheck, setPrecheck] = useState<PrecheckResult | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNote, setActionNote] = useState<string | null>(null);

  const reload = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: qk.positions });
    void queryClient.invalidateQueries({ queryKey: qk.orders });
  }, [queryClient]);

  // 编辑 SL/TP：打开时预填 + 守卫预检
  useEffect(() => {
    if (!editing) {
      setPrecheck(null);
      return;
    }
    setSl(String(editing.sl));
    setTp(String(editing.tp));
  }, [editing]);

  useEffect(() => {
    if (!editing) return;
    const t = setTimeout(() => {
      ordersApi
        .precheck({
          symbol: editing.symbol,
          marketType: editing.marketType,
          side: editing.side === "SHORT" ? "BUY" : "SELL",
          intent: editing.side === "SHORT" ? "CLOSE_SHORT" : "CLOSE_LONG",
          type: "STOP",
          qty: editing.qty,
          sl: parseFloat(sl) || undefined,
          tp: parseFloat(tp) || undefined,
          leverage: editing.leverage ?? undefined,
          marginMode: editing.marginMode ?? undefined,
          reduceOnly: true,
        })
        .then(setPrecheck)
        .catch(() => setPrecheck(null));
    }, 300);
    return () => clearTimeout(t);
  }, [editing, sl, tp]);

  const totalPnl = useMemo(
    () => positions.reduce((s, p) => s + p.pnl, 0),
    [positions],
  );
  const working = orders.filter((o) => o.status === "WORKING" || o.status === "PARTIAL");

  const saveSltp = async () => {
    if (!editing) return;
    setBusy(true);
    setActionError(null);
    try {
      await positionsApi.updateSltp(editing.id, parseFloat(sl), parseFloat(tp));
      setEditing(null);
      reload();
    } catch (e) {
      setActionError(bizErrorMessage(e, "保存止损失败"));
    } finally {
      setBusy(false);
    }
  };

  const doClose = async () => {
    if (!closing) return;
    setBusy(true);
    setActionError(null);
    try {
      await positionsApi.close(closing.id);
      setClosing(null);
      reload();
    } catch (e) {
      setActionError(bizErrorMessage(e, "平仓失败"));
    } finally {
      setBusy(false);
    }
  };

  const doCancel = async () => {
    if (!cancelling) return;
    setBusy(true);
    setActionError(null);
    setActionNote(null);
    try {
      const res = await ordersApi.cancel(cancelling.id);
      setCancelling(null);
      if (res.message) setActionNote(res.message);
      reload();
    } catch (e) {
      setActionError(cancelErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <PageShell title="持仓与订单" sub="POSITIONS">
      <div className="flex flex-col gap-5">
        {/* 磁贴 ×4 */}
        <div className="grid grid-cols-2 gap-3 min-[900px]:grid-cols-4">
          <Card dense>
            <Stat label="总持仓" value={positions.length} sub={`占比 ${positions.reduce((s, p) => s + p.marginPct, 0).toFixed(1)}%`} />
          </Card>
          <Card dense>
            <Stat
              label="多头 / 空头"
              value={`${positions.filter((p) => p.side === "LONG").length} / ${positions.filter((p) => p.side === "SHORT").length}`}
              sub={positions.map((p) => p.symbol.replace("USDT", "")).join(" · ") || "—"}
            />
          </Card>
          <Card dense>
            <Stat
              label="浮盈总计"
              value={fmtSigned(totalPnl)}
              tone={totalPnl >= 0 ? "pos" : "neg"}
            />
          </Card>
          <Card dense>
            <Stat
              label="活跃挂单"
              value={working.length}
              sub={`SL×${working.filter((o) => o.type === "STOP").length} · TP×${working.filter((o) => o.type === "TAKE_PROFIT").length}`}
            />
          </Card>
        </div>

        {actionError && (
          <div className="rounded-sm border border-rose/30 bg-rose-soft px-3 py-2 text-xs text-rose">{actionError}</div>
        )}
        {actionNote && (
          <div className="rounded-sm border border-amber/30 bg-amber-soft px-3 py-2 text-xs text-amber">{actionNote}</div>
        )}

        <ReconciliationPanel />

        {/* 持仓表 */}
        <Card title="持仓">
          {positions.length > 0 ? (
            <PositionsTable
              positions={positions}
              detail
              onEdit={canTrade ? (p) => setEditing(p) : undefined}
              onClose={canTrade ? (p) => setClosing(p) : undefined}
              onSyncSl={
                canTrade
                  ? (p) => {
                      void positionsApi.syncStopLoss(p.id).then(reload);
                    }
                  : undefined
              }
            />
          ) : (
            <div className="flex flex-col items-center justify-center gap-2.5 px-6 py-12 text-center">
              <div className="flex h-12 w-12 items-center justify-center rounded-md bg-bg-3">
                <Layers size={22} className="text-fg-4" />
              </div>
              <div className="text-sm font-semibold text-fg-2">暂无持仓</div>
              <div className="max-w-[280px] text-xs text-fg-4">
                AI 正在等待入场信号，符合策略条件时将自动开仓
              </div>
            </div>
          )}
        </Card>

        {/* 订单簿 */}
        <Card title="订单簿">
          <div className="-mx-[18px] -my-4 overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-line">
                  {["时间", "交易对", "市场", "方向", "类型", "数量", "已成交", "价格", "状态", "操作"].map((h) => (
                    <th
                      key={h}
                      className="px-3 py-2.5 text-left text-micro font-medium uppercase tracking-[.06em] text-fg-3"
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.id} className="border-b border-line-soft">
                    <td className="px-3 py-2.5 font-mono text-fg-3">{o.ts}</td>
                    <td className="px-3 py-2.5 font-mono font-semibold text-fg-1">{o.symbol}</td>
                    <td className="px-3 py-2.5 font-mono text-fg-3">{o.marketType === "SPOT" ? "现货" : "永续"}</td>
                    <td className="px-3 py-2.5">
                      <Pill tone={o.side === "BUY" ? "mint" : "rose"}>{o.side}</Pill>
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-fg-2">{o.type}</td>
                    <td className="px-3 py-2.5 font-mono text-fg-1">{o.qty}</td>
                    <td className="px-3 py-2.5 font-mono text-fg-1">{o.filledQuantity}</td>
                    <td className="px-3 py-2.5 font-mono text-fg-1">{fmt(o.price)}</td>
                    <td className="px-3 py-2.5">
                      <Pill
                        tone={
                          o.status === "FILLED"
                            ? "mint"
                            : o.status === "WORKING" || o.status === "PARTIAL"
                              ? "cyan"
                              : o.status === "FAILED"
                                ? "rose"
                                : "default"
                        }
                      >
                        {o.status === "PARTIAL" ? "PARTIALLY_FILLED" : o.status}
                      </Pill>
                    </td>
                    <td className="px-3 py-2.5">
                      {canTrade && (o.status === "WORKING" || o.status === "PARTIAL") ? (
                        <button
                          onClick={() => {
                            setActionError(null);
                            setCancelling(o);
                          }}
                          className="cursor-pointer rounded-xs border border-rose bg-rose-soft px-2.5 py-1 text-xs text-rose"
                        >
                          撤单
                        </button>
                      ) : (
                        <span className="font-mono text-micro text-fg-4">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      {/* 编辑 SL/TP */}
      <Modal
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing ? `编辑止损止盈 · ${editing.symbol}` : ""}
      >
        {editing && (
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <div className="mb-1 text-micro tracking-[.05em] text-fg-3">止损 SL</div>
                <input
                  value={sl}
                  onChange={(e) => setSl(e.target.value)}
                  className="w-full rounded-sm border border-line bg-bg-4 px-3 py-2 font-mono text-sm text-rose outline-none focus:border-rose"
                />
              </div>
              <div>
                <div className="mb-1 text-micro tracking-[.05em] text-fg-3">止盈 TP</div>
                <input
                  value={tp}
                  onChange={(e) => setTp(e.target.value)}
                  className="w-full rounded-sm border border-line bg-bg-4 px-3 py-2 font-mono text-sm text-mint outline-none focus:border-mint"
                />
              </div>
            </div>
            <div className="font-mono text-xs text-fg-4">
              入场 {fmt(editing.entry)} · 标记 {fmt(editing.mark)}
            </div>
            {/* 守卫预检 */}
            <div className="flex flex-col gap-1">
              {(precheck?.items ?? []).map((c) => {
                const g = guardDisplay(c);
                const dotColor =
                  g.tone === "pass"
                    ? "var(--ap-mint)"
                    : g.tone === "skip"
                      ? "var(--ap-amber)"
                      : "var(--ap-rose)";
                const textColor =
                  g.tone === "pass"
                    ? "var(--ap-fg-2)"
                    : g.tone === "skip"
                      ? "var(--ap-amber)"
                      : "var(--ap-rose)";
                return (
                  <div key={c.check} className="flex items-center gap-1.5 text-[10.5px]" title={g.raw}>
                    <Dot color={dotColor} />
                    <span className="flex-1 text-fg-3">{g.label}</span>
                    <span className="text-right font-mono" style={{ color: textColor }}>
                      {g.text}
                    </span>
                  </div>
                );
              })}
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setEditing(null)}>
                取消
              </Button>
              <Button
                variant="primary"
                disabled={busy || precheck?.verdict !== "PASS"}
                onClick={saveSltp}
              >
                {busy ? "保存中…" : "保存修改"}
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={cancelling !== null}
        onClose={() => setCancelling(null)}
        onConfirm={doCancel}
        busy={busy}
        title={cancelling ? `撤单确认 · ${cancelling.symbol}` : ""}
        confirmLabel="确认撤单"
        requireText="CANCEL ORDER"
        body={
          cancelling && (
            <>
              将撤销挂单 <b className="font-mono text-fg-1">{cancelling.symbol}</b> · {cancelling.type} · 数量{" "}
              <b className="font-mono">{cancelling.qty}</b>。
              {(cancelling.type === "STOP" || cancelling.type === "TAKE_PROFIT") && (
                <div className="mt-2 text-amber">撤销止损/止盈类条件单后，该持仓将失去对应保护。</div>
              )}
              {actionError && <div className="mt-2 text-rose">{actionError}</div>}
            </>
          )
        }
      />

      {/* 平仓确认 */}
      <ConfirmDialog
        open={closing !== null}
        onClose={() => setClosing(null)}
        onConfirm={doClose}
        busy={busy}
        title={closing ? `平仓确认 · ${closing.symbol}` : ""}
        confirmLabel="确认平仓"
        body={
          closing && (
            <>
              将以市价平掉 <b className="font-mono text-fg-1">{closing.qty} {closing.symbol.replace("USDT", "")}</b>
              ，当前浮盈{" "}
              <b className={`font-mono ${closing.pnl >= 0 ? "text-mint" : "text-rose"}`}>
                {fmtSigned(closing.pnl)}
              </b>
              。此操作绕过 AI 决策，直接提交交易所执行。
            </>
          )
        }
      />
    </PageShell>
  );
}
