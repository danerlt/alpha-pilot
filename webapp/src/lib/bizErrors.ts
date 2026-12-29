/** 业务失败（HTTP 200 + success:false）按业务码给出中文原因，避免静默吞掉。 */
import { ApiError } from "@/api/client";

const CODE_MESSAGES: Record<string, string> = {
  "400001": "参数错误",
  "400002": "参数校验失败",
  "400003": "认证失败",
  "400004": "权限不足",
  "400005": "资源不存在",
  "400006": "请求过于频繁",
  "400009": "资源冲突",
  "600001": "系统紧急停机中",
  "600002": "风控校验未通过",
  "600003": "幂等键冲突",
  "600004": "账户余额不足",
  "600005": "交易所接口异常",
  "600010": "不在第一阶段交易范围",
  "600011": "标的类别或市场类型缺失或未启用",
  "600012": "现货禁止做空",
  "600013": "杠杆超过系统或交易所上限",
  "600014": "保证金模式不允许",
  "600015": "交易规则校验失败",
  "600016": "标的停牌、拆股或下架，禁止开仓",
  "600017": "止损相对强平价不合法",
  "600018": "订单不可撤销",
  "600019": "硬风控修改缺少确认",
  "600020": "交割能力未启用",
};

export function bizErrorMessage(err: unknown, fallback = "请求失败"): string {
  if (err instanceof ApiError) {
    if (err.message) return err.message;
    const mapped = err.code ? CODE_MESSAGES[err.code] : undefined;
    return mapped ?? fallback;
  }
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

/** 撤单失败：优先后端 message；没有 message 时再按 600018 / 400005 区分。 */
export function cancelErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.message) return err.message;
    if (err.code === "400005") return "订单不存在，无法撤销";
    if (err.code === "600018") return "订单不可撤销";
  }
  return bizErrorMessage(err, "撤单失败");
}
