/** 市场类型 / 标的类别 / 杠杆上限 —— 与方案 v0.3 契约及 2026-12-29 开工确认对齐。 */

export type MarketType = "SPOT" | "USDM_PERP" | "USDM_DELIVERY";
export type AssetClass = "CRYPTO" | "US_STOCK_TOKEN" | "HK_STOCK_TOKEN";
export type PositionSide = "LONG" | "SHORT";
export type OrderIntent = "OPEN_LONG" | "CLOSE_LONG" | "OPEN_SHORT" | "CLOSE_SHORT" | "REDUCE";
export type MarginMode = "ISOLATED" | "CROSS";
export type CloseState = "pending_close" | null;
export type CloseReason = "SUSPENSION" | "SPLIT" | "DELIST" | null;

export const MARKET_TYPES: MarketType[] = ["SPOT", "USDM_PERP", "USDM_DELIVERY"];

export function asMarketType(v: string | null | undefined): MarketType {
  return MARKET_TYPES.includes(v as MarketType) ? (v as MarketType) : "SPOT";
}

export function asAssetClass(v: string | null | undefined): AssetClass | null {
  if (v === "CRYPTO" || v === "US_STOCK_TOKEN" || v === "HK_STOCK_TOKEN") return v;
  return null;
}

export function asPositionSide(v: string | null | undefined): PositionSide {
  return v === "SHORT" ? "SHORT" : "LONG";
}

export function isFutures(marketType: MarketType): boolean {
  return marketType !== "SPOT";
}

export function marketTypeLabel(marketType: MarketType): string {
  if (marketType === "USDM_PERP") return "永续";
  if (marketType === "USDM_DELIVERY") return "交割";
  return "现货";
}

export function assetClassLabel(assetClass: AssetClass | null | undefined): string {
  if (assetClass === "US_STOCK_TOKEN") return "美股代币";
  if (assetClass === "HK_STOCK_TOKEN") return "港股代币";
  if (assetClass === "CRYPTO") return "加密货币";
  return "未标注";
}

/** 加密货币合约上限 5x / 默认 3x；美股、港股代币合约上限 3x / 默认 2x。 */
export function leverageCap(assetClass: AssetClass | null | undefined): number {
  return assetClass === "US_STOCK_TOKEN" || assetClass === "HK_STOCK_TOKEN" ? 3 : 5;
}

export function defaultLeverage(assetClass: AssetClass | null | undefined): number {
  return assetClass === "US_STOCK_TOKEN" || assetClass === "HK_STOCK_TOKEN" ? 2 : 3;
}

export function clampLeverage(value: number, assetClass: AssetClass | null | undefined): number {
  const cap = leverageCap(assetClass);
  if (!Number.isFinite(value) || value < 1) return 1;
  return Math.min(cap, Math.floor(value));
}

export function symbolKey(symbol: string, marketType: MarketType): string {
  return `${symbol}::${marketType}`;
}

/**
 * 下单方向。后端 REDUCE 判断：
 * - intent=REDUCE 且 side=BUY → 查找空头
 * - intent=REDUCE 且 side=SELL → 查找多头
 * 因此持有多头减仓发 SELL，持有空头减仓发 BUY。
 */
export function orderSideForIntent(
  intent: OrderIntent,
  holdingSide: PositionSide | null | undefined,
): "BUY" | "SELL" {
  if (intent === "REDUCE") return holdingSide === "SHORT" ? "BUY" : "SELL";
  if (intent === "OPEN_LONG" || intent === "CLOSE_SHORT") return "BUY";
  return "SELL";
}

export function effectiveOrderIntent(intent: OrderIntent, reduceOnly: boolean): OrderIntent {
  return reduceOnly ? "REDUCE" : intent;
}

/** 对冲拦截只针对开仓。Reduce-Only / 平仓不受默认 OPEN_LONG 影响。 */
export function isHedgeOpenBlocked(
  intent: OrderIntent,
  holdingSide: PositionSide | null | undefined,
  futures: boolean,
  reduceOnly: boolean,
): boolean {
  if (!futures || reduceOnly) return false;
  const effective = effectiveOrderIntent(intent, reduceOnly);
  return (
    (effective === "OPEN_SHORT" && holdingSide === "LONG") ||
    (effective === "OPEN_LONG" && holdingSide === "SHORT")
  );
}
