from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.common.enums import TradingMode
from src.models.base import Base


class AIDecision(Base):
    __tablename__ = "ai_decisions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(nullable=False, default=1)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False, default=TradingMode.TESTNET.value)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)  # Action value
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 4))
    entry_type: Mapped[str | None] = mapped_column(String(10))
    entry_price: Mapped[float | None] = mapped_column(Numeric(20, 8))
    stop_loss: Mapped[float | None] = mapped_column(Numeric(20, 8))
    take_profit: Mapped[float | None] = mapped_column(Numeric(20, 8))
    position_size_pct: Mapped[float | None] = mapped_column(Numeric(5, 4))
    strategy_mode: Mapped[str | None] = mapped_column(String(30))
    reasoning: Mapped[list | None] = mapped_column(JSON)
    risk_note: Mapped[str | None] = mapped_column(Text)
    prompt_input: Mapped[dict | None] = mapped_column(JSON)   # 完整 prompt 输入（审计用）
    raw_output: Mapped[str | None] = mapped_column(Text)      # LLM 原始输出（审计用）
    is_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # 是否触发兜底 HOLD
    proposal_draft_id: Mapped[int | None] = mapped_column(BigInteger)
    llm_provider: Mapped[str | None] = mapped_column(String(30))
    llm_model: Mapped[str | None] = mapped_column(String(60))
    tokens_used: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="ai_trader")
    factor_snapshot_id: Mapped[int | None] = mapped_column(BigInteger)
    market_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    asset_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    leverage: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    parameter_version_id: Mapped[int | None] = mapped_column(BigInteger)
