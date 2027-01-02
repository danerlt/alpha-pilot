"""LLM 基于客观证据生成智能体版本提案。提案默认 draft，须人工确认。"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.core.llm.client import LLMTimeout
from src.cruds.trading_agent_crud import trading_agent_memory_crud, trading_agent_version_crud
from src.models.audit_log import AuditLog
from src.models.experience import ExperienceRecord
from src.models.lab_backtest_run import LabBacktestRun
from src.models.lab_candidate import LabCandidate
from src.models.trading_agent import TradingAgentMemory, TradingAgentVersion
from src.models.trading_agent_proposal import TradingAgentProposal
from src.services.agent.trading_agent_service import TradingAgentService
from src.services.agent.trading_agent_spec import (
    compute_diff,
    snapshot_learnable_params,
    spec_from_version,
    spec_hash,
    validate_and_normalize_spec,
)
from src.services.lab.lab_service import LabService
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.proposal_params import (
    contains_self_eval,
    merge_proposal_params,
    params_diff,
    validate_proposal_params,
)

logger = logging.getLogger(__name__)

_PROPOSAL_SYSTEM = """你是 AlphaPilot 的策略研究助手。只能根据给定客观证据提出交易智能体新版本建议。
必须返回 JSON 对象，字段仅允许: rationale, proposed_spec, proposed_params, memory。
proposed_spec 只能包含 name/prompt/thesis/symbols/market_types/timeframe/tools/capital_quota/memory。
proposed_params 只能包含 indicator_params/strategy_weights/regime_thresholds/size_scale/sl_mult/tp_mult。
禁止输出 score/approved/passed/auto_promote/promote，禁止代码、路径、硬风控、trading_mode、非 BTC/ETH 标的。
不要自评提案是否通过，验证由确定性回放完成。"""


class TradingAgentProposalService:
    def __init__(self, session: Session, llm=None):
        self._session = session
        self._llm = llm
        self._agents = TradingAgentService(session)

    def _not_found(self, message: str = "提案不存在") -> None:
        raise ServiceException(message, error_code=ErrorCode.NOT_FOUND)

    def _audit(self, *, user_id: int, action: str, resource_id: str, before: dict | None, after: dict | None) -> None:
        self._session.add(AuditLog(
            account_id=1, user_id=user_id, action=action, resource_type="trading_agent_proposal",
            resource_id=resource_id, before_json=before, after_json=after,
        ))

    def get_proposal(self, *, proposal_id: int, trading_mode: str, user_id: int) -> TradingAgentProposal:
        row = self._session.get(TradingAgentProposal, proposal_id)
        if row is None or row.trading_mode != trading_mode or row.owner_user_id != user_id:
            self._not_found()
        return row

    def list_proposals(self, *, agent_id: int, trading_mode: str, user_id: int) -> list[dict[str, Any]]:
        self._agents.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
        rows = list(
            self._session.execute(
                select(TradingAgentProposal)
                .where(TradingAgentProposal.trading_mode == trading_mode)
                .where(TradingAgentProposal.agent_id == agent_id)
                .where(TradingAgentProposal.owner_user_id == user_id)
                .order_by(TradingAgentProposal.id.desc())
            )
            .scalars()
        )
        return [self.to_read(row) for row in rows]

    def to_read(self, row: TradingAgentProposal) -> dict[str, Any]:
        return {
            "id": row.id,
            "agent_id": row.agent_id,
            "base_version_id": row.base_version_id,
            "owner_user_id": row.owner_user_id,
            "source_backtest_run_id": row.source_backtest_run_id,
            "source_candidate_id": row.source_candidate_id,
            "evidence_snapshot": row.evidence_snapshot_json,
            "rationale": row.rationale,
            "proposed_spec": row.proposed_spec_json,
            "spec_diff": row.spec_diff_json,
            "proposed_params": row.proposed_params_json,
            "params_diff": row.params_diff_json,
            "status": row.status,
            "saved_version_id": row.saved_version_id,
            "submitted_candidate_id": row.submitted_candidate_id,
            "evaluation_scope": "params_only_prompt_not_replayed",
            "evaluation_scope_note": "确定性回放仅验证标的/市场/周期与可学习参数，提示词/思路变更的真实效果须由影子运行验证",
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "decided_by": row.decided_by,
            "decided_at": row.decided_at.isoformat() if row.decided_at else None,
        }

    def _collect_evidence(
        self, *, agent_id: int, trading_mode: str, user_id: int, candidate_id: int | None,
    ) -> dict[str, Any]:
        agent = self._agents.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
        if agent.current_version_id is None:
            raise ServiceException("智能体尚无已保存版本，不能生成提案", error_code=ErrorCode.VALIDATION_ERROR)
        version = self._session.get(TradingAgentVersion, agent.current_version_id)
        if version is None or version.trading_mode != trading_mode:
            raise ServiceException("智能体当前版本不存在", error_code=ErrorCode.VALIDATION_ERROR)
        memories = list(
            self._session.execute(
                select(TradingAgentMemory)
                .where(TradingAgentMemory.trading_mode == trading_mode)
                .where(TradingAgentMemory.agent_id == agent.id)
                .order_by(TradingAgentMemory.id.desc())
                .limit(20)
            )
            .scalars()
        )
        runs = list(
            self._session.execute(
                select(LabBacktestRun)
                .where(LabBacktestRun.trading_mode == trading_mode)
                .where(LabBacktestRun.owner_user_id == user_id)
                .where(LabBacktestRun.agent_version_id == version.id)
                .order_by(LabBacktestRun.id.desc())
                .limit(5)
            )
            .scalars()
        )
        candidate_payload = None
        shadow_metrics = None
        source_candidate_id = candidate_id
        if candidate_id is not None:
            cand = self._session.get(LabCandidate, candidate_id)
            if cand is None or cand.trading_mode != trading_mode:
                self._not_found("候选不存在")
            if cand.agent_version_id is not None:
                linked = self._session.get(TradingAgentVersion, cand.agent_version_id)
                if linked is None or linked.trading_mode != trading_mode or linked.agent_id != agent.id:
                    self._not_found("候选不存在")
                linked_agent = self._agents.get_agent(agent_id=linked.agent_id, trading_mode=trading_mode, user_id=user_id)
                if linked_agent.id != agent.id:
                    self._not_found("候选不存在")
            candidate_payload = {"id": cand.id, "history_status": cand.history_status, "history_result": cand.history_result, "stage": cand.stage}
            if cand.stage in {"SHADOW", "CANARY"}:
                shadow_metrics = LabService(self._session).compare_metrics(cand)
        else:
            latest = (
                self._session.execute(
                    select(LabCandidate)
                    .where(LabCandidate.trading_mode == trading_mode)
                    .where(LabCandidate.agent_version_id == version.id)
                    .order_by(LabCandidate.id.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if latest is not None:
                source_candidate_id = latest.id
                candidate_payload = {"id": latest.id, "history_status": latest.history_status, "history_result": latest.history_result, "stage": latest.stage}
                if latest.stage in {"SHADOW", "CANARY"}:
                    shadow_metrics = LabService(self._session).compare_metrics(latest)
        experiences = list(
            self._session.execute(
                select(ExperienceRecord)
                .where(ExperienceRecord.trading_mode == trading_mode)
                .where(ExperienceRecord.symbol.in_(["BTCUSDT", "ETHUSDT"]))
                .order_by(ExperienceRecord.id.desc())
                .limit(20)
            )
            .scalars()
        )
        live = ParameterVersionService(self._session).current_live(trading_mode)
        live_snapshot = snapshot_learnable_params(live_version=live)
        return {
            "agent_id": agent.id,
            "base_version": self._agents.version_to_read(version),
            "memories": [{"id": mem.id, "content": mem.content} for mem in memories],
            "backtest_runs": [
                {
                    "id": run.id, "passed": run.passed, "failure_reason": run.failure_reason,
                    "oos_metrics": run.oos_metrics_json, "evaluation_scope": run.evaluation_scope,
                }
                for run in runs
            ],
            "candidate": candidate_payload,
            "shadow_metrics": shadow_metrics,
            "experiences": [
                {"symbol": item.symbol, "pnl_pct": float(item.pnl_pct or 0), "exit_reason": item.exit_reason}
                for item in experiences
            ],
            "live_learnable_params": live_snapshot,
            "live_params_source": "DEFAULT_PARAMS" if live is None else "current_live",
            "source_backtest_run_id": runs[0].id if runs else None,
            "source_candidate_id": source_candidate_id,
        }

    def _parse_llm_json(self, raw_text: str) -> dict[str, Any]:
        text = (raw_text or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.startswith("json"):
                text = text[4:]
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ServiceException("提案 JSON 无法解析", error_code=ErrorCode.VALIDATION_ERROR) from exc
        if not isinstance(payload, dict):
            raise ServiceException("提案必须是 JSON 对象", error_code=ErrorCode.VALIDATION_ERROR)
        if contains_self_eval(payload):
            raise ServiceException(
                "提案包含模型自评或晋级控制键",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "self_eval_forbidden"},
            )
        return payload

    def propose_version(
        self, *, agent_id: int, trading_mode: str, user_id: int, candidate_id: int | None = None,
        focus: str | None = None, timeout_s: int = 30,
    ) -> dict[str, Any]:
        if self._llm is None:
            raise ServiceException("LLM 未配置", error_code=ErrorCode.VALIDATION_ERROR)
        if focus is not None and len(focus) > 500:
            raise ServiceException("focus 最长 500 字", error_code=ErrorCode.VALIDATION_ERROR)
        evidence = self._collect_evidence(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id, candidate_id=candidate_id)
        user_prompt = json.dumps({"focus": focus or "", "evidence": evidence}, ensure_ascii=False, default=str)
        try:
            llm_result = self._llm.complete(system=_PROPOSAL_SYSTEM, user=user_prompt, max_tokens=1200, timeout_s=timeout_s)
        except LLMTimeout as exc:
            raise ServiceException("提案生成超时", error_code=ErrorCode.VALIDATION_ERROR) from exc
        payload = self._parse_llm_json(llm_result.raw_text)
        spec = validate_and_normalize_spec(payload.get("proposed_spec") or {})
        params = validate_proposal_params(payload.get("proposed_params") or {})
        version = self._session.get(TradingAgentVersion, evidence["base_version"]["id"])
        base_spec = spec_from_version(version)
        agent = self._agents.get_agent(agent_id=agent_id, trading_mode=trading_mode, user_id=user_id)
        base_spec["name"] = agent.name
        spec_diff = compute_diff(base_spec, spec)
        live = ParameterVersionService(self._session).current_live(trading_mode)
        baseline_params = snapshot_learnable_params(live_version=live)
        row = TradingAgentProposal(
            trading_mode=trading_mode,
            owner_user_id=user_id,
            agent_id=agent_id,
            base_version_id=int(evidence["base_version"]["id"]),
            source_backtest_run_id=evidence.get("source_backtest_run_id"),
            source_candidate_id=evidence.get("source_candidate_id"),
            evidence_snapshot_json=evidence,
            rationale=str(payload.get("rationale") or ""),
            proposed_spec_json=spec,
            spec_diff_json=spec_diff,
            proposed_params_json=params,
            params_diff_json=params_diff(baseline_params, merge_proposal_params(baseline_params, params)),
            status="draft",
            created_by=user_id,
        )
        self._session.add(row)
        self._session.flush()
        self._audit(
            user_id=user_id, action="trading_agent_propose", resource_id=str(row.id),
            before=None, after={"status": "draft", "agent_id": agent_id, "base_version_id": row.base_version_id},
        )
        self._session.commit()
        logger.info("created trading agent proposal proposal_id=%s agent_id=%s user_id=%s", row.id, agent_id, user_id)
        return self.to_read(row)

    def discard(self, *, proposal_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        row = self.get_proposal(proposal_id=proposal_id, trading_mode=trading_mode, user_id=user_id)
        if row.status != "draft":
            raise ServiceException("只有 draft 提案可以丢弃", error_code=ErrorCode.VALIDATION_ERROR)
        row.status = "discarded"
        row.decided_by = user_id
        row.decided_at = datetime.now(tz=timezone.utc)
        self._audit(
            user_id=user_id, action="trading_agent_proposal_discard", resource_id=str(row.id),
            before={"status": "draft"}, after={"status": "discarded"},
        )
        self._session.commit()
        return self.to_read(row)

    def accept(self, *, proposal_id: int, trading_mode: str, user_id: int) -> dict[str, Any]:
        row = self.get_proposal(proposal_id=proposal_id, trading_mode=trading_mode, user_id=user_id)
        if row.status != "draft":
            raise ServiceException("只有 draft 提案可以确认", error_code=ErrorCode.VALIDATION_ERROR)
        agent = self._agents.get_agent(agent_id=row.agent_id, trading_mode=trading_mode, user_id=user_id)
        if agent.current_version_id != row.base_version_id:
            raise ServiceException(
                "提案基准版本已过期，请重新生成",
                error_code=ErrorCode.CONFLICT,
                details={"reason_code": "proposal_stale"},
            )
        spec = validate_and_normalize_spec(row.proposed_spec_json)
        validate_proposal_params(row.proposed_params_json)
        parent_id = agent.current_version_id
        version_no = trading_agent_version_crud.latest_no(self._session, agent_id=agent.id) + 1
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
            source_draft_id=None,
            source_proposal_id=row.id,
        )
        self._session.flush()
        agent.current_version_id = version.id
        agent.name = spec["name"]
        memory_text = str(spec.get("memory") or "").strip()
        if memory_text:
            trading_agent_memory_crud.add(
                self._session, trading_mode=trading_mode, agent_id=agent.id, content=memory_text, created_by=user_id,
            )
        row.status = "accepted"
        row.saved_version_id = version.id
        row.decided_by = user_id
        row.decided_at = datetime.now(tz=timezone.utc)
        self._audit(
            user_id=user_id, action="trading_agent_proposal_accept", resource_id=str(row.id),
            before={"status": "draft"}, after={"status": "accepted", "saved_version_id": version.id},
        )
        self._session.commit()
        logger.info("accepted trading agent proposal proposal_id=%s version_id=%s user_id=%s", row.id, version.id, user_id)
        return {
            "proposal": self.to_read(row),
            "agent_id": agent.id,
            "version_id": version.id,
            "version_no": version.version_no,
            "source_proposal_id": version.source_proposal_id,
        }
