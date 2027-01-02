from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from src.common.enums import MarketType, PositionStatus, TradingMode
from src.models.base import Base


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(nullable=False, default=1)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False, default=TradingMode.TESTNET.value)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=PositionStatus.OPEN.value)
    side: Mapped[str] = mapped_column(String(10), nullable=False, default="LONG")
    quantity: Mapped[float] = mapped_column(Numeric(20, 8), nullable=False)
    entry_price: Mapped[float] = mapped_column(Numeric(20, 8), nullable=False)
    stop_loss: Mapped[float] = mapped_column(Numeric(20, 8), nullable=False)
    take_profit: Mapped[float | None] = mapped_column(Numeric(20, 8))
    current_price: Mapped[float | None] = mapped_column(Numeric(20, 8))
    unrealized_pnl: Mapped[float | None] = mapped_column(Numeric(20, 8))
    unrealized_pnl_pct: Mapped[float | None] = mapped_column(Numeric(10, 6))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_decision_id: Mapped[int | None] = mapped_column(BigInteger)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False, default=MarketType.SPOT.value, server_default="SPOT")
    asset_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    leverage: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    margin_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    margin_usdt: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    liquidation_price: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    position_side: Mapped[str | None] = mapped_column(String(10), nullable=True)
    mark_price: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    close_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parameter_version_id: Mapped[int | None] = mapped_column(BigInteger)
    sl_order_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sl_exchange_order_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sl_protection_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING", server_default="PENDING")
    sl_last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sl_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    price_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
