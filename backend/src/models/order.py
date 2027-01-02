from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from src.common.enums import MarketType, OrderStatus, TradingMode
from src.models.base import Base


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(nullable=False, default=1)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False, default=TradingMode.TESTNET.value)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)  # 幂等 key
    binance_order_id: Mapped[str | None] = mapped_column(String(50))
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)   # BUY / SELL
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)  # MARKET / LIMIT / STOP_LOSS
    quantity: Mapped[float] = mapped_column(Numeric(20, 8), nullable=False)
    price: Mapped[float | None] = mapped_column(Numeric(20, 8))
    filled_quantity: Mapped[float] = mapped_column(Numeric(20, 8), nullable=False, default=0)
    avg_fill_price: Mapped[float | None] = mapped_column(Numeric(20, 8))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=OrderStatus.PENDING.value)
    position_id: Mapped[int | None] = mapped_column(BigInteger)
    ai_decision_id: Mapped[int | None] = mapped_column(BigInteger)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(String(500))
    market_type: Mapped[str] = mapped_column(String(16), nullable=False, default=MarketType.SPOT.value, server_default="SPOT")
    asset_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    position_side: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reduce_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    intent: Mapped[str | None] = mapped_column(String(20), nullable=True)
    leverage: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    parameter_version_id: Mapped[int | None] = mapped_column(BigInteger)
    stop_price: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    working_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_protective_sl: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
