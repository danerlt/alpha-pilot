from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.common.enums import CorporateAction, MarketType, SymbolStatus
from src.models.base import Base


class SymbolConfig(Base):
    __tablename__ = "symbol_configs"
    __table_args__ = (UniqueConstraint("symbol", "market_type", name="uq_symbol_configs_symbol_market"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(nullable=False, default=1)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    base_asset: Mapped[str] = mapped_column(String(20), nullable=False)
    quote_asset: Mapped[str] = mapped_column(String(20), nullable=False, default="USDT")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False, default="15m")
    max_position_size_pct: Mapped[float | None] = mapped_column(Numeric(5, 4))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[int | None] = mapped_column(Integer)
    asset_class: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="CRYPTO / US_STOCK_TOKEN / HK_STOCK_TOKEN")
    market_type: Mapped[str] = mapped_column(String(16), nullable=False, default=MarketType.SPOT.value, server_default="SPOT")
    exchange_symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=SymbolStatus.TRADING.value, server_default="TRADING")
    corporate_action: Mapped[str] = mapped_column(String(32), nullable=False, default=CorporateAction.NONE.value, server_default="NONE")
    delivery_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    step_size: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    tick_size: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    min_qty: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    min_notional: Mapped[float | None] = mapped_column(Numeric(20, 8), nullable=True)
    max_leverage_override: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    filters_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
