"""资金费记账 — 写入 funding_payments, 计入当日盈亏。"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import PositionStatus
from src.core.exchange.adapter import ExchangeAdapter
from src.cruds.funding_payment_crud import funding_payment_crud
from src.models.funding_payment import FundingPayment
from src.models.position import Position


class FundingService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def sync(self, *, trading_mode: str, account_id: int = 1) -> int:
        positions = self._session.execute(
            select(Position).where(
                Position.account_id == account_id,
                Position.trading_mode == trading_mode,
                Position.status == PositionStatus.OPEN.value,
                Position.market_type != "SPOT",
            )
        ).scalars().all()
        written = 0
        now = datetime.now(timezone.utc)
        for pos in positions:
            metrics = self._adapter.get_futures_metrics(pos.symbol)
            rate = float(metrics.funding_rate) if metrics and metrics.funding_rate is not None else 0.0
            incomes = self._adapter.get_funding_income(pos.symbol)
            if incomes:
                for item in incomes:
                    if funding_payment_crud.find_duplicate(
                        self._session, trading_mode=trading_mode, symbol=item.symbol,
                        funding_time=item.funding_time, account_id=account_id,
                    ):
                        continue
                    self._session.add(FundingPayment(
                        account_id=account_id, trading_mode=trading_mode,
                        symbol=item.symbol, position_id=pos.id, rate=item.rate or rate,
                        payment_usdt=item.payment_usdt, funding_time=item.funding_time,
                        market_type=pos.market_type or "USDM_PERP",
                    ))
                    written += 1
            else:
                # 无交易所资金费流水时, 用当前费率估算一期并按 funding_time 去重到小时
                funding_time = now.replace(minute=0, second=0, microsecond=0)
                if funding_payment_crud.find_duplicate(
                    self._session, trading_mode=trading_mode, symbol=pos.symbol,
                    funding_time=funding_time, account_id=account_id,
                ):
                    continue
                notional = float(pos.quantity) * float(pos.mark_price or pos.current_price or pos.entry_price)
                side = pos.position_side or pos.side or "LONG"
                payment = -notional * rate if side == "LONG" else notional * rate
                self._session.add(FundingPayment(
                    account_id=account_id, trading_mode=trading_mode,
                    symbol=pos.symbol, position_id=pos.id, rate=rate,
                    payment_usdt=payment, funding_time=funding_time,
                    market_type=pos.market_type or "USDM_PERP",
                ))
                written += 1
        self._session.flush()
        return written

    def today_pnl(self, *, trading_mode: str, account_id: int = 1) -> float:
        today = datetime.now(timezone.utc).date()
        start = datetime.combine(today, time.min, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        rows = funding_payment_crud.find_today(
            self._session, trading_mode=trading_mode, start=start, end=end, account_id=account_id,
        )
        return sum(float(r.payment_usdt or 0) for r in rows)
