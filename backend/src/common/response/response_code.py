"""统一错误码枚举。

段位约定：
- "0"          成功
- "400xxx"     客户端错误（参数 / 认证 / 找不到 / 限流 / 冲突）
- "500xxx"     服务端错误（系统 / 服务层 / DB / Redis）
- "600xxx"     alpha-pilot 业务专属错误码
"""
from __future__ import annotations

from enum import Enum


class ErrorCode(Enum):
    SUCCESS = ("0", "成功")

    # 客户端错误 4xxxxx
    PARAM_ERROR = ("400001", "参数错误")
    VALIDATION_ERROR = ("400002", "参数校验失败")
    AUTH_ERROR = ("400003", "认证失败")
    FORBIDDEN = ("400004", "权限不足")
    NOT_FOUND = ("400005", "资源不存在")
    RATE_LIMIT = ("400006", "请求过于频繁")
    CONFLICT = ("400009", "资源冲突")

    # 服务端错误 5xxxxx
    SYS_ERROR = ("500001", "系统错误")
    SERVICE_ERROR = ("500002", "服务层错误")
    DB_ERROR = ("500003", "数据库错误")
    REDIS_ERROR = ("500006", "Redis 错误")

    # alpha-pilot 业务专属 6xxxxx
    KILL_SWITCH_PAUSED = ("600001", "系统紧急停机中")
    RISK_REJECTED = ("600002", "风控校验未通过")
    IDEMPOTENCY_CONFLICT = ("600003", "幂等键冲突")
    INSUFFICIENT_BALANCE = ("600004", "账户余额不足")
    EXCHANGE_API_ERROR = ("600005", "交易所接口异常")
    LLM_RESPONSE_INVALID = ("600006", "LLM 响应格式异常")
    OUT_OF_SCOPE = ("600010", "不在第一阶段交易范围")
    SYMBOL_META_MISSING = ("600011", "标的类别/市场类型缺失或未启用")
    SPOT_SHORT_FORBIDDEN = ("600012", "现货禁止做空")
    LEVERAGE_CAP_EXCEEDED = ("600013", "杠杆超过系统或交易所上限")
    MARGIN_MODE_FORBIDDEN = ("600014", "保证金模式不允许")
    EXCHANGE_FILTER_FAILED = ("600015", "交易规则校验失败")
    SYMBOL_NOT_TRADABLE = ("600016", "标的停牌/拆股/下架禁开仓")
    STOP_LOSS_VS_LIQUIDATION = ("600017", "止损相对强平价不合法")
    ORDER_NOT_CANCELLABLE = ("600018", "订单不可撤销")
    HARD_LIMIT_CONFIRM_REQUIRED = ("600019", "硬风控修改缺少确认")
    DELIVERY_NOT_ENABLED = ("600020", "交割能力未启用")
    RECONCILIATION_BLOCKED = ("600021", "持仓对账存在未解除严重差异，禁开新仓")
    UNREALIZED_PNL_BREAKER = ("600022", "未实现盈亏触发硬风控熔断")
    PROTECTIVE_SL_UNPROTECTED = ("600023", "保护性止损单缺失或挂单失败，禁开新仓")
    ONBOARDING_CONFIRM_REQUIRED = ("600024", "首次启动确认缺少显式确认口令")

    @property
    def code(self) -> str:
        return self.value[0]

    @property
    def msg(self) -> str:
        return self.value[1]
