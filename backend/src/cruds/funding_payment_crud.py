"""CRUD for src.models.funding_payment."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.cruds.base_crud import BaseCrud
from src.models.funding_payment import FundingPayment


class FundingPaymentCrud(BaseCrud[FundingPayment]):
    model = FundingPayment

    def find_today(
        self, session: Session, *, trading_mode: str, start: datetime, end: datetime, account_id: int = 1,
    ) -> list[FundingPayment]:
        return list(
            session.execute(
                select(FundingPayment)
                .where(FundingPayment.account_id == account_id)
                .where(FundingPayment.trading_mode == trading_mode)
                .where(FundingPayment.funding_time >= start)
                .where(FundingPayment.funding_time < end)
            ).scalars()
        )

    def find_duplicate(
        self, session: Session, *, trading_mode: str, symbol: str, funding_time: datetime, account_id: int = 1,
    ) -> FundingPayment | None:
        return (
            session.execute(
                select(FundingPayment)
                .where(FundingPayment.account_id == account_id)
                .where(FundingPayment.trading_mode == trading_mode)
                .where(FundingPayment.symbol == symbol)
                .where(FundingPayment.funding_time == funding_time)
            ).scalars().first()
        )


funding_payment_crud = FundingPaymentCrud()
