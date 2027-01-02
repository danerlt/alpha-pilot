/** 策略实验室展示规则 —— 契约 v1 / issue #14。字段名不在这里改写。 */
import type { AssetClass, HistoryStatus, LabSlot, LabStage, MarketType, PositionSide } from "@/api/types";
import { assetClassLabel, isFutures, marketTypeLabel } from "@/lib/market";

export const ROLLBACK_CONFIRM_COPY =
  "回滚只影响之后的决策，不改写已有持仓的止损止盈。";

export const CANARY_SCOPE_COPY =
  "灰度范围按标的 symbols 展示。同一标的的现货和永续一起进入灰度。";

export const EVOLUTION_VS_HALT_COPY =
  "暂停自进化不会改变急停状态；急停后仍只允许人工恢复。";

export function labSourceLabel(source: string): string {
  if (source === "manual") return "人工提交";
  if (source === "pilot_agent") return "Pilot 智能体";
  if (source.startsWith("auto")) return "自动生成";
  return source;
}

export function labStageLabel(stage: LabStage): string {
  const labels: Record<LabStage, string> = {
    QUEUED: "QUEUED 排队中",
    SHADOW: "SHADOW 影子运行",
    CANARY: "CANARY 灰度",
    LIVE: "LIVE 线上",
    RETIRED: "RETIRED 归档",
    ROLLED_BACK: "ROLLED_BACK 已回滚",
  };
  return labels[stage];
}

export function historyStatusLabel(status: HistoryStatus | null): string {
  if (status === "pending") return "待验证";
  if (status === "running") return "验证中";
  if (status === "passed") return "已通过";
  if (status === "failed") return "未通过";
  return "未返回";
}

export function positionSideLabel(side: PositionSide): string {
  return side === "SHORT" ? "空" : "多";
}

export function learningMarketLine(
  assetClass: AssetClass | null,
  marketType: MarketType,
  positionSide: PositionSide,
): string {
  return `${assetClassLabel(assetClass)} · ${marketTypeLabel(marketType)} · ${positionSideLabel(positionSide)}`;
}

/** 现货视图不展示合约字段。 */
export function showContractFields(marketType: MarketType): boolean {
  return isFutures(marketType);
}

export function versionCurrencyLabel(version: {
  slot: LabSlot;
  isCurrentLive: boolean;
  isCurrentCanary: boolean;
}): string {
  if (version.isCurrentLive) return "当前上线版本";
  if (version.isCurrentCanary) return "当前灰度版本";
  return version.slot === "canary" ? "历史灰度版本" : "历史上线版本";
}

export function isTerminalLabStage(stage: LabStage): boolean {
  return stage === "RETIRED" || stage === "ROLLED_BACK";
}

export function formatParamValue(value: unknown): string {
  if (value == null) return "—";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function parseSymbolList(raw: string): string[] {
  return raw
    .split(/[\s,，]+/)
    .map((s) => s.trim().toUpperCase())
    .filter(Boolean);
}

export function canStartShadow(historyStatus: HistoryStatus | null): boolean {
  return historyStatus === "passed";
}

export const PROMPT_REPLAY_NOTE =
  "确定性回放仅验证标的/市场/周期与可学习参数，提示词/思路变更的真实效果须由影子运行验证";

export function evaluationScopeLabel(scope: unknown): string {
  if (scope === "params_only_prompt_not_replayed") return "params_only_prompt_not_replayed";
  if (scope === "params_replay") return "params_replay";
  return scope == null ? "—" : String(scope);
}

export function fundingCostLabel(marketType: unknown, value: unknown): string {
  if (String(marketType).toUpperCase() === "SPOT" || value == null) return "不适用";
  return String(value);
}

