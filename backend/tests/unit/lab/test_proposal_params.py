"""提案参数与候选参数的极端数值、白名单与自评键拦截。"""
from __future__ import annotations

import math

import pytest

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.services.lab.proposal_params import merge_proposal_params, validate_proposal_params
from src.services.lab.whitelist import validate_candidate_params


def test_validate_proposal_params_rejects_overflow_bool_nan_inf():
    for bad in (10**400, True, False, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ServiceException) as ei:
            validate_proposal_params({"size_scale": bad})
        assert ei.value.error_code == ErrorCode.VALIDATION_ERROR
        with pytest.raises(ServiceException) as ei2:
            validate_proposal_params({"sl_mult": bad})
        assert ei2.value.error_code == ErrorCode.VALIDATION_ERROR


def test_validate_candidate_params_rejects_overflow_bool_nan_inf():
    for bad in (10**400, True, float("nan"), float("inf")):
        with pytest.raises(ServiceException) as ei:
            validate_candidate_params({"size_scale": bad})
        assert ei.value.error_code == ErrorCode.VALIDATION_ERROR
        with pytest.raises(ServiceException):
            validate_candidate_params({"indicator_params": {"ema_fast": bad}})


def test_validate_proposal_params_bounds_and_forbidden_keys():
    clean = validate_proposal_params({
        "indicator_params": {"ema_fast": 12, "ema_slow": 40},
        "strategy_weights": {"trend": 0.8, "momentum": 0.6},
        "size_scale": 0.7,
        "sl_mult": 1.2,
        "tp_mult": 2.0,
    })
    assert clean["size_scale"] == 0.7
    with pytest.raises(ServiceException):
        validate_proposal_params({"size_scale": 1.1})
    with pytest.raises(ServiceException):
        validate_proposal_params({"strategy_weights": {"trend": -0.1}})
    with pytest.raises(ServiceException):
        validate_proposal_params({"experience_summary": "x"})
    with pytest.raises(ServiceException):
        validate_proposal_params({"mode": "llm"})
    with pytest.raises(ServiceException):
        validate_proposal_params({"max_daily_loss_pct": 0.01})
    with pytest.raises(ServiceException):
        validate_proposal_params({"indicator_params": {"ema_fast": 40, "ema_slow": 20}})


def test_merge_proposal_params_nested_single_level():
    base = {"indicator_params": {"ema_fast": 20, "rsi_period": 14}, "size_scale": 0.6, "sl_mult": 1.0}
    merged = merge_proposal_params(base, {"indicator_params": {"ema_fast": 12}, "sl_mult": 1.2})
    assert merged["size_scale"] == 0.6
    assert merged["sl_mult"] == 1.2
    assert merged["indicator_params"]["ema_fast"] == 12
    assert merged["indicator_params"]["rsi_period"] == 14
    assert math.isfinite(merged["size_scale"])
