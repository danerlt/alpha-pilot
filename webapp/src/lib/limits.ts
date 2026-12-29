/** 风控阈值展示：接口值为小数（0.03 = 3%）。用户输入一律按百分数解释。 */

export function toPctPoints(value: number): number {
  return value * 100;
}

/** 用户输入的百分数 → 契约小数。输入 1 表示 1% → 0.01；输入 0.5 表示 0.5% → 0.005。 */
export function parsePctInput(input: string): number | null {
  const trimmed = input.trim().replace(/%$/, "");
  if (!trimmed) return null;
  const numeric = Number(trimmed);
  if (!Number.isFinite(numeric)) return null;
  return numeric / 100;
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
