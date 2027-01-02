"""交易智能体构建器：会话、草稿保存、版本追溯、送入实验室。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.cruds.trading_agent_crud import (
    trading_agent_crud,
    trading_agent_draft_crud,
    trading_agent_memory_crud,
    trading_agent_message_crud,
    trading_agent_session_crud,
    trading_agent_version_crud,
)
from src.models.audit_log import AuditLog
from src.models.trading_agent import (
    TradingAgent,
    TradingAgentDraft,
    TradingAgentMessage,
    TradingAgentSession,
    TradingAgentVersion,
)
from src.models.trading_agent_proposal import TradingAgentProposal
from src.services.agent.trading_agent_spec import (
    compute_diff,
    snapshot_learnable_params,
    spec_from_version,
    spec_hash,
    validate_and_normalize_spec,
)
from src.services.events.outbox import OutboxWriter
from src.services.lab.lab_service import LabService
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.proposal_params import merge_proposal_params, validate_proposal_params
from src.services.lab.whitelist import DEFAULT_PARAMS

logger = logging.getLogger(__name__)

CONTEXT_ROUNDS = 20


class TradingAgentService:
    def __init__(self, session: Session):
        self._session = session

    def _not_found(self, message: str = "资源不存在") -> None:
        raise ServiceException(message, error_code=ErrorCode.NOT_FOUND)

    def get_agent(self, *, agent_id: int, trading_mode: str, user_id: int) -> TradingAgent:
        row = trading_agent_crud.get_or_none(self._session, agent_id)
        if row is None or row.trading_mode != trading_mode or row.created_by != user_id or row.delete_flag:
            self._not_found("智能体不存在")
        return row

    def get_session(self, *, session_id: int, trading_mode: str, user_id: int) -> TradingAgentSession:
        row = trading_agent_session_crud.get_or_none(self._session, session_id)
        if row is None or row.trading_mode != trading_mode or row.user_id != user_id:
            self._not_found("会话不存在")
        return row

    def get_draft(self, *, draft_id: int, trading_mode: str, user_id: int) -> TradingAgentDraft:
        row = trading_agent_draft_crud.get_or_none(self._session, draft_id)
        if row is None or row.trading_mode != trading_mode or row.created_by != user_id:
            self._not_found("草稿不存在")
        return row

    def get_version(self, *, version_id: int, trading_mode: str, user_id: int) -> TradingAgentVersion:
        row = trading_agent_version_crud.get_or_none(self._session, version_id)
        if row is None or row.trading_mode != trading_mode:
            self._not_found("智能体版本不存在")
        agent = trading_agent_crud.get_or_none(self._session, row.agent_id)
        if agent is None or agent.trading_mode != trading_mode or agent.created_by != user_id:
            self._not_found("智能体版本不存在")
        return row

    def create_session(self, *, trading_mode: str, user_id: int, agent_id: int | None) -> TradingAgentSession:
        if agent_id is not None:
            self.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
        row = trading_agent_session_crud.add(
            self._session, trading_mode=trading_mode, user_id=user_id, agent_id=agent_id,
        )
        self._session.flush()
        return row

    def resolve_session(
        self, *, session_id: int | None, agent_id: int | None, trading_mode: str, user_id: int,
    ) -> TradingAgentSession:
        if session_id is None:
            return self.create_session(trading_mode=trading_mode, user_id=user_id, agent_id=agent_id)
        row = self.get_session(session_id=session_id, trading_mode=trading_mode, user_id=user_id)
        if agent_id is not None:
            self.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
            if row.agent_id is None:
                row.agent_id = agent_id
            elif row.agent_id != agent_id:
                self._not_found("会话不存在")
        return row

    def add_message(
        self, *, session_row: TradingAgentSession, user_id: int, role: str, content: str, draft_id: int | None = None,
    ) -> TradingAgentMessage:
        return trading_agent_message_crud.add(
            self._session,
            trading_mode=session_row.trading_mode,
            session_id=session_row.id,
            user_id=user_id,
            role=role,
            content=content,
            draft_id=draft_id,
            occurred_at=datetime.now(tz=timezone.utc),
        )

    def recent_context_messages(self, *, session_row: TradingAgentSession, user_id: int) -> list[TradingAgentMessage]:
        """只从新会话表读取当前会话、当前用户、当前模式的最近 20 轮。"""
        rows = trading_agent_message_crud.list_for_session(
            self._session, trading_mode=session_row.trading_mode, session_id=session_row.id, user_id=user_id,
        )
        user_indexes = [i for i, row in enumerate(rows) if row.role == "user"]
        if len(user_indexes) <= CONTEXT_ROUNDS:
            return rows
        start = user_indexes[-CONTEXT_ROUNDS]
        return rows[start:]

    def current_version_for_session(self, *, session_row: TradingAgentSession, user_id: int) -> TradingAgentVersion | None:
        if session_row.agent_id is None:
            return None
        agent = self.get_agent(agent_id=session_row.agent_id, trading_mode=session_row.trading_mode, user_id=user_id)
        if agent.current_version_id is None:
            return None
        version = trading_agent_version_crud.get_or_none(self._session, agent.current_version_id)
        if version is None or version.trading_mode != session_row.trading_mode:
            return None
        return version

    def persist_draft(
        self, *, session_row: TradingAgentSession, user_id: int, raw_spec: dict[str, Any],
    ) -> TradingAgentDraft:
        spec = validate_and_normalize_spec(raw_spec)
        base_version = self.current_version_for_session(session_row=session_row, user_id=user_id)
        base_spec = spec_from_version(base_version)
        if session_row.agent_id is not None:
            agent = self.get_agent(agent_id=session_row.agent_id, trading_mode=session_row.trading_mode, user_id=user_id)
            base_spec["name"] = agent.name
        diff = compute_diff(base_spec, spec)
        draft = trading_agent_draft_crud.add(
            self._session,
            trading_mode=session_row.trading_mode,
            session_id=session_row.id,
            agent_id=session_row.agent_id,
            base_version_id=base_version.id if base_version is not None else None,
            spec_json=spec,
            diff_json=diff,
            status="draft",
            created_by=user_id,
        )
        self._session.flush()
        return draft

    def draft_to_read(self, draft: TradingAgentDraft) -> dict[str, Any]:
        return {
            "id": draft.id,
            "session_id": draft.session_id,
            "agent_id": draft.agent_id,
            "base_version_id": draft.base_version_id,
            "spec": draft.spec_json,
            "diff": draft.diff_json,
            "status": draft.status,
            "created_by": draft.created_by,
            "created_at": draft.created_at.isoformat() if draft.created_at else None,
        }

    def session_payload(self, *, session_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        session_row = self.get_session(session_id=session_id, trading_mode=trading_mode, user_id=user_id)
        messages = trading_agent_message_crud.list_for_session(
            self._session, trading_mode=trading_mode, session_id=session_row.id, user_id=user_id,
        )
        items = []
        for msg in messages:
            draft_read = None
            if msg.draft_id is not None:
                draft = trading_agent_draft_crud.get_or_none(self._session, msg.draft_id)
                if draft is not None and draft.trading_mode == trading_mode and draft.created_by == user_id:
                    draft_read = self.draft_to_read(draft)
            items.append({
                "id": msg.id,
                "role": msg.role,
                "content": msg.content,
                "draft_id": msg.draft_id,
                "draft": draft_read,
                "occurred_at": msg.occurred_at.isoformat() if msg.occurred_at else None,
            })
        return {"session_id": session_row.id, "agent_id": session_row.agent_id, "messages": items}

    def list_agents(self, *, trading_mode: str, user_id: int) -> list[dict[str, Any]]:
        rows = trading_agent_crud.list_for_user(self._session, trading_mode=trading_mode, user_id=user_id)
        return [
            {
                "id": row.id, "name": row.name, "status": row.status,
                "current_version_id": row.current_version_id, "created_by": row.created_by,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
            for row in rows
        ]

    def version_to_read(self, row: TradingAgentVersion) -> dict[str, Any]:
        return {
            "id": row.id,
            "agent_id": row.agent_id,
            "version_no": row.version_no,
            "parent_version_id": row.parent_version_id,
            "prompt": row.prompt,
            "thesis": row.thesis,
            "symbols": list(row.symbols or []),
            "market_types": list(row.market_types or []),
            "timeframe": row.timeframe,
            "tools": list(row.tools or []),
            "capital_quota": float(row.capital_quota),
            "spec_hash": row.spec_hash,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "source_draft_id": row.source_draft_id,
            "source_proposal_id": row.source_proposal_id,
        }

    def agent_detail(self, *, agent_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        agent = self.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
        current = None
        if agent.current_version_id is not None:
            version = trading_agent_version_crud.get_or_none(self._session, agent.current_version_id)
            if version is not None and version.trading_mode == trading_mode:
                current = self.version_to_read(version)
        memories = trading_agent_memory_crud.list_for_agent(self._session, trading_mode=trading_mode, agent_id=agent.id)
        return {
            "id": agent.id,
            "name": agent.name,
            "status": agent.status,
            "current_version_id": agent.current_version_id,
            "current_version": current,
            "memories": [
                {
                    "id": mem.id, "content": mem.content, "created_by": mem.created_by,
                    "created_at": mem.created_at.isoformat() if mem.created_at else None,
                    "belongs_to_version": False,
                }
                for mem in memories
            ],
            "memory_note": "记忆独立保存，不属于某一个智能体版本。",
            "created_by": agent.created_by,
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
            "updated_at": agent.updated_at.isoformat() if agent.updated_at else None,
        }

    def list_versions(self, *, agent_id: int, trading_mode: str, user_id: int) -> list[dict[str, Any]]:
        self.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
        rows = trading_agent_version_crud.list_for_agent(self._session, trading_mode=trading_mode, agent_id=agent_id)
        return [self.version_to_read(row) for row in rows]

    def _audit(self, *, user_id: int, action: str, resource_type: str, resource_id: str, before: dict | None, after: dict | None) -> None:
        self._session.add(AuditLog(
            account_id=1, user_id=user_id, action=action, resource_type=resource_type,
            resource_id=resource_id, before_json=before, after_json=after,
        ))

    def save_draft(self, *, draft_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        draft = self.get_draft(draft_id=draft_id, trading_mode=trading_mode, user_id=user_id)
        if draft.status != "draft":
            raise ServiceException("只有 draft 状态的草稿可以保存", error_code=ErrorCode.VALIDATION_ERROR)
        spec = validate_and_normalize_spec(draft.spec_json)
        if draft.agent_id is None:
            agent = trading_agent_crud.add(
                self._session, trading_mode=trading_mode, name=spec["name"], status="active",
                current_version_id=None, created_by=user_id,
            )
            self._session.flush()
            parent_id = None
            version_no = 1
        else:
            agent = self.get_agent(agent_id=draft.agent_id, trading_mode=trading_mode, user_id=user_id)
            parent_id = agent.current_version_id
            version_no = trading_agent_version_crud.latest_no(self._session, agent_id=agent.id) + 1
            agent.name = spec["name"]
        version = trading_agent_version_crud.add(
            self._session,
            trading_mode=trading_mode,
            agent_id=agent.id,
            version_no=version_no,
            parent_version_id=parent_id,
            prompt=spec["prompt"],
            thesis=spec["thesis"],
            symbols=spec["symbols"],
            market_types=spec["market_types"],
            timeframe=spec["timeframe"],
            tools=spec["tools"],
            capital_quota=spec["capital_quota"],
            spec_hash=spec_hash(spec),
            created_by=user_id,
            source_draft_id=draft.id,
        )
        self._session.flush()
        agent.current_version_id = version.id
        draft.status = "saved"
        draft.agent_id = agent.id
        session_row = trading_agent_session_crud.get_or_none(self._session, draft.session_id)
        if session_row is not None and session_row.agent_id is None:
            session_row.agent_id = agent.id
        memory_text = str(spec.get("memory") or "").strip()
        if memory_text:
            trading_agent_memory_crud.add(
                self._session, trading_mode=trading_mode, agent_id=agent.id, content=memory_text, created_by=user_id,
            )
        self._audit(
            user_id=user_id, action="trading_agent_save", resource_type="trading_agent_draft",
            resource_id=str(draft.id), before={"status": "draft"},
            after={"status": "saved", "agent_id": agent.id, "version_id": version.id, "version_no": version_no},
        )
        self._session.commit()
        logger.info("saved trading agent draft draft_id=%s agent_id=%s version_id=%s user_id=%s", draft.id, agent.id, version.id, user_id)
        return {
            "agent_id": agent.id, "version_id": version.id, "version_no": version.version_no,
            "parent_version_id": version.parent_version_id, "spec_hash": version.spec_hash,
            "draft_id": draft.id, "status": draft.status,
        }

    def discard_draft(self, *, draft_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        draft = self.get_draft(draft_id=draft_id, trading_mode=trading_mode, user_id=user_id)
        if draft.status != "draft":
            raise ServiceException("只有 draft 状态的草稿可以丢弃", error_code=ErrorCode.VALIDATION_ERROR)
        draft.status = "discarded"
        self._audit(
            user_id=user_id, action="trading_agent_discard", resource_type="trading_agent_draft",
            resource_id=str(draft.id), before={"status": "draft"}, after={"status": "discarded"},
        )
        self._session.commit()
        return {"draft_id": draft.id, "status": draft.status}

    def submit_version_to_lab(
        self, *, version_id: int, trading_mode: str, user_id: int, proposal_id: int | None = None,
    ) -> dict[str, Any]:
        version = self.get_version(version_id=version_id, trading_mode=trading_mode, user_id=user_id)
        agent = self.get_agent(agent_id=version.agent_id, trading_mode=trading_mode, user_id=user_id)
        live = ParameterVersionService(self._session).current_live(trading_mode)
        if live is not None:
            params = snapshot_learnable_params(live_version=live)
        else:
            params = dict(DEFAULT_PARAMS)
        proposal = None
        resolved_proposal_id = proposal_id if proposal_id is not None else version.source_proposal_id
        if resolved_proposal_id is not None:
            proposal = self._session.get(TradingAgentProposal, resolved_proposal_id)
            if (
                proposal is None
                or proposal.trading_mode != trading_mode
                or proposal.owner_user_id != user_id
                or proposal.status != "accepted"
                or proposal.saved_version_id != version.id
            ):
                self._not_found("提案不存在")
            overlay = validate_proposal_params(proposal.proposed_params_json)
            params = merge_proposal_params(params, overlay)
        lab = LabService(self._session, outbox=OutboxWriter())
        row = lab.submit(
            name=f"{agent.name} v{version.version_no}",
            description=f"pilot trading agent version {version.id}",
            params=params,
            trading_mode=trading_mode,
            user_id=user_id,
            source="pilot_agent",
            agent_version_id=version.id,
        )
        if proposal is not None:
            proposal.submitted_candidate_id = row.id
        self._audit(
            user_id=user_id, action="trading_agent_submit_lab", resource_type="trading_agent_version",
            resource_id=str(version.id), before={"stage": None},
            after={
                "candidate_id": row.id, "stage": row.stage, "agent_version_id": version.id,
                "proposal_id": proposal.id if proposal is not None else None,
            },
        )
        self._session.commit()
        detail = lab.candidate_detail(row)
        logger.info("submitted trading agent version to lab version_id=%s candidate_id=%s user_id=%s", version.id, row.id, user_id)
        return detail
