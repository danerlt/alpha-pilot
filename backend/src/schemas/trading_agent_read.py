"""交易智能体构建器响应模型。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TradingAgentListItemRead(BaseModel):
    id: int
    name: str
    status: str
    current_version_id: int | None = None
    created_by: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


class TradingAgentMemoryRead(BaseModel):
    id: int
    content: str
    created_by: int | None = None
    created_at: str | None = None
    belongs_to_version: bool = False


class TradingAgentVersionRead(BaseModel):
    id: int
    agent_id: int
    version_no: int
    parent_version_id: int | None = None
    prompt: str
    thesis: str
    symbols: list[str]
    market_types: list[str]
    timeframe: str
    tools: list[str]
    capital_quota: float
    spec_hash: str
    created_by: int | None = None
    created_at: str | None = None
    source_draft_id: int | None = None


class TradingAgentDetailRead(BaseModel):
    id: int
    name: str
    status: str
    current_version_id: int | None = None
    current_version: TradingAgentVersionRead | None = None
    memories: list[TradingAgentMemoryRead] = Field(default_factory=list)
    memory_note: str = "记忆独立保存，不属于某一个智能体版本。"
    created_by: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


class TradingAgentDraftRead(BaseModel):
    id: int
    session_id: int
    agent_id: int | None = None
    base_version_id: int | None = None
    spec: dict[str, Any]
    diff: list[dict[str, Any]]
    status: str
    created_by: int | None = None
    created_at: str | None = None


class TradingAgentMessageRead(BaseModel):
    id: int
    role: str
    content: str
    draft_id: int | None = None
    draft: TradingAgentDraftRead | None = None
    occurred_at: str | None = None


class TradingAgentSessionRead(BaseModel):
    session_id: int
    agent_id: int | None = None
    messages: list[TradingAgentMessageRead] = Field(default_factory=list)


class TradingAgentSaveOut(BaseModel):
    agent_id: int
    version_id: int
    version_no: int
    parent_version_id: int | None = None
    spec_hash: str
    draft_id: int
    status: str


class TradingAgentDiscardOut(BaseModel):
    draft_id: int
    status: str
