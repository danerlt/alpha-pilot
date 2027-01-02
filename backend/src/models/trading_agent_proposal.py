"""LLM 基于客观证据生成的智能体版本提案。未确认前只停在 draft。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, TradingModeMixin


class TradingAgentProposal(Base, TradingModeMixin):
    """人工触发的版本提案。accept 只保存新版本，不自动送实验室、不改线上参数。"""

    __tablename__ = "trading_agent_proposals"
    __table_args__ = (
        Index("ix_trading_agent_proposals_mode_agent_status", "trading_mode", "agent_id", "status"),
        Index("ix_trading_agent_proposals_mode_owner", "trading_mode", "owner_user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    agent_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    base_version_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_backtest_run_id: Mapped[int | None] = mapped_column(BigInteger)
    source_candidate_id: Mapped[int | None] = mapped_column(BigInteger)
    evidence_snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    llm_invocation_id: Mapped[int | None] = mapped_column(BigInteger)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    proposed_spec_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    spec_diff_json: Mapped[list] = mapped_column(JSON, nullable=False)
    proposed_params_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    params_diff_json: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    saved_version_id: Mapped[int | None] = mapped_column(BigInteger)
    submitted_candidate_id: Mapped[int | None] = mapped_column(BigInteger)
    created_by: Mapped[int | None] = mapped_column(BigInteger)
    decided_by: Mapped[int | None] = mapped_column(BigInteger)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
