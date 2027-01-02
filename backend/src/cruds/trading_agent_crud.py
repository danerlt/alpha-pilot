"""CRUD for trading agent builder tables."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.cruds.base_crud import BaseCrud
from src.models.trading_agent import (
    TradingAgent,
    TradingAgentDraft,
    TradingAgentMemory,
    TradingAgentMessage,
    TradingAgentSession,
    TradingAgentVersion,
)


class TradingAgentCrud(BaseCrud[TradingAgent]):
    model = TradingAgent

    def list_for_user(self, session: Session, *, trading_mode: str, user_id: int) -> list[TradingAgent]:
        return list(
            session.execute(
                select(TradingAgent)
                .where(TradingAgent.trading_mode == trading_mode)
                .where(TradingAgent.created_by == user_id)
                .where(TradingAgent.delete_flag == False)  # noqa: E712
                .order_by(TradingAgent.id.desc())
            ).scalars()
        )


class TradingAgentVersionCrud(BaseCrud[TradingAgentVersion]):
    model = TradingAgentVersion

    def list_for_agent(self, session: Session, *, trading_mode: str, agent_id: int) -> list[TradingAgentVersion]:
        return list(
            session.execute(
                select(TradingAgentVersion)
                .where(TradingAgentVersion.trading_mode == trading_mode)
                .where(TradingAgentVersion.agent_id == agent_id)
                .order_by(TradingAgentVersion.version_no.desc())
            ).scalars()
        )

    def latest_no(self, session: Session, *, agent_id: int) -> int:
        row = (
            session.execute(
                select(TradingAgentVersion)
                .where(TradingAgentVersion.agent_id == agent_id)
                .order_by(TradingAgentVersion.version_no.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        return int(row.version_no) if row is not None else 0


class TradingAgentMemoryCrud(BaseCrud[TradingAgentMemory]):
    model = TradingAgentMemory

    def list_for_agent(self, session: Session, *, trading_mode: str, agent_id: int) -> list[TradingAgentMemory]:
        return list(
            session.execute(
                select(TradingAgentMemory)
                .where(TradingAgentMemory.trading_mode == trading_mode)
                .where(TradingAgentMemory.agent_id == agent_id)
                .order_by(TradingAgentMemory.id.asc())
            ).scalars()
        )


class TradingAgentDraftCrud(BaseCrud[TradingAgentDraft]):
    model = TradingAgentDraft


class TradingAgentSessionCrud(BaseCrud[TradingAgentSession]):
    model = TradingAgentSession


class TradingAgentMessageCrud(BaseCrud[TradingAgentMessage]):
    model = TradingAgentMessage

    def list_for_session(
        self, session: Session, *, trading_mode: str, session_id: int, user_id: int,
    ) -> list[TradingAgentMessage]:
        return list(
            session.execute(
                select(TradingAgentMessage)
                .where(TradingAgentMessage.trading_mode == trading_mode)
                .where(TradingAgentMessage.session_id == session_id)
                .where(TradingAgentMessage.user_id == user_id)
                .order_by(TradingAgentMessage.id.asc())
            ).scalars()
        )


trading_agent_crud = TradingAgentCrud()
trading_agent_version_crud = TradingAgentVersionCrud()
trading_agent_memory_crud = TradingAgentMemoryCrud()
trading_agent_draft_crud = TradingAgentDraftCrud()
trading_agent_session_crud = TradingAgentSessionCrud()
trading_agent_message_crud = TradingAgentMessageCrud()
