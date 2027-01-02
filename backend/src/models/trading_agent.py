"""可版本化交易智能体：身份、不可变版本、独立记忆、草稿与多轮会话。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, BigInteger, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, TradingModeMixin


class TradingAgent(Base, TradingModeMixin):
    """交易智能体身份。current_version_id 指向当前已保存版本，本步不提供切回旧版本。"""

    __tablename__ = "trading_agents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    current_version_id: Mapped[int | None] = mapped_column(BigInteger)
    created_by: Mapped[int | None] = mapped_column(BigInteger, index=True)


class TradingAgentVersion(Base, TradingModeMixin):
    """不可变智能体版本。保存后不改行，修改只能产生新版本。"""

    __tablename__ = "trading_agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version_no", name="uq_trading_agent_versions_agent_version_no"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    agent_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[int | None] = mapped_column(BigInteger)
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    thesis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    symbols: Mapped[list] = mapped_column(JSON, nullable=False)
    market_types: Mapped[list] = mapped_column(JSON, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    tools: Mapped[list] = mapped_column(JSON, nullable=False)
    capital_quota: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(BigInteger)
    source_draft_id: Mapped[int | None] = mapped_column(BigInteger)
    source_proposal_id: Mapped[int | None] = mapped_column(BigInteger)


class TradingAgentMemory(Base, TradingModeMixin):
    """按智能体隔离的独立记忆。不挂在某一个版本上，本步只保存和展示。"""

    __tablename__ = "trading_agent_memories"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    agent_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(BigInteger)


class TradingAgentDraft(Base, TradingModeMixin):
    """对话产物。确认前不是版本，未确认草稿只停在 draft。"""

    __tablename__ = "trading_agent_drafts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    agent_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    base_version_id: Mapped[int | None] = mapped_column(BigInteger)
    spec_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    diff_json: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    created_by: Mapped[int | None] = mapped_column(BigInteger)


class TradingAgentSession(Base, TradingModeMixin):
    """多轮会话。按用户和 trading_mode 隔离。"""

    __tablename__ = "trading_agent_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    agent_id: Mapped[int | None] = mapped_column(BigInteger, index=True)


class TradingAgentMessage(Base, TradingModeMixin):
    """会话消息。多轮上下文只从本表读取。"""

    __tablename__ = "trading_agent_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    draft_id: Mapped[int | None] = mapped_column(BigInteger)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
