/** 风控阈值展示：兼容后端小数（0.03）与 mock 百分数（3）。 */

export function toPctPoints(value: number): number {
  return Math.abs(value) <= 1 ? value * 100 : value;
}

export function formatLimitPct(value: number, digits = 2): string {
  return `${toPctPoints(value).toFixed(digits)}%`;
}

/** 日亏：mock 用百分数点（-0.48），真实后端 daily_pnl_pct 为小数（-0.0048）。 */
export function toDayLossPoints(value: number): number {
  return Math.abs(value) <= 0.2 ? value * 100 : value;
}

export function formatDayLossPct(value: number, digits = 2): string {
  const pts = toDayLossPoints(value);
  return `${pts >= 0 ? "+" : ""}${pts.toFixed(digits)}%`;
}
