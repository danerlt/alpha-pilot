"""Agent — /api/agent Pilot AI 对话域 (handoff 3.4 + issue #24)。

POST /api/agent/chat 是 SSE 流 (text/event-stream), 不走 Response envelope
(与 WS 同理); 其余读写走标准 envelope。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import (
    get_adapter,
    get_current_user,
    get_llm_client,
    require_admin,
)
from src.db.session import get_db
from src.schemas.lab_read import LabCandidateRead
from src.schemas.system_read import AgentActionConfirmOut, AgentHistoryItemRead
from src.schemas.trading_agent_read import (
    TradingAgentDetailRead,
    TradingAgentDiscardOut,
    TradingAgentListItemRead,
    TradingAgentProposalAcceptOut,
    TradingAgentProposalRead,
    TradingAgentSaveOut,
    TradingAgentSessionRead,
    TradingAgentVersionRead,
)
from src.services.agent.pilot_agent import PilotAgentService
from src.services.agent.trading_agent_proposal_service import TradingAgentProposalService
from src.services.agent.trading_agent_service import TradingAgentService
from src.services.system.permissions import require_permission

router = APIRouter(prefix="/api/agent", tags=["agent"])


class AgentChatCreate(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: int | None = None
    agent_id: int | None = None


class AgentProposeVersionCreate(BaseModel):
    candidate_id: int | None = None
    focus: str | None = Field(default=None, max_length=500)


class AgentSubmitLabCreate(BaseModel):
    proposal_id: int | None = None


def _trading_mode() -> str:
    mode = get_settings().TRADING_MODE
    return mode.value if hasattr(mode, "value") else mode


@router.post("/chat")
def agent_chat(
    body: AgentChatCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    adapter=Depends(get_adapter),
    llm=Depends(get_llm_client),
):
    """Pilot AI 对话 — SSE 流式: tool_call → delta → draft → done (要求登录)。"""
    settings = get_settings()
    svc = PilotAgentService(db, llm, adapter)

    def _sse():
        for ev in svc.chat(
            message=body.message, user_id=current_user.id,
            trading_mode=_trading_mode(),
            timeout_s=int(getattr(settings, "LLM_TIMEOUT_SECONDS", 30)),
            session_id=body.session_id, agent_id=body.agent_id,
        ):
            yield (
                f"event: {ev['event']}\n"
                f"data: {json.dumps(ev['data'], ensure_ascii=False)}\n\n"
            )

    return StreamingResponse(
        _sse(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/history", response_model=Response[list[AgentHistoryItemRead]])
@api_response()
def agent_history(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    adapter=Depends(get_adapter),
    llm=Depends(get_llm_client),
):
    """会话历史 (要求登录)。本步保持兼容，多轮上下文不读此接口。"""
    return PilotAgentService(db, llm, adapter).history(limit=limit)


@router.post("/actions/{action_id}/confirm", response_model=Response[AgentActionConfirmOut])
@api_response()
def confirm_agent_action(
    action_id: int,
    db: Session = Depends(get_db),
    current_admin=Depends(require_admin),
    adapter=Depends(get_adapter),
    llm=Depends(get_llm_client),
):
    """人工确认 Agent 提议的配置修改 (admin): 白名单复核 + 应用 + 审计。"""
    return PilotAgentService(db, llm, adapter).confirm_action(
        action_id=action_id, admin_user_id=current_admin.id,
    )


@router.get("/sessions/{session_id}", response_model=Response[TradingAgentSessionRead])
@api_response()
def get_agent_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """当前用户、当前模式的会话消息。"""
    return TradingAgentService(db).session_payload(
        session_id=session_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.get("/trading-agents", response_model=Response[list[TradingAgentListItemRead]])
@api_response()
def list_trading_agents(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """当前模式的智能体列表。"""
    return TradingAgentService(db).list_agents(trading_mode=_trading_mode(), user_id=current_user.id)


@router.get("/trading-agents/{agent_id}", response_model=Response[TradingAgentDetailRead])
@api_response()
def get_trading_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """智能体详情、当前版本与独立记忆。"""
    return TradingAgentService(db).agent_detail(
        agent_id=agent_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.get("/trading-agents/{agent_id}/versions", response_model=Response[list[TradingAgentVersionRead]])
@api_response()
def list_trading_agent_versions(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """智能体版本列表。"""
    return TradingAgentService(db).list_versions(
        agent_id=agent_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.post("/drafts/{draft_id}/save", response_model=Response[TradingAgentSaveOut])
@api_response()
def save_trading_agent_draft(
    draft_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """人工把草稿保存为不可变新版本。"""
    return TradingAgentService(db).save_draft(
        draft_id=draft_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.post("/drafts/{draft_id}/discard", response_model=Response[TradingAgentDiscardOut])
@api_response()
def discard_trading_agent_draft(
    draft_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """丢弃未确认草稿。"""
    return TradingAgentService(db).discard_draft(
        draft_id=draft_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.post("/trading-agent-versions/{version_id}/submit-lab", response_model=Response[LabCandidateRead])
@api_response()
def submit_trading_agent_version_to_lab(
    version_id: int,
    body: AgentSubmitLabCreate | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """已保存版本送入实验室，只创建 QUEUED 候选。未传 proposal_id 时自动关联版本绑定提案。"""
    return TradingAgentService(db).submit_version_to_lab(
        version_id=version_id, trading_mode=_trading_mode(), user_id=current_user.id,
        proposal_id=(body.proposal_id if body is not None else None),
    )


@router.post("/trading-agents/{agent_id}/propose-version", response_model=Response[TradingAgentProposalRead])
@api_response()
def propose_trading_agent_version(
    agent_id: int,
    body: AgentProposeVersionCreate | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
    llm=Depends(get_llm_client),
):
    """人工触发 LLM 基于客观证据生成 draft 提案。"""
    payload = body or AgentProposeVersionCreate()
    return TradingAgentProposalService(db, llm).propose_version(
        agent_id=agent_id, trading_mode=_trading_mode(), user_id=current_user.id,
        candidate_id=payload.candidate_id, focus=payload.focus,
    )


@router.get("/trading-agents/{agent_id}/proposals", response_model=Response[list[TradingAgentProposalRead]])
@api_response()
def list_trading_agent_proposals(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """仅智能体本人可查看提案列表。"""
    return TradingAgentProposalService(db).list_proposals(
        agent_id=agent_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.post("/proposals/{proposal_id}/accept", response_model=Response[TradingAgentProposalAcceptOut])
@api_response()
def accept_trading_agent_proposal(
    proposal_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """人工确认提案并保存为新版本。过期返回 proposal_stale。"""
    return TradingAgentProposalService(db).accept(
        proposal_id=proposal_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )


@router.post("/proposals/{proposal_id}/discard", response_model=Response[TradingAgentProposalRead])
@api_response()
def discard_trading_agent_proposal(
    proposal_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """人工丢弃 draft 提案。"""
    return TradingAgentProposalService(db).discard(
        proposal_id=proposal_id, trading_mode=_trading_mode(), user_id=current_user.id,
    )
