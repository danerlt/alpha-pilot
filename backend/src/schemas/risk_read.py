"""risk 域响应模型 (webapp 架构 B1)。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class RiskEventRead(BaseModel):
    id: int
    event_type: str
    symbol: str | None = None
    description: str
    resolved: bool
    triggered_at: str
    resolved_at: str | None = None


class RiskStateOut(BaseModel):
    state: Literal["OK", "WARN", "HALTED"]
    day_loss_pct: float
    positions_pct: float
    regime: str | None = None
    unrealized_loss_pct: float = 0.0
    equity_drawdown_pct: float = 0.0
    reconciliation_blocked: bool = False
    unprotected_positions_count: int = 0


class RiskLimitsOut(BaseModel):
    """硬风控阈值只读视图 (联调缺口#7); 值为 runtime 覆盖后的生效值。"""

    max_position_size_pct: float
    max_daily_loss_pct: float
    max_consecutive_losses: int
    max_single_risk_pct: float
    min_rr_ratio: float | None = None
    sl_atr_min_mult: float | None = None
    sl_atr_max_mult: float | None = None
    max_leverage_crypto: float | None = None
    max_leverage_stock_token: float | None = None
    default_leverage_crypto: float | None = None
    default_leverage_stock_token: float | None = None
    margin_mode_default: str | None = None
    max_futures_margin_pct: float | None = None
    max_futures_gross_exposure_pct: float | None = None
    funding_rate_open_block: float | None = None
    max_futures_isolated_unrealized_loss_pct: float | None = None
    max_spot_unrealized_loss_pct: float | None = None
    max_total_unrealized_loss_pct: float | None = None
    max_total_equity_drawdown_pct: float | None = None


class RiskLimitsUpdate(BaseModel):
    confirmation: str | None = None
    changes: dict
    reason: str | None = None
