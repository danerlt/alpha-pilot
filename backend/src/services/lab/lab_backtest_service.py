"""实验室回放编排：正式门禁与只读试跑共用确定性引擎，但只有前者改 history_status。"""
from __future__ import annotations

import logging
import subprocess
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.models.lab_backtest_run import LabBacktestRun
from src.models.lab_candidate import LabCandidate
from src.models.trading_agent import TradingAgent, TradingAgentVersion
from src.services.agent.trading_agent_spec import (
    ALLOWED_SYMBOLS,
    ALLOWED_TIMEFRAMES,
    snapshot_learnable_params,
)
from src.services.lab.candle_replay import (
    EVALUATION_SCOPE_PARAMS,
    EVALUATION_SCOPE_PROMPT,
    count_btc_eth_candles,
    default_scope_for_candidate,
    normalize_market_type,
    run_portfolio_replay,
)
from src.services.lab.evolution_config import get_thresholds
from src.services.lab.historical_validator import HistoricalValidator
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.proposal_params import PROPOSAL_PARAM_KEYS, validate_proposal_params
from src.services.lab.whitelist import merge_params, validate_candidate_params

logger = logging.getLogger(__name__)


def _code_commit_sha() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, timeout=2)
        return out.decode("utf-8").strip()
    except Exception:
        return "unknown"


def baseline_learnable_params(session: Session, trading_mode: str) -> dict[str, Any]:
    live = ParameterVersionService(session).current_live(trading_mode)
    return snapshot_learnable_params(live_version=live)


def _evaluation_scope_for(*, agent_version_id: int | None) -> str:
    if agent_version_id is not None:
        return EVALUATION_SCOPE_PROMPT
    return EVALUATION_SCOPE_PARAMS


def _validation_error(message: str, reason_code: str, extra: dict[str, Any] | None = None) -> None:
    details = {"reason_code": reason_code}
    if extra:
        details.update(extra)
    raise ServiceException(message, error_code=ErrorCode.VALIDATION_ERROR, details=details)


def validate_readonly_request(
    *, symbols: list[str] | None, market_types: list[str] | None, timeframe: str | None, params: dict[str, Any] | None,
) -> tuple[list[str] | None, list[str] | None, str | None, dict[str, Any] | None]:
    """校验只读试跑的外部输入。非法值一律 VALIDATION_ERROR，避免落到 500。"""
    clean_symbols = None
    clean_markets = None
    clean_tf = None
    clean_params = None
    if timeframe is not None:
        clean_tf = str(timeframe).strip()
        if clean_tf not in ALLOWED_TIMEFRAMES:
            _validation_error("timeframe 不在允许集合内", "invalid_timeframe", {"timeframe": timeframe})
    if symbols is not None:
        if not isinstance(symbols, list) or not symbols:
            _validation_error("symbols 必须是非空数组", "invalid_symbols")
        clean_symbols = [str(item).upper() for item in symbols]
        bad = [item for item in clean_symbols if item not in ALLOWED_SYMBOLS]
        if bad:
            _validation_error(f"本步只允许 BTCUSDT、ETHUSDT: {', '.join(bad)}", "invalid_symbols", {"symbols": bad})
    if market_types is not None:
        if not isinstance(market_types, list) or not market_types:
            _validation_error("market_types 必须是非空数组", "invalid_market_types")
        clean_markets = [normalize_market_type(item) for item in market_types]
        bad_markets = [item for item in clean_markets if item not in {"SPOT", "FUTURES"}]
        if bad_markets:
            _validation_error(f"market_types 只允许 SPOT、FUTURES: {', '.join(bad_markets)}", "invalid_market_types", {"market_types": bad_markets})
    if params is not None:
        if not isinstance(params, dict):
            _validation_error("params 必须是对象", "invalid_params")
        clean_params = validate_candidate_params(params)
        proposal_subset = {key: clean_params[key] for key in clean_params if key in PROPOSAL_PARAM_KEYS}
        if proposal_subset:
            validate_proposal_params(proposal_subset)
    return clean_symbols, clean_markets, clean_tf, clean_params


class LabBacktestService:
    def __init__(self, session: Session):
        self._session = session

    def _not_found(self) -> None:
        raise ServiceException("回放记录不存在", error_code=ErrorCode.NOT_FOUND)

    def persist_run(
        self, *, trading_mode: str, user_id: int, owner_user_id: int | None, result: dict[str, Any],
        candidate_id: int | None, agent_version_id: int | None, symbols: list[str], market_types: list[str],
        timeframe: str, params: dict[str, Any], baseline_params: dict[str, Any], thresholds: dict[str, Any],
    ) -> LabBacktestRun:
        row = LabBacktestRun(
            account_id=1,
            trading_mode=trading_mode,
            owner_user_id=owner_user_id if owner_user_id is not None else user_id,
            candidate_id=candidate_id,
            agent_version_id=agent_version_id,
            symbols_json=symbols,
            market_types_json=market_types,
            timeframe=timeframe,
            params_snapshot_json=params,
            baseline_params_json=baseline_params,
            thresholds_snapshot_json=thresholds,
            is_window_json=result.get("is_window"),
            oos_window_json=result.get("oos_window"),
            is_metrics_json=result.get("is_metrics"),
            oos_metrics_json=result.get("oos_metrics"),
            baseline_oos_metrics_json=result.get("baseline_oos_metrics"),
            per_slice_results_json=result.get("per_slice_results"),
            passed=bool(result.get("passed")),
            failure_reason=None if result.get("passed") else (result.get("reason") or "replay_failed"),
            evaluation_scope=result.get("evaluation_scope") or EVALUATION_SCOPE_PROMPT,
            survivorship_note=result.get("survivorship_note"),
            evidence_limitations_json=result.get("evidence_limitations"),
            candles_fingerprint=result.get("candles_fingerprint"),
            code_commit_sha=_code_commit_sha(),
            created_by=user_id,
        )
        self._session.add(row)
        self._session.flush()
        result["backtest_run_id"] = row.id
        return row

    def run_readonly(
        self, *, trading_mode: str, user_id: int, symbols: list[str] | None = None,
        market_types: list[str] | None = None, timeframe: str | None = None,
        params: dict[str, Any] | None = None, candidate_id: int | None = None,
        agent_version_id: int | None = None, as_of: datetime | None = None,
    ) -> dict[str, Any]:
        symbols, market_types, timeframe, params = validate_readonly_request(
            symbols=symbols, market_types=market_types, timeframe=timeframe, params=params,
        )
        thresholds = get_thresholds(self._session, trading_mode)
        owner_user_id = user_id
        scope_symbols, scope_markets, scope_tf = default_scope_for_candidate(None)
        eval_params = dict(params or {})
        candidate = None
        if candidate_id is not None:
            candidate = self._session.get(LabCandidate, candidate_id)
            if candidate is None or candidate.trading_mode != trading_mode:
                raise ServiceException("候选不存在", error_code=ErrorCode.NOT_FOUND)
            eval_params = merge_params(baseline_learnable_params(self._session, trading_mode), candidate.params_json)
            if candidate.agent_version_id is not None:
                if agent_version_id is not None and int(agent_version_id) != int(candidate.agent_version_id):
                    _validation_error("candidate_id 与 agent_version_id 不一致", "candidate_version_mismatch")
                agent_version_id = int(candidate.agent_version_id)
            elif agent_version_id is not None:
                _validation_error("candidate_id 与 agent_version_id 不一致", "candidate_version_mismatch")
        if agent_version_id is not None:
            version = self._session.get(TradingAgentVersion, agent_version_id)
            if version is None or version.trading_mode != trading_mode:
                self._not_found()
            agent = self._session.get(TradingAgent, version.agent_id)
            if agent is None or agent.trading_mode != trading_mode or agent.created_by != user_id:
                self._not_found()
            owner_user_id = int(agent.created_by or user_id)
            scope_symbols = [str(item).upper() for item in (version.symbols or [])]
            scope_markets = [normalize_market_type(item) for item in (version.market_types or [])]
            scope_tf = version.timeframe
        if symbols:
            scope_symbols = symbols
        if market_types:
            scope_markets = market_types
        if timeframe:
            scope_tf = timeframe
        baseline = baseline_learnable_params(self._session, trading_mode)
        if not eval_params:
            eval_params = dict(baseline)
        result = run_portfolio_replay(
            self._session, trading_mode=trading_mode, symbols=scope_symbols, market_types=scope_markets,
            timeframe=scope_tf, params=eval_params, baseline_params=baseline, thresholds=thresholds,
            as_of=as_of, evaluation_scope=_evaluation_scope_for(agent_version_id=agent_version_id),
        )
        row = self.persist_run(
            trading_mode=trading_mode, user_id=user_id, owner_user_id=owner_user_id, result=result,
            candidate_id=candidate_id, agent_version_id=agent_version_id, symbols=scope_symbols,
            market_types=scope_markets, timeframe=scope_tf, params=eval_params,
            baseline_params=baseline, thresholds=thresholds,
        )
        self._session.commit()
        logger.info("readonly candle replay persisted run_id=%s user_id=%s candidate_id=%s", row.id, user_id, candidate_id)
        payload = self.to_read(row, detail=True)
        payload.update({
            "validation_mode": result.get("validation_mode"),
            "oos_validated": result.get("oos_validated"),
            "evaluation_scope_note": result.get("evaluation_scope_note"),
            "reason": result.get("reason"),
            "failure_reasons": result.get("failure_reasons"),
            "backtest_run_id": row.id,
            "oos_net_return_pct": result.get("oos_net_return_pct"),
            "oos_max_drawdown_pct": result.get("oos_max_drawdown_pct"),
            "per_slice_results": result.get("per_slice_results"),
        })
        return payload

    def validate_candidate(self, candidate: LabCandidate, *, user_id: int, as_of: datetime | None = None) -> dict[str, Any]:
        trading_mode = candidate.trading_mode
        candle_total = count_btc_eth_candles(self._session, trading_mode=trading_mode)
        if candidate.agent_version_id is None and candle_total == 0:
            result = HistoricalValidator(self._session).validate(candidate)
            result = dict(result)
            result["validation_mode"] = "trade_legacy"
            result["oos_validated"] = False
            result["evaluation_scope"] = EVALUATION_SCOPE_PARAMS
            candidate.history_result = result
            self._session.flush()
            return result

        thresholds = get_thresholds(self._session, trading_mode)
        baseline = baseline_learnable_params(self._session, trading_mode)
        params = merge_params(baseline, candidate.params_json)
        symbols, markets, timeframe = default_scope_for_candidate(candidate.sample_scope_json)
        owner_user_id = user_id
        if candidate.agent_version_id is not None:
            version = self._session.get(TradingAgentVersion, candidate.agent_version_id)
            if version is None or version.trading_mode != trading_mode:
                reason = "insufficient_candle_samples" if candle_total == 0 else "agent_version_missing"
                return self._fail_candidate(candidate, reason)
            agent = self._session.get(TradingAgent, version.agent_id)
            if agent is not None:
                owner_user_id = int(agent.created_by or user_id)
            symbols = [str(item).upper() for item in (version.symbols or symbols)]
            markets = [normalize_market_type(item) for item in (version.market_types or markets)]
            timeframe = version.timeframe or timeframe
        if candle_total == 0 and candidate.agent_version_id is not None:
            result = {
                "passed": False,
                "reason": "insufficient_candle_samples",
                "validation_mode": "candle_replay",
                "oos_validated": True,
                "evaluation_scope": EVALUATION_SCOPE_PROMPT,
                "evaluation_scope_note": "确定性回放仅验证标的/市场/周期与可学习参数，提示词/思路变更的真实效果须由影子运行验证",
            }
            self.persist_run(
                trading_mode=trading_mode, user_id=user_id, owner_user_id=owner_user_id, result=result,
                candidate_id=candidate.id, agent_version_id=candidate.agent_version_id,
                symbols=symbols, market_types=markets, timeframe=timeframe, params=params,
                baseline_params=baseline, thresholds=thresholds,
            )
            return self._write_candidate(candidate, result)

        result = run_portfolio_replay(
            self._session, trading_mode=trading_mode, symbols=symbols, market_types=markets,
            timeframe=timeframe, params=params, baseline_params=baseline, thresholds=thresholds,
            as_of=as_of, evaluation_scope=_evaluation_scope_for(agent_version_id=candidate.agent_version_id),
        )
        self.persist_run(
            trading_mode=trading_mode, user_id=user_id, owner_user_id=owner_user_id, result=result,
            candidate_id=candidate.id, agent_version_id=candidate.agent_version_id,
            symbols=symbols, market_types=markets, timeframe=timeframe, params=params,
            baseline_params=baseline, thresholds=thresholds,
        )
        return self._write_candidate(candidate, result)

    def _fail_candidate(self, candidate: LabCandidate, reason: str) -> dict[str, Any]:
        result = {
            "passed": False, "reason": reason, "validation_mode": "candle_replay",
            "oos_validated": True, "evaluation_scope": EVALUATION_SCOPE_PROMPT,
        }
        return self._write_candidate(candidate, result)

    def _write_candidate(self, candidate: LabCandidate, result: dict[str, Any]) -> dict[str, Any]:
        candidate.history_status = "passed" if result.get("passed") else "failed"
        candidate.history_result = result
        candidate.history_checked_at = datetime.now(tz=timezone.utc)
        self._session.flush()
        return result

    def list_runs(self, *, trading_mode: str, user_id: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = list(
            self._session.execute(
                select(LabBacktestRun)
                .where(LabBacktestRun.trading_mode == trading_mode)
                .where(
                    or_(
                        LabBacktestRun.agent_version_id.is_(None),
                        LabBacktestRun.owner_user_id == user_id,
                    )
                )
                .order_by(LabBacktestRun.id.desc())
                .limit(limit)
            )
            .scalars()
        )
        return [self.to_read(row) for row in rows]

    def get_run(self, *, run_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        row = self._session.get(LabBacktestRun, run_id)
        if row is None or row.trading_mode != trading_mode:
            self._not_found()
        if row.agent_version_id is not None and row.owner_user_id != user_id:
            self._not_found()
        return self.to_read(row, detail=True)

    def to_read(self, row: LabBacktestRun, *, detail: bool = False) -> dict[str, Any]:
        payload = {
            "id": row.id,
            "trading_mode": row.trading_mode,
            "owner_user_id": row.owner_user_id,
            "candidate_id": row.candidate_id,
            "agent_version_id": row.agent_version_id,
            "symbols": list(row.symbols_json or []),
            "market_types": list(row.market_types_json or []),
            "timeframe": row.timeframe,
            "passed": row.passed,
            "failure_reason": row.failure_reason,
            "evaluation_scope": row.evaluation_scope,
            "candles_fingerprint": row.candles_fingerprint,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        if detail:
            payload.update({
                "params_snapshot": row.params_snapshot_json,
                "baseline_params": row.baseline_params_json,
                "thresholds_snapshot": row.thresholds_snapshot_json,
                "is_window": row.is_window_json,
                "oos_window": row.oos_window_json,
                "is_metrics": row.is_metrics_json,
                "oos_metrics": row.oos_metrics_json,
                "baseline_oos_metrics": row.baseline_oos_metrics_json,
                "per_slice_results": row.per_slice_results_json,
                "survivorship_note": row.survivorship_note,
                "evidence_limitations": row.evidence_limitations_json,
                "code_commit_sha": row.code_commit_sha,
            })
        return payload
