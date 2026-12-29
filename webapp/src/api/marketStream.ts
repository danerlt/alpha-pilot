/**
 * 行情流 —— 盘口/逐笔（handoff P2b `/ws/market`）。
 * 协议：ws://host/ws/market?token=<jwt>&symbol=X&market_type=SPOT|USDM_PERP|USDM_DELIVERY
 * 一连接一 (symbol, market_type)；下行帧 {type, symbol, ts, data}（不走 Response 包）。
 * mock 模式：定时器抖动生成盘口 + 逐笔，并按市场类型区分价格。
 */
import { USE_MOCK } from "./client";
import { genOrderBook, genRecentTrades } from "./mock/data";
import { getWsToken } from "./tokenStore";
import type { MarketType, OrderBook, RecentTrade } from "./types";
import { resolveWsUrl } from "@/config";

export interface MarketStreamHandlers {
  onDepth?: (book: OrderBook) => void;
  onTrade?: (t: RecentTrade) => void;
}

type DepthFrame = { bids: [number, number][]; asks: [number, number][] };
type TradeFrame = { price: number; qty: number; side: "buy" | "sell"; ts?: number };

function nowHms(ms?: number): string {
  return new Date(ms ?? Date.now()).toTimeString().slice(0, 8);
}

export function buildMarketStreamQuery(
  symbol: string,
  marketType: MarketType,
  token?: string | null,
): string {
  const params = new URLSearchParams({ symbol, market_type: marketType });
  if (token) params.set("token", token);
  return params.toString();
}

/** 订阅某 symbol + market_type 的盘口/逐笔；返回取消函数（换市场 = 取消后重订） */
export function subscribeMarketStream(
  symbol: string,
  marketType: MarketType,
  handlers: MarketStreamHandlers,
): () => void {
  if (USE_MOCK) return mockSubscribe(symbol, marketType, handlers);
  return wsSubscribe(symbol, marketType, handlers);
}

function mockSubscribe(symbol: string, marketType: MarketType, h: MarketStreamHandlers): () => void {
  const base = genOrderBook(symbol, marketType);
  h.onDepth?.(base);
  genRecentTrades(symbol, marketType)
    .slice(0, 14)
    .reverse()
    .forEach((t) => h.onTrade?.(t));

  const timer = setInterval(() => {
    const jitter = (v: number) => v * (1 + (Math.random() - 0.5) * 0.02);
    h.onDepth?.({
      bids: base.bids.map((l) => ({ price: l.price, qty: jitter(l.qty) })),
      asks: base.asks.map((l) => ({ price: l.price, qty: jitter(l.qty) })),
    });
    const mid = base.asks[0]?.price ?? 100;
    h.onTrade?.({
      ts: nowHms(),
      price: jitter(mid),
      qty: Math.round(Math.random() * 900) / 1000,
      side: Math.random() > 0.5 ? "BUY" : "SELL",
    });
  }, 900);
  return () => clearInterval(timer);
}

function wsSubscribe(symbol: string, marketType: MarketType, h: MarketStreamHandlers): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let retry = 0;

  const url = () => {
    const base = resolveWsUrl().replace(/\/ws$/, "/ws/market");
    return `${base}?${buildMarketStreamQuery(symbol, marketType, getWsToken())}`;
  };

  const connect = () => {
    if (closed) return;
    try {
      ws = new WebSocket(url());
    } catch {
      scheduleReconnect();
      return;
    }
    ws.onopen = () => {
      retry = 0;
    };
    ws.onmessage = (ev) => {
      try {
        const frame = JSON.parse(ev.data as string) as {
          type: string;
          ts?: number;
          data: unknown;
        };
        if (frame.type === "market.depth") {
          const d = frame.data as DepthFrame;
          h.onDepth?.({
            bids: (d.bids ?? []).map(([price, qty]) => ({ price, qty })),
            asks: (d.asks ?? []).map(([price, qty]) => ({ price, qty })),
          });
        } else if (frame.type === "market.trades") {
          const t = frame.data as TradeFrame;
          h.onTrade?.({
            ts: nowHms(t.ts),
            price: t.price,
            qty: t.qty,
            side: t.side === "buy" ? "BUY" : "SELL",
          });
        }
      } catch {
        // 忽略非 JSON 帧
      }
    };
    ws.onclose = () => scheduleReconnect();
    ws.onerror = () => ws?.close();
  };

  const scheduleReconnect = () => {
    if (closed) return;
    const delay = Math.min(15_000, 1000 * 2 ** retry++);
    setTimeout(connect, delay);
  };

  connect();
  return () => {
    closed = true;
    ws?.close();
    ws = null;
  };
}
