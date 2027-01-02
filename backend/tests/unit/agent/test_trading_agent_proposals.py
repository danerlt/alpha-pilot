"""Issue #26: LLM 提案链路、过期拒绝、live 快照叠加与隔离。"""
from __future__ import annotations

import json
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.core.llm.client import LLMResult
from src.models import Base
from src.models.lab_candidate import LabCandidate
from src.models.trading_agent import TradingAgent, TradingAgentVersion
from src.services.agent.trading_agent_proposal_service import TradingAgentProposalService
from src.services.agent.trading_agent_service import TradingAgentService
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.whitelist import DEFAULT_PARAMS
from tests.unit.agent.test_trading_agent_builder import VALID_SPEC, _save_first_version


class _SeqLLM:
    provider = "mock"

    def __init__(self, responses: list[str]):
        self._responses = list(responses)

    def complete(self, *, system, user, max_tokens=1024, timeout_s=30) -> LLMResult:
        return LLMResult(raw_text=self._responses.pop(0), provider="mock")


@pytest.fixture
def session():
    engine = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _proposal_json(**kw) -> str:
    payload = {
        "rationale": "根据回放证据收紧止损倍数。",
        "proposed_spec": {**VALID_SPEC, "thesis": "回撤后确认再提高关注。"},
        "proposed_params": {"sl_mult": 1.2},
    }
    payload.update(kw)
    return json.dumps(payload, ensure_ascii=False)


def test_propose_accept_writes_source_proposal_id_and_submit_applies_params(session):
    saved = _save_first_version(session)
    ParameterVersionService(session).apply(
        trading_mode="testnet", slot="live",
        params={**DEFAULT_PARAMS, "size_scale": 0.6, "sl_mult": 1.0},
        candidate_id=None, change_type="lab_live", trigger_source="test",
        approved_by="1", reason="seed live",
    )
    session.commit()
    svc = TradingAgentProposalService(session, _SeqLLM([_proposal_json()]))
    proposal = svc.propose_version(agent_id=saved["agent_id"], trading_mode="testnet", user_id=1)
    assert proposal["status"] == "draft"
    assert proposal["evaluation_scope"] == "params_only_prompt_not_replayed"
    accepted = svc.accept(proposal_id=proposal["id"], trading_mode="testnet", user_id=1)
    version = session.get(TradingAgentVersion, accepted["version_id"])
    assert version.source_proposal_id == proposal["id"]
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=version.id, trading_mode="testnet", user_id=1,
    )
    row = session.get(LabCandidate, detail["id"])
    assert row.params_json["size_scale"] == 0.6
    assert row.params_json["sl_mult"] == 1.2
    assert "prompt" not in row.params_json
    assert "thesis" not in row.params_json
    assert "memory" not in row.params_json
    assert "capital_quota" not in row.params_json
    assert detail["history_result"]["evaluation_scope"] == "params_only_prompt_not_replayed"


def test_accept_stale_proposal_returns_conflict(session):
    saved = _save_first_version(session)
    svc = TradingAgentProposalService(session, _SeqLLM([_proposal_json()]))
    proposal = svc.propose_version(agent_id=saved["agent_id"], trading_mode="testnet", user_id=1)
    agent = session.get(TradingAgent, saved["agent_id"])
    # 期间保存了更新的当前版本
    agent.current_version_id = saved["version_id"] + 99
    session.commit()
    with pytest.raises(ServiceException) as ei:
        svc.accept(proposal_id=proposal["id"], trading_mode="testnet", user_id=1)
    assert ei.value.error_code == ErrorCode.CONFLICT
    assert ei.value.details["reason_code"] == "proposal_stale"


def test_proposal_rejects_self_eval_and_foreign_user(session):
    saved = _save_first_version(session)
    bad = json.dumps({
        "rationale": "自评",
        "proposed_spec": VALID_SPEC,
        "proposed_params": {"sl_mult": 1.1},
        "passed": True,
    })
    svc = TradingAgentProposalService(session, _SeqLLM([bad]))
    with pytest.raises(ServiceException):
        svc.propose_version(agent_id=saved["agent_id"], trading_mode="testnet", user_id=1)
    svc2 = TradingAgentProposalService(session, _SeqLLM([_proposal_json()]))
    proposal = svc2.propose_version(agent_id=saved["agent_id"], trading_mode="testnet", user_id=1)
    with pytest.raises(ServiceException) as ei:
        svc2.get_proposal(proposal_id=proposal["id"], trading_mode="testnet", user_id=2)
    assert ei.value.error_code == ErrorCode.NOT_FOUND
    with pytest.raises(ServiceException) as ei2:
        TradingAgentProposalService(session).list_proposals(agent_id=saved["agent_id"], trading_mode="mainnet", user_id=1)
    assert ei2.value.error_code == ErrorCode.NOT_FOUND


def test_propose_rejects_foreign_agent_candidate(session):
    saved_a = _save_first_version(session, user_id=1)
    saved_b = _save_first_version(session, user_id=2, spec={**VALID_SPEC, "name": "他人智能体"})
    detail_b = TradingAgentService(session).submit_version_to_lab(
        version_id=saved_b["version_id"], trading_mode="testnet", user_id=2,
    )
    svc = TradingAgentProposalService(session, _SeqLLM([_proposal_json()]))
    with pytest.raises(ServiceException) as ei:
        svc.propose_version(
            agent_id=saved_a["agent_id"], trading_mode="testnet", user_id=1, candidate_id=detail_b["id"],
        )
    assert ei.value.error_code == ErrorCode.NOT_FOUND


def test_submit_lab_without_live_uses_default_params(session):
    saved = _save_first_version(session)
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=saved["version_id"], trading_mode="testnet", user_id=1,
    )
    row = session.get(LabCandidate, detail["id"])
    assert row.params_json["size_scale"] == DEFAULT_PARAMS["size_scale"]
