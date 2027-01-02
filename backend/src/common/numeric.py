"""统一数值校验：显式拒绝 bool / NaN / Inf / 大整数溢出 / 越界。"""
from __future__ import annotations

import math
from decimal import Decimal

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode


def validate_finite_number(
    value,
    *,
    field: str,
    min_val: float | None = None,
    max_val: float | None = None,
    inclusive_min: bool = True,
    inclusive_max: bool = True,
    integer_only: bool = False,
) -> float:
    if isinstance(value, bool):
        raise ServiceException(f"{field} 不能为布尔值", ErrorCode.VALIDATION_ERROR)
    if not isinstance(value, (int, float, Decimal)):
        raise ServiceException(f"{field} 类型非法", ErrorCode.VALIDATION_ERROR)
    if integer_only and isinstance(value, float) and not float(value).is_integer():
        raise ServiceException(f"{field} 必须为整数", ErrorCode.VALIDATION_ERROR)
    try:
        f = float(value)
    except (OverflowError, ValueError, TypeError) as exc:
        raise ServiceException(f"{field} 数值溢出或非法", ErrorCode.VALIDATION_ERROR) from exc
    if not math.isfinite(f):
        raise ServiceException(f"{field} 不能为 NaN 或 Inf", ErrorCode.VALIDATION_ERROR)
    if min_val is not None:
        if inclusive_min and f < min_val:
            raise ServiceException(f"{field} 低于下限 {min_val}", ErrorCode.VALIDATION_ERROR)
        if not inclusive_min and f <= min_val:
            raise ServiceException(f"{field} 必须大于 {min_val}", ErrorCode.VALIDATION_ERROR)
    if max_val is not None:
        if inclusive_max and f > max_val:
            raise ServiceException(f"{field} 超过上限 {max_val}", ErrorCode.VALIDATION_ERROR)
        if not inclusive_max and f >= max_val:
            raise ServiceException(f"{field} 必须小于 {max_val}", ErrorCode.VALIDATION_ERROR)
    return f
