/**
 * 手动下单面板 —— 按 market_type 切换现货/合约字段；提交后无论预检是否通过都先出确认摘要（G-10）。
 * 守卫预检走后端 API，前端不复算。合约开仓必须带止损；现货不展示杠杆、不提供开空。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Check, Shield } from "lucide-react";
import type { AssetClass, MarketType, OrderIntent, OrderTicketPayload, Position, PrecheckResult } from "@/api/types";
import { ordersApi } from "@/api/services";
import { useApp } from "@/context/AppContext";
import { usePermission } from "@/auth/permissions";
import { fmt } from "@/lib/format";
import { guardDisplay } from "@/lib/guardLabels";
import { bizErrorMessage } from "@/lib/bizErrors";
import {
  clampLeverage,
  defaultLeverage,
  isFutures,
  leverageCap,
  marketTypeLabel,
  effectiveOrderIntent,
  isHedgeOpenBlocked,
  orderSideForIntent,
} from "@/lib/market";
import { Card, Dot, Pill } from "@/components/ui/atoms";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";

const INPUT_CLS =
  "w-full box-border rounded-sm border border-line bg-bg-3 px-2.5 py-2 font-mono text-xs text-fg-1 outline-none focus:border-line";
const LBL_CLS = "mb-1 block text-micro tracking-[.05em] text-fg-3";

type OType = "LIMIT" | "MARKET" | "STOP";

const INTENT_LABEL: Record<OrderIntent, string> = {
  OPEN_LONG: "开多",
  CLOSE_LONG: "平多",
  OPEN_SHORT: "开空",
  CLOSE_SHORT: "平空",
  REDUCE: "减仓",
};

export function OrderTicket({
  symbol,
  price,
  marketType,
  assetClass,
  position,
}: {
  symbol: string;
  price: number;
  marketType: MarketType;
  assetClass: AssetClass | null;
  position?: Position | null;
}) {
  const { risk, account } = useApp();
  const { can } = usePermission();
  const canTrade = can("trade.manual_order");
  const futures = isFutures(marketType);
  const [intent, setIntent] = useState<OrderIntent>("OPEN_LONG");
  const [type, setType] = useState<OType>("LIMIT");
  const [priceStr, setPriceStr] = useState(String(Math.round(price)));
  const [qty, setQty] = useState("0.01");
  const [pct, setPct] = useState(25);
  const [sl, setSl] = useState("");
  const [tp, setTp] = useState("");
  const [reduceOnly, setReduceOnly] = useState(false);
  const [leverage, setLeverage] = useState(defaultLeverage(assetClass));
  const [precheck, setPrecheck] = useState<PrecheckResult | null>(null);
  const [precheckError, setPrecheckError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [placeError, setPlaceError] = useState<string | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout>>();

  const cap = leverageCap(assetClass);
  const holdingSide = position?.side ?? null;

  useEffect(() => {
    setPriceStr(String(Math.round(price)));
    setSubmitted(false);
  }, [symbol, price, marketType]);

  useEffect(() => {
    setConfirmOpen(false);
    setIntent("OPEN_LONG");
    setReduceOnly(false);
    setLeverage(defaultLeverage(assetClass));
    setPlaceError(null);
  }, [symbol, marketType, assetClass]);

  const effectiveIntent = effectiveOrderIntent(intent, reduceOnly);
  const side: "BUY" | "SELL" = orderSideForIntent(effectiveIntent, holdingSide);

  const payload = useMemo<OrderTicketPayload>(
    () => ({
      symbol,
      marketType,
      side,
      intent: effectiveIntent,
      type,
      qty: parseFloat(qty) || 0,
      price: type === "MARKET" ? undefined : parseFloat(priceStr) || undefined,
      sl: parseFloat(sl) || undefined,
      tp: parseFloat(tp) || undefined,
      leverage: futures ? clampLeverage(leverage, assetClass) : undefined,
      marginMode: futures ? "ISOLATED" : undefined,
      reduceOnly: reduceOnly || intent === "REDUCE" || intent === "CLOSE_LONG" || intent === "CLOSE_SHORT",
    }),
    [symbol, marketType, side, effectiveIntent, type, qty, priceStr, sl, tp, leverage, futures, assetClass, reduceOnly],
  );

  useEffect(() => {
    clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      ordersApi
        .precheck(payload)
        .then((r) => {
          setPrecheck(r);
          setPrecheckError(null);
        })
        .catch((e) => {
          setPrecheck(null);
          setPrecheckError(bizErrorMessage(e, "预检失败"));
        });
    }, 300);
    return () => clearTimeout(debounceRef.current);
  }, [payload]);

  const effPrice = type === "MARKET" ? price : parseFloat(priceStr) || 0;
  const notional = (parseFloat(qty) || 0) * effPrice;
  const equity = account?.equity ?? 1;
  const posPct = (notional / equity) * 100;
  const rr = (() => {
    const s = parseFloat(sl);
    const t = parseFloat(tp);
    if (!effPrice || !s || !t) return null;
    const riskAmt = Math.abs(effPrice - s);
    return riskAmt > 0 ? Math.abs(t - effPrice) / riskAmt : null;
  })();

  const halted = risk?.state === "HALTED";
  const opening = effectiveIntent === "OPEN_LONG" || effectiveIntent === "OPEN_SHORT";
  const coin = symbol.replace("USDT", "");

  const items = precheck?.items ?? [];
  const physicalFails = items.filter((i) => i.category === "physical" && !i.pass);
  const breakerFails = items.filter((i) => i.category === "breaker" && !i.pass);
  const softFails = items.filter((i) => i.category === "soft" && !i.pass);
  const overridableFails = [...softFails, ...breakerFails];
  const overrideKeys = overridableFails.map((i) => i.check);
  const overrideCount = overridableFails.length;
  const hasBreakerOverride = breakerFails.length > 0;

  const qtyOk = payload.qty > 0;
  const missingSl = opening && !parseFloat(sl);
  const leverageOver = futures && leverage > cap;
  const hedgeBlocked = isHedgeOpenBlocked(intent, holdingSide, futures, reduceOnly);
  const spotShortBlocked = !futures && !reduceOnly && (intent === "OPEN_SHORT" || intent === "CLOSE_SHORT");

  const hardBlocked =
    !canTrade || physicalFails.length > 0 || missingSl || leverageOver || hedgeBlocked || spotShortBlocked;

  const canOverride = qtyOk && !hardBlocked && precheck?.verdict !== "PASS" && overrideCount > 0;

  const intents: OrderIntent[] = futures
    ? ["OPEN_LONG", "OPEN_SHORT", "CLOSE_LONG", "CLOSE_SHORT"]
    : ["OPEN_LONG", "CLOSE_LONG"];

  const submit = () => {
    if (busy || submitted || !qtyOk || !canTrade) return;
    setPlaceError(null);
    setConfirmOpen(true);
  };

  const place = async (overrideChecks: string[]) => {
    if (busy) return;
    if (hardBlocked && !canOverride) {
      setPlaceError(missingSl ? "开仓必须填写止损" : precheckError ?? "预检未通过，未提交订单");
      return;
    }
    setBusy(true);
    try {
      await ordersApi.place({ ...payload, overrideChecks });
      setSubmitted(true);
      setConfirmOpen(false);
    } catch (e) {
      setPlaceError(bizErrorMessage(e, "下单失败"));
    } finally {
      setBusy(false);
    }
  };

  const verdictText = precheckError
    ? precheckError
    : precheck
      ? precheck.verdict
      : "预检中";

  return (
    <Card
      title="手动下单"
      right={<Pill tone="amber">{marketTypeLabel(marketType)} · 人工干预</Pill>}
      className="h-fit"
    >
      <div className={`mb-2.5 grid gap-1.5 ${futures ? "grid-cols-2" : "grid-cols-2"}`}>
        {intents.map((v) => {
          const longish = v === "OPEN_LONG" || v === "CLOSE_SHORT";
          const blocked =
            (v === "OPEN_SHORT" && holdingSide === "LONG") ||
            (v === "OPEN_LONG" && holdingSide === "SHORT");
          const c = longish ? "var(--ap-mint)" : "var(--ap-rose)";
          return (
            <button
              key={v}
              disabled={blocked}
              onClick={() => {
                setIntent(v);
                setReduceOnly(v === "CLOSE_LONG" || v === "CLOSE_SHORT");
              }}
              className="cursor-pointer rounded-sm border py-[9px] text-center text-xs font-bold disabled:cursor-not-allowed disabled:opacity-40"
              style={{
                background: intent === v ? c : "var(--ap-bg-3)",
                color: intent === v ? "var(--ap-bg-0)" : "var(--ap-fg-3)",
                borderColor: intent === v ? c : "var(--ap-line)",
              }}
            >
              {INTENT_LABEL[v]}
            </button>
          );
        })}
      </div>
      {!futures && (
        <div className="mb-2.5 text-[10.5px] text-fg-4">现货只做多，卖出仅平掉已有持仓，不提供开空。</div>
      )}
      {futures && holdingSide && (
        <div className="mb-2.5 text-[10.5px] text-amber">
          当前已持有{holdingSide === "LONG" ? "多头" : "空头"}。本期不允许同一标的、同一市场同时持有多头和空头，因此不能开反向仓。
        </div>
      )}

      <div className="mb-2.5 inline-flex rounded-sm border border-line bg-bg-3 p-0.5">
        {(
          [
            ["LIMIT", "限价"],
            ["MARKET", "市价"],
            ["STOP", "止损单"],
          ] as const
        ).map(([v, l]) => (
          <button
            key={v}
            onClick={() => setType(v)}
            className={`cursor-pointer rounded-xs px-3 py-[5px] font-mono text-xs ${type === v ? "bg-bg-4 text-fg-1" : "text-fg-3"}`}
          >
            {l}
          </button>
        ))}
      </div>

      {type !== "MARKET" && (
        <div className="mb-2.5">
          <span className={LBL_CLS}>价格 (USDT)</span>
          <input value={priceStr} onChange={(e) => setPriceStr(e.target.value)} className={INPUT_CLS} />
        </div>
      )}
      <div className="mb-2.5">
        <span className={LBL_CLS}>数量 ({coin})</span>
        <input value={qty} onChange={(e) => setQty(e.target.value)} className={INPUT_CLS} />
        <div className="mt-1.5 flex gap-1">
          {[10, 25, 50, 75, 100].map((p) => (
            <button
              key={p}
              onClick={() => {
                setPct(p);
                setQty((((equity * p) / 100 / price) * 0.1).toFixed(3));
              }}
              className={`flex-1 cursor-pointer rounded-[5px] border border-line-soft py-1 text-center font-mono text-micro ${
                pct === p ? "bg-bg-4 text-fg-1" : "bg-bg-3 text-fg-4"
              }`}
            >
              {p}%
            </button>
          ))}
        </div>
      </div>

      {futures && (
        <div className="mb-2.5 grid grid-cols-2 gap-2">
          <div>
            <span className={LBL_CLS}>杠杆（上限 {cap}x）</span>
            <input
              value={String(leverage)}
              onChange={(e) => setLeverage(clampLeverage(Number(e.target.value), assetClass))}
              className={INPUT_CLS}
            />
          </div>
          <div>
            <span className={LBL_CLS}>保证金模式</span>
            <div className="rounded-sm border border-line bg-bg-3 px-2.5 py-2 font-mono text-xs text-fg-1">
              逐仓 ISOLATED
            </div>
          </div>
        </div>
      )}

      <div className="mb-2.5 grid grid-cols-2 gap-2">
        <div>
          <span className={LBL_CLS}>止损 SL</span>
          <input
            value={sl}
            onChange={(e) => setSl(e.target.value)}
            placeholder={opening ? "开仓必填" : "可选"}
            className={INPUT_CLS}
            style={{ borderColor: opening && !sl ? "rgba(255,77,109,.4)" : undefined }}
          />
        </div>
        <div>
          <span className={LBL_CLS}>止盈 TP</span>
          <input value={tp} onChange={(e) => setTp(e.target.value)} placeholder="可选" className={INPUT_CLS} />
        </div>
      </div>

      <button
        onClick={() => setReduceOnly(!reduceOnly)}
        className="mb-3 flex cursor-pointer items-center gap-2"
      >
        <span
          className="flex h-3.5 w-3.5 items-center justify-center rounded-[4px] border"
          style={{
            borderColor: reduceOnly ? "var(--ap-mint)" : "var(--ap-line)",
            background: reduceOnly ? "var(--ap-mint)" : "transparent",
          }}
        >
          {reduceOnly && <Check size={10} strokeWidth={3} style={{ color: "var(--ap-bg-0)" }} />}
        </span>
        <span className="text-xs text-fg-2">只减仓 Reduce-Only</span>
      </button>

      <div className="mb-2.5 flex flex-col gap-1 rounded-sm bg-bg-3 px-2.5 py-2 font-mono text-[10.5px]">
        <div className="flex justify-between">
          <span className="text-fg-4">名义价值</span>
          <span className="text-fg-1">${fmt(notional)}</span>
        </div>
        <div className="flex justify-between">
          <span className="text-fg-4">占用仓位</span>
          <span className={posPct > 15 ? "text-rose" : "text-fg-1"}>{posPct.toFixed(2)}%</span>
        </div>
        {futures && (
          <div className="flex justify-between">
            <span className="text-fg-4">预估保证金</span>
            <span className="text-fg-1">${fmt(notional / Math.max(leverage, 1))}</span>
          </div>
        )}
        {rr !== null && (
          <div className="flex justify-between">
            <span className="text-fg-4">盈亏比</span>
            <span className={rr >= 1.5 ? "text-mint" : "text-rose"}>1:{rr.toFixed(2)}</span>
          </div>
        )}
      </div>

      <div className="mb-3">
        <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold tracking-[.06em] text-fg-3">
          <Shield size={11} /> 守卫预检 · 人工单同样受硬风控约束
        </div>
        <div className="flex flex-col gap-[3px]">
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
          {!precheck && !precheckError && (
            <div className="font-mono text-[10.5px] text-fg-4">预检中…</div>
          )}
          {precheckError && <div className="text-[10.5px] text-rose">{precheckError}</div>}
        </div>
      </div>

      {placeError && <div className="mb-2 text-xs text-rose">{placeError}</div>}

      <button
        onClick={submit}
        disabled={!qtyOk || busy || submitted || !canTrade}
        className="w-full cursor-pointer rounded-[9px] border-none py-[11px] text-sm font-bold disabled:cursor-not-allowed"
        style={{
          background: submitted ? "var(--ap-bg-4)" : "var(--ap-mint)",
          color: submitted ? "var(--ap-mint)" : "var(--ap-bg-0)",
        }}
      >
        {submitted ? "已提交" : busy ? "提交中…" : !canTrade ? "无手动下单权限" : `提交 ${INTENT_LABEL[effectiveIntent]} ${coin}`}
      </button>

      <ConfirmDialog
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        onConfirm={() => void place(canOverride ? overrideKeys : [])}
        busy={busy}
        requireText={hasBreakerOverride && canOverride ? "OVERRIDE" : undefined}
        confirmDisabled={hardBlocked && !canOverride}
        confirmLabel={hardBlocked && !canOverride ? "预检未通过" : "确认下单"}
        title="手动下单确认"
        body={
          <div className="flex flex-col gap-2 text-sm">
            <div>方向：<b className="text-fg-1">{INTENT_LABEL[payload.intent]}</b> · {marketTypeLabel(marketType)}</div>
            <div>数量：<b className="font-mono text-fg-1">{payload.qty}</b></div>
            <div>名义金额：<b className="font-mono text-fg-1">${fmt(notional)}</b></div>
            <div>止损：<b className="font-mono text-fg-1">{payload.sl ?? "—"}</b></div>
            <div>止盈：<b className="font-mono text-fg-1">{payload.tp ?? "—"}</b></div>
            {futures && <div>杠杆 / 保证金：<b className="font-mono text-fg-1">{payload.leverage}x · ISOLATED</b></div>}
            <div>预检结论：<b className={precheck?.verdict === "PASS" ? "text-mint" : "text-rose"}>{verdictText}</b></div>
            {halted && <div className="text-amber">当前处于熔断/暂停，开仓可能被拒绝。</div>}
            {hardBlocked && !canOverride && (
              <div className="text-rose">预检未通过。确认后仍不会绕过物理风控；取消则不下单。</div>
            )}
            {canOverride && (
              <div className="text-amber">存在可覆盖项 {overrideCount} 个，确认后将携带 override_checks 提交。</div>
            )}
            {placeError && <div className="text-rose">{placeError}</div>}
          </div>
        }
      />
    </Card>
  );
}
