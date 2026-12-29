from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from src.common.enums import TradingMode
from src.models.base import Base


class FundingPayment(Base):
    __tablename__ = "funding_payments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(nullable=False, default=1)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False, default=TradingMode.TESTNET.value)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    position_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    rate: Mapped[float] = mapped_column(Numeric(16, 10), nullable=False)
    payment_usdt: Mapped[float] = mapped_column(Numeric(20, 8), nullable=False)
    funding_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False, default="USDM_PERP")
