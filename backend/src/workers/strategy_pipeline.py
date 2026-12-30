"""strategy_pipeline worker — 一次完整决策循环 (spec §3.4)。

按 account_id × symbol × timeframe 串起 Part A/B/C：
  1. MarketDataService.fetch_and_store
  2. IndicatorComputer.compute
  3. FactorComputer.compute_and_store
  4. RegimeClassifier.classify_and_store
  5. (前置) KillSwitchService.should_block_new_trades —— 整账户级
  6. AccountStateService.sync_snapshot
  7. 查 open_position
  8. StrategyRouter.decide → DecisionProposal
  9. ExecutionGuard.check → GuardDecision
 10. 按 Guard 结果: PASS+OPEN_LONG → OrderExecutor.open_long;
                  PASS+CLOSE_LONG → close_long;
                  DEGRADE/REJECT → 不下单, 仅记录

代码组织 (Plan 5 codereview I3):
  run_strategy_pipeline_once 只负责装配服务 / 检查 KillSwitch / 同步账户快照 /
  逐 symbol×tf 调用 _run_one_symbol_tf; 单币种异常吃掉 + 写日志保单轮幂等.
  _run_one_symbol_tf 处理一个币种的全链路, 不再涉及循环 / 异常吞噬。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import PositionStatus
from src.core.exchange.adapter import ExchangeAdapter
from src.core.llm.client import LLMClient
from src.models.account_entity import RiskProfile
from src.models.candle import Candle
from src.models.position import Position
from src.services.events.contracts import (
    DecisionComplete,
    DecisionProposed,
    FactorsUpdated,
    IndicatorsComputed,
    RegimeClassified,
)
from src.services.events.outbox import OutboxWriter
from src.services.events.progress import DecisionProgressEmitter
from src.services.execution.account_state import AccountStateService
from src.services.execution.execution_guard import ExecutionGuard
from src.services.execution.market_data import MarketDataService
from src.services.execution.order_executor import OrderExecutor
from src.services.insight.experience.retriever import ExperienceRetriever
from src.services.insight.factors.computer import FactorComputer
from src.services.insight.indicators.computer import IndicatorComputer
from src.services.insight.regime.classifier import RegimeClassifier
from src.services.lab.decision_overlay import (
    apply_indicator_overrides,
    classify_regime_with_overlay,
    resolve_overlay,
)
from src.services.risk.kill_switch import KillSwitchService
from src.services.strategy.decision_solver import DecisionSolver
from src.services.strategy.pipeline import AITraderPipeline, PipelineInput
from src.services.strategy.prompt_composer import PromptComposer
from src.services.strategy.review_critic import ReviewCritic
from src.services.strategy.router import StrategyRouter

logger = logging.getLogger(__name__)


def _normalize_pipeline_symbol(item) -> tuple[str, str, str | None]:
    if isinstance(item, str):
        return item, "SPOT", None
    if isinstance(item, dict):
        return str(item["symbol"]), str(item.get("market_type") or "SPOT"), item.get("asset_class")
    return str(item.symbol), str(getattr(item, "market_type", None) or "SPOT"), getattr(item, "asset_class", None)


def _pipeline_key(symbol: str, market_type: str, timeframe: str) -> str:
    if market_type and market_type != "SPOT":
        return f"{symbol}:{market_type}:{timeframe}"
    return f"{symbol}:{timeframe}"


def _candles_df_for(session, *, account_id, trading_mode, symbol, timeframe, limit=210, market_type="SPOT") -> pd.DataFrame:
    """从 DB 拉最近 limit 根 K 线 → time-forward DataFrame。"""
    rows = session.execute(
        select(Candle).where(
            Candle.account_id == account_id,
            Candle.trading_mode == trading_mode,
            Candle.symbol == symbol,
            Candle.timeframe == timeframe,
            Candle.market_type == market_type,
        ).order_by(Candle.open_time.desc()).limit(limit)
    ).scalars().all()
    rows = list(reversed(rows))
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    return pd.DataFrame({
        "open_time": [c.open_time for c in rows],
        "open": [float(c.open) for c in rows],
        "high": [float(c.high) for c in rows],
        "low": [float(c.low) for c in rows],
        "close": [float(c.close) for c in rows],
        "volume": [float(c.volume) for c in rows],
    }).set_index("open_time")


@dataclass
class _PipelineDeps:
    """单次 cycle 内要共享给 _run_one_symbol_tf 的服务装配."""
    market: MarketDataService
    indicator: IndicatorComputer
    factor_computer: FactorComputer
    regime_classifier: RegimeClassifier
    router: StrategyRouter
    guard: ExecutionGuard
    executor: OrderExecutor
    adapter: ExchangeAdapter
    outbox: Optional[OutboxWriter]
    progress: Optional[DecisionProgressEmitter] = None


def _run_one_symbol_tf(
    *,
    db: Session,
    account_id: int,
    trading_mode: str,
    symbol: str,
    tf: str,
    deps: _PipelineDeps,
    market_type: str = "SPOT",
    asset_class: str | None = None,
    available_usdt: float,
    daily_pnl: float,
    daily_pnl_pct: float,
) -> dict:
    """跑一个 symbol×timeframe 的完整决策链, 返回 summary item.

    本函数只负责"业务流"; 异常吞噬 / commit / rollback 留给 caller, 让
    每个 symbol 的事务边界清晰。

    KillSwitch 二次检查 (post-Plan5 安全审计 H9): 整轮入口的检查在 cycle
    开始时已做, 但 cycle 中段 admin 按 pause 时, 后续 symbol 必须立即生效.
    每个 symbol 入口再查一次, 确保 pause 信号传播延迟 < 一个 symbol 周期.
    """
    if KillSwitchService(db).should_block_new_trades(
        account_id=account_id, trading_mode=trading_mode,
    ):
        return {"action": "SKIP", "reason": "blocked_by_kill_switch"}

    trace_id = f"pipeline:{symbol}:{tf}:{datetime.now(timezone.utc).timestamp()}"

    def _progress(stage, status, *, decision_id=None, detail=None):
        """decision.progress 埋点 (handoff 3.3); emitter 内部吞异常, 不影响主链路。"""
        if deps.progress is not None:
            deps.progress.emit(
                stage, status,
                symbol=symbol, timeframe=tf, trace_id=trace_id,
                decision_id=decision_id, detail=detail,
            )

    _progress("snapshot", "start")

    # 1. 拉 K 线
    deps.market.fetch_and_store(
        account_id=account_id, trading_mode=trading_mode,
        symbol=symbol, timeframe=tf,
        trace_id=trace_id, limit=210, market_type=market_type,
    )

    # 2. 算指标
    values, snap_id = deps.indicator.compute(
        account_id=account_id, trading_mode=trading_mode,
        symbol=symbol, timeframe=tf, limit=210, market_type=market_type,
    )
    if not values.is_valid_for_trading():
        _progress("snapshot", "fail", detail={"reason": "insufficient_indicators"})
        return {"action": "SKIP", "reason": "insufficient_indicators"}

    # 3. 算因子
    df = _candles_df_for(
        db, account_id=account_id, trading_mode=trading_mode,
        symbol=symbol, timeframe=tf, limit=210, market_type=market_type,
    )
    latest_open_time = (
        df.index[-1].to_pydatetime() if not df.empty else datetime.now(timezone.utc)
    )

    # publish indicators.computed —— 让前端/UI 实时显示"指标流水线推进"
    if deps.outbox is not None:
        deps.outbox.record(
            db, aggregate_type="indicator_snapshot", aggregate_id=snap_id,
            event=IndicatorsComputed(
                symbol=symbol, timeframe=tf,
                open_time=latest_open_time,
                indicator_snapshot_id=snap_id,
            ),
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id,
        )

    factors, factor_snap_id = deps.factor_computer.compute_and_store(
        account_id=account_id, trading_mode=trading_mode,
        symbol=symbol, timeframe=tf,
        open_time=latest_open_time,
        indicators=values, candles_df=df,
    )

    if deps.outbox is not None:
        deps.outbox.record(
            db, aggregate_type="factor_snapshot", aggregate_id=factor_snap_id,
            event=FactorsUpdated(
                symbol=symbol, timeframe=tf,
                open_time=latest_open_time,
                factor_snapshot_id=factor_snap_id,
            ),
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id,
        )

    overlay = resolve_overlay(db, trading_mode=trading_mode, symbol=symbol)
    overlay_params = overlay.get("params") or {}

    # 4. 分类 regime
    regime_result = deps.regime_classifier.classify_and_store(
        session=db,
        account_id=account_id, trading_mode=trading_mode,
        symbol=symbol, timeframe=tf,
        open_time=latest_open_time,
        factor_snapshot_id=factor_snap_id, factors=factors,
    )

    if deps.outbox is not None:
        # aggregate_id=None: RegimeClassifier 当前未暴露 regime_snapshot.id;
        # V0.1.1 RegimeSnapshot.factor_snapshot_id 列补齐后, 这里改为
        # 真实的 regime_snapshot_id (跟踪在 codereview I6/Minor 项)。
        deps.outbox.record(
            db, aggregate_type="regime_snapshot", aggregate_id=None,
            event=RegimeClassified(
                symbol=symbol, timeframe=tf,
                open_time=latest_open_time,
                regime=regime_result.regime,
                confidence=float(regime_result.confidence),
            ),
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id,
        )

    _progress("snapshot", "done", detail={
        "regime": regime_result.regime,
        "confidence": float(regime_result.confidence),
    })

    # 5. 当前价格
    try:
        ticker = deps.adapter.get_ticker(symbol, market_type=market_type)
    except TypeError:
        ticker = deps.adapter.get_ticker(symbol)
    current_price = float(ticker.price)

    # 7. 当前持仓
    open_pos = db.execute(
        select(Position).where(
            Position.account_id == account_id,
            Position.trading_mode == trading_mode,
            Position.symbol == symbol,
            Position.market_type == market_type,
            Position.status == PositionStatus.OPEN.value,
        )
    ).scalars().first()
    open_position_dict = None
    if open_pos:
        open_position_dict = {
            "quantity": float(open_pos.quantity),
            "entry_price": float(open_pos.entry_price),
            "stop_loss": float(open_pos.stop_loss),
            "take_profit": float(open_pos.take_profit) if open_pos.take_profit else None,
            "unrealized_pnl": float(open_pos.unrealized_pnl or 0),
        }

    indicators_dict = {
        "ema20": values.ema20, "ema50": values.ema50, "ema200": values.ema200,
        "rsi": values.rsi, "macd": values.macd,
        "macd_signal": values.macd_signal, "macd_hist": values.macd_hist,
        "atr": values.atr,
        "bb_upper": values.bb_upper, "bb_middle": values.bb_middle,
        "bb_lower": values.bb_lower,
        "volume_ma": values.volume_ma, "volatility": values.volatility,
    }
    indicators_dict = apply_indicator_overrides(indicators_dict, overlay_params)
    decision_regime = regime_result.regime
    if overlay_params.get("regime_thresholds"):
        decision_regime = classify_regime_with_overlay(factors, overlay_params).regime

    pipeline_input = PipelineInput(
        account_id=account_id, trading_mode=trading_mode,
        symbol=symbol, timeframe=tf,
        current_price=current_price,
        indicators=indicators_dict,
        factors=factors,
        regime=decision_regime,
        open_position=open_position_dict,
        account_snapshot={
            "available_usdt": available_usdt,
            "daily_pnl": daily_pnl,
            "daily_pnl_pct": daily_pnl_pct,
        },
        factor_snapshot_id=factor_snap_id,
        atr=values.atr or 0.0,
        market_type=market_type,
        asset_class=asset_class,
    )

    # 8. 策略路由 → AI Trader (decision_id 直接来自 Solver, 无需反查)
    _progress("reasoning", "start")
    proposal, decision_id = deps.router.decide(pipeline_input)
    _progress("reasoning", "done", decision_id=decision_id, detail={
        "action": proposal.action,
        "confidence": float(proposal.confidence),
        "is_fallback": proposal.is_fallback,
    })

    # publish decision.proposed —— Notifier / UI 实时拿决策摘要
    # 跳过场景:
    #   - decision_id is None: 没走到 Solver (e.g. prompt 模板缺失), 没 ai_decisions 行
    #   - review-fallback (post-Plan5 codereview Risk #2): proposal 是 HOLD
    #     fallback 但 decision_id 指向 Solver 的 OPEN_LONG 行, event.action="HOLD" 与
    #     ai_decisions 行 action="OPEN_LONG" 矛盾, 订阅方按 decision_id 反查会困惑.
    #     这种场景下 review fail 信号已通过 Guard 的 decision.rejected (I11) /
    #     audit_logs 暴露, 不需要额外 publish DecisionProposed.
    is_review_fallback = (
        proposal.is_fallback and proposal.parent_proposal_id is not None
    )
    if (
        deps.outbox is not None
        and decision_id is not None
        and not is_review_fallback
    ):
        deps.outbox.record(
            db, aggregate_type="ai_decision", aggregate_id=decision_id,
            event=DecisionProposed(
                decision_id=decision_id,
                symbol=symbol, timeframe=tf,
                action=proposal.action,
                confidence=float(proposal.confidence),
                source=proposal.source,
                strategy_mode=proposal.strategy_mode,
                is_fallback=proposal.is_fallback,
            ),
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id,
        )

    # 9. 执行守卫 (decision_id + trace_id 让 Guard 在 DEGRADE/REJECT 时
    # 能 publish decision.degraded / decision.rejected)
    _progress("guard", "start", decision_id=decision_id)
    guard_dec = deps.guard.check(
        proposal=proposal, trading_mode=trading_mode,
        current_price=current_price, regime=regime_result.regime,
        available_usdt=available_usdt, daily_pnl=daily_pnl,
        daily_pnl_pct=daily_pnl_pct, atr=values.atr or 0.0,
        decision_id=decision_id, trace_id=trace_id,
    )
    _progress("guard", "done", decision_id=decision_id, detail={
        "result": guard_dec.result, "reason": guard_dec.reason,
    })

    # 10. 按 guard 结果路由
    action_taken = "SKIP"
    will_execute = (
        guard_dec.result == "PASS"
        and (
            proposal.action in {"OPEN_LONG", "OPEN_SHORT"}
            or (proposal.action in {"CLOSE_LONG", "CLOSE_SHORT"} and open_pos is not None)
        )
    )
    _progress("verdict", "done", decision_id=decision_id, detail={
        "final_action": proposal.action if will_execute else "SKIP",
        "guard_result": guard_dec.result,
    })
    if will_execute:
        _progress("execute", "start", decision_id=decision_id)
        if proposal.action == "OPEN_LONG":
            deps.executor.open_long(
                proposal=proposal, decision_id=decision_id or 0,
                account_id=account_id, trading_mode=trading_mode,
                available_usdt=available_usdt,
                current_price=current_price,
            )
            action_taken = "OPEN_LONG"
        elif proposal.action == "OPEN_SHORT":
            deps.executor.open_short(
                proposal=proposal, decision_id=decision_id or 0,
                account_id=account_id, trading_mode=trading_mode,
                available_usdt=available_usdt,
                current_price=current_price,
            )
            action_taken = "OPEN_SHORT"
        else:
            deps.executor.close_position(
                position=open_pos, reason="ai_close",
                decision_id=decision_id,
                account_id=account_id, trading_mode=trading_mode,
            )
            action_taken = proposal.action
        _progress("execute", "done", decision_id=decision_id, detail={"action": action_taken})

    # decision.complete — 与业务写同事务走 outbox, caller commit 后随 shuttle 推 WS
    if deps.outbox is not None and decision_id is not None:
        deps.outbox.record(
            db, aggregate_type="ai_decision", aggregate_id=decision_id,
            event=DecisionComplete(
                decision_id=decision_id,
                symbol=symbol, timeframe=tf,
                action=action_taken,
                proposal_action=proposal.action,
                confidence=float(proposal.confidence),
                guard_result=guard_dec.result,
                guard_reason=guard_dec.reason,
                regime=regime_result.regime,
                is_fallback=proposal.is_fallback,
                entry_price=proposal.entry_price,
                stop_loss=proposal.stop_loss,
                take_profit=proposal.take_profit,
                position_size_pct=(
                    float(proposal.position_size_pct)
                    if proposal.position_size_pct is not None else None
                ),
            ),
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id,
        )

    return {
        "action": action_taken,
        "proposal_action": proposal.action,
        "guard": guard_dec.result,
        "regime": regime_result.regime,
        "is_fallback": proposal.is_fallback,
    }


def run_strategy_pipeline_once(
    *,
    db: Session,
    account_id: int,
    trading_mode: str,
    adapter: ExchangeAdapter,
    llm_client: LLMClient,
    risk_profile: RiskProfile,
    symbols: list,
    timeframes: list[str],
    outbox: Optional[OutboxWriter] = None,
    progress_emitter: Optional[DecisionProgressEmitter] = None,
) -> dict[str, dict]:
    """执行一次完整 pipeline; 返回 {symbol_tf: {action, guard, ...}}。"""
    summary: dict[str, dict] = {}

    # 服务层一次性装配, 给所有 symbol×tf 复用
    composer = PromptComposer(db)
    retriever = ExperienceRetriever(db)
    solver = DecisionSolver(db, llm_client)
    critic = ReviewCritic(db)
    ait = AITraderPipeline(
        db, composer=composer, retriever=retriever, solver=solver, critic=critic,
    )
    deps = _PipelineDeps(
        market=MarketDataService(db, adapter, outbox=outbox),
        indicator=IndicatorComputer(db),
        factor_computer=FactorComputer(db),
        regime_classifier=RegimeClassifier(),
        router=StrategyRouter(db, ai_trader=ait),
        guard=ExecutionGuard(db, risk_profile=risk_profile, outbox=outbox, adapter=adapter),
        executor=OrderExecutor(db, adapter, outbox=outbox),
        adapter=adapter,
        outbox=outbox,
        progress=progress_emitter,
    )

    # 0. 阻塞开新仓的两条腿统一查 KillSwitchService:
    #    a) 人工 pause (system_settings.kill_switch_state)
    #    b) 自动熔断 (今天未 resolved 的 CIRCUIT_BREAKER_TRIGGERED)
    if KillSwitchService(db).should_block_new_trades(
        account_id=account_id, trading_mode=trading_mode,
    ):
        logger.warning(
            "kill switch or circuit breaker active for account=%s; skipping pipeline",
            account_id,
        )
        for item in symbols:
            symbol, market_type, _asset = _normalize_pipeline_symbol(item)
            for tf in timeframes:
                summary[_pipeline_key(symbol, market_type, tf)] = {"action": "SKIP", "reason": "blocked_by_kill_switch"}
        return summary

    # 1+6. 同步账户快照 (整轮共享); outbox 注入让 account.snapshot 事件发布 (B2)
    account_svc = AccountStateService(db, adapter, outbox=outbox)
    snap = account_svc.sync_snapshot(account_id=account_id, trading_mode=trading_mode)
    available_usdt = float(snap.available_balance_usdt)
    daily_pnl = float(snap.daily_pnl)
    daily_pnl_pct = float(snap.daily_pnl_pct)

    for item in symbols:
        symbol, market_type, asset_class = _normalize_pipeline_symbol(item)
        for tf in timeframes:
            key = _pipeline_key(symbol, market_type, tf)
            try:
                summary[key] = _run_one_symbol_tf(
                    db=db,
                    account_id=account_id, trading_mode=trading_mode,
                    symbol=symbol, tf=tf,
                    deps=deps,
                    available_usdt=available_usdt,
                    daily_pnl=daily_pnl,
                    daily_pnl_pct=daily_pnl_pct,
                    market_type=market_type,
                    asset_class=asset_class,
                )
                db.commit()
            except Exception:  # noqa: BLE001
                logger.exception("pipeline cycle failed for %s", key)
                summary[key] = {"action": "ERROR"}
                db.rollback()
                if progress_emitter is not None:
                    progress_emitter.fail_current(f"pipeline_error:{key}")

    return summary
