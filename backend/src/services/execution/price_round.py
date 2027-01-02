"""保守方向精度舍入。"""
from __future__ import annotations

import math
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def ceil_to_tick(price: float, tick_size: float) -> float:
    tick = _dec(tick_size if tick_size > 0 else 1e-8)
    q = (_dec(price) / tick).to_integral_value(rounding=ROUND_CEILING) * tick
    return float(q)


def floor_to_tick(price: float, tick_size: float) -> float:
    tick = _dec(tick_size if tick_size > 0 else 1e-8)
    q = (_dec(price) / tick).to_integral_value(rounding=ROUND_FLOOR) * tick
    return float(q)


def floor_to_step(quantity: float, step_size: float) -> float:
    step = _dec(step_size if step_size > 0 else 1e-8)
    q = (_dec(quantity) / step).to_integral_value(rounding=ROUND_FLOOR) * step
    return float(q)


def is_finite_positive(value: float | None) -> bool:
    if value is None:
        return False
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(f) and f > 0
