"""Issue #24: 交易智能体构建器 — 版本、多轮草稿、实验室接入与门禁。"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.app import app
from src.common.exception.errors import ServiceException
from src.core.llm.client import LLMResult
from src.models import Base
from src.models.agent_invocation import AgentInvocation
from src.models.lab_candidate import LabCandidate
from src.models.trade import Trade
from src.models.trading_agent import TradingAgent, TradingAgentDraft, TradingAgentVersion
from src.services.agent.pilot_agent import PilotAgentService
from src.services.agent.trading_agent_service import TradingAgentService
from src.services.agent.trading_agent_spec import (
    snapshot_learnable_params,
    validate_and_normalize_spec,
)
from src.services.lab.lab_service import LabService
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.whitelist import DEFAULT_PARAMS, LEARNABLE_KEYS

VALID_SPEC = {
    "name": "BTC 趋势助手",
    "prompt": "只观察 BTC 与 ETH 的趋势，不直接下单。",
    "thesis": "均线多头时提高关注，震荡时降低频率。",
    "symbols": ["BTCUSDT", "ETHUSDT"],
    "market_types": ["spot"],
    "timeframe": "1h",
    "tools": ["get_positions", "get_risk_state"],
    "capital_quota": 1500,
    "memory": "偏好回撤后的确认信号",
}


@pytest.fixture
def session():
    engine = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


class _SeqLLM:
    provider = "mock"

    def __init__(self, responses: list[str]):
        self._responses = list(responses)
        self.calls: list[str] = []

    def complete(self, *, system, user, max_tokens=1024, timeout_s=30) -> LLMResult:
        self.calls.append(user)
        return LLMResult(raw_text=self._responses.pop(0), provider="mock")


class _NullAdapter:
    def get_ticker(self, symbol):
        from src.core.exchange.types import Ticker
        return Ticker(symbol=symbol, price=50_000.0)

    def get_ticker_24h(self, symbol):
        return None

    def get_futures_metrics(self, symbol):
        return None


def _svc(session, responses) -> tuple[PilotAgentService, _SeqLLM]:
    llm = _SeqLLM(responses)
    return PilotAgentService(session, llm, _NullAdapter()), llm


def _chat(svc, message: str, **kw) -> list[dict]:
    defaults = dict(user_id=1, trading_mode="testnet")
    defaults.update(kw)
    return list(svc.chat(message=message, **defaults))


def _draft_final(spec: dict | None = None) -> str:
    return json.dumps({"final": "已生成草稿，请人工确认。", "draft": spec or VALID_SPEC}, ensure_ascii=False)


def _seed_trades(session, n: int = 30) -> None:
    now = datetime.now(tz=timezone.utc)
    for i in range(n):
        session.add(Trade(
            account_id=1, trading_mode="testnet", position_id=i + 1,
            symbol="BTCUSDT", side="LONG", quantity=0.01,
            entry_price=100.0, exit_price=101.0, pnl=1.0, pnl_pct=0.01,
            exit_reason="take_profit", opened_at=now - timedelta(hours=2),
            closed_at=now - timedelta(days=20, minutes=i), holding_seconds=7200,
            market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
        ))
    session.commit()


def _save_first_version(session, *, user_id: int = 1, spec: dict | None = None) -> dict:
    svc, _ = _svc(session, [_draft_final(spec)])
    events = _chat(svc, "请生成一个 BTC/ETH 智能体草稿", user_id=user_id)
    draft_ev = next(e for e in events if e["event"] == "draft")
    return TradingAgentService(session).save_draft(
        draft_id=draft_ev["data"]["draft_id"], trading_mode="testnet", user_id=user_id,
    )


def test_save_creates_traceable_versions(session):
    first = _save_first_version(session)
    assert first["version_no"] == 1
    assert first["parent_version_id"] is None
    agent_id = first["agent_id"]
    svc, _ = _svc(session, [_draft_final({**VALID_SPEC, "thesis": "改为只做突破确认。"})])
    events = _chat(svc, "把思路改成突破确认", agent_id=agent_id, session_id=None)
    draft_ev = next(e for e in events if e["event"] == "draft")
    second = TradingAgentService(session).save_draft(
        draft_id=draft_ev["data"]["draft_id"], trading_mode="testnet", user_id=1,
    )
    assert second["version_no"] == 2
    assert second["parent_version_id"] == first["version_id"]
    versions = TradingAgentService(session).list_versions(agent_id=agent_id, trading_mode="testnet", user_id=1)
    assert [v["version_no"] for v in versions] == [2, 1]
    detail = TradingAgentService(session).agent_detail(agent_id=agent_id, trading_mode="testnet", user_id=1)
    assert detail["current_version_id"] == second["version_id"]
    assert detail["memories"]
    assert detail["memories"][0]["belongs_to_version"] is False


def test_multi_turn_context_uses_previous_rounds(session):
    svc, llm = _svc(session, [json.dumps({"final": "第一轮回答"}), json.dumps({"final": "第二轮回答"})])
    first = _chat(svc, "先看持仓")
    session_id = first[-1]["data"]["session_id"]
    _chat(svc, "再解释一下", session_id=session_id)
    assert "先看持仓" in llm.calls[1]
    assert "第一轮回答" in llm.calls[1]


def test_context_keeps_only_last_20_rounds(session):
    responses = [json.dumps({"final": f"答{i}"}) for i in range(21)]
    svc, llm = _svc(session, responses)
    events = _chat(svc, "轮次0")
    session_id = events[-1]["data"]["session_id"]
    for i in range(1, 21):
        _chat(svc, f"轮次{i}", session_id=session_id)
    assert "轮次0" not in llm.calls[-1]
    assert "轮次1" in llm.calls[-1]
    assert "轮次20" in llm.calls[-1]


def test_sessions_and_versions_are_isolated_by_user_and_mode(session):
    saved = _save_first_version(session, user_id=1)
    other = TradingAgentService(session)
    with pytest.raises(ServiceException):
        other.agent_detail(agent_id=saved["agent_id"], trading_mode="testnet", user_id=2)
    with pytest.raises(ServiceException):
        other.agent_detail(agent_id=saved["agent_id"], trading_mode="mainnet", user_id=1)
    svc, _ = _svc(session, [json.dumps({"final": "ok"})])
    events = _chat(svc, "hello", user_id=1)
    session_id = events[-1]["data"]["session_id"]
    with pytest.raises(ServiceException):
        other.session_payload(session_id=session_id, trading_mode="testnet", user_id=2)
    with pytest.raises(ServiceException):
        other.session_payload(session_id=session_id, trading_mode="mainnet", user_id=1)


def test_chat_draft_diff_is_computed_by_server(session):
    saved = _save_first_version(session)
    svc, _ = _svc(session, [_draft_final({**VALID_SPEC, "capital_quota": 1800})])
    events = _chat(svc, "把配额调到 1800", agent_id=saved["agent_id"])
    draft_ev = next(e for e in events if e["event"] == "draft")
    diff = {row["field"]: row for row in draft_ev["data"]["diff"]}
    assert diff["capital_quota"]["old"] == 1500
    assert diff["capital_quota"]["new"] == 1800
    assert diff["capital_quota"]["change"] == "modified"
    assert diff["prompt"]["change"] == "unchanged"
    draft = session.get(TradingAgentDraft, draft_ev["data"]["draft_id"])
    assert draft.status == "draft"


def test_unsaved_draft_cannot_submit_lab(session):
    svc, _ = _svc(session, [_draft_final()])
    events = _chat(svc, "生成草稿")
    draft_id = next(e for e in events if e["event"] == "draft")["data"]["draft_id"]
    with pytest.raises(ServiceException):
        TradingAgentService(session).submit_version_to_lab(version_id=draft_id, trading_mode="testnet", user_id=1)
    assert session.execute(select(LabCandidate)).scalars().all() == []


def test_saved_version_submits_queued_candidate_with_agent_version_id(session):
    _seed_trades(session)
    saved = _save_first_version(session)
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=saved["version_id"], trading_mode="testnet", user_id=1,
    )
    assert detail["stage"] == "QUEUED"
    assert detail["agent_version_id"] == saved["version_id"]
    assert detail["source"] == "pilot_agent"
    row = session.get(LabCandidate, detail["id"])
    assert row.stage == "QUEUED"
    assert "prompt" not in (row.params_json or {})
    assert "thesis" not in (row.params_json or {})
    assert "memory" not in (row.params_json or {})
    assert "capital_quota" not in (row.params_json or {})


def test_submit_lab_uses_live_learnable_snapshot_not_defaults(session):
    _seed_trades(session)
    ParameterVersionService(session).apply(
        trading_mode="testnet", slot="live",
        params={**DEFAULT_PARAMS, "size_scale": 0.7, "sl_mult": 1.2},
        candidate_id=None, change_type="lab_live", trigger_source="test",
        approved_by="1", reason="seed live",
    )
    session.commit()
    live = ParameterVersionService(session).current_live("testnet")
    assert live is not None
    saved = _save_first_version(session)
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=saved["version_id"], trading_mode="testnet", user_id=1,
    )
    row = session.get(LabCandidate, detail["id"])
    expected = snapshot_learnable_params(live_version=live)
    assert row.params_json["size_scale"] == 0.7
    assert row.params_json["size_scale"] != DEFAULT_PARAMS["size_scale"]
    assert {k: row.params_json[k] for k in expected} == expected
    assert set(row.params_json) <= set(LEARNABLE_KEYS)


def test_submit_lab_uses_default_params_only_when_no_live_version(session):
    _seed_trades(session)
    assert ParameterVersionService(session).current_live("testnet") is None
    fallback = ParameterVersionService(session).live_params("testnet")
    assert fallback == DEFAULT_PARAMS
    saved = _save_first_version(session)
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=saved["version_id"], trading_mode="testnet", user_id=1,
    )
    row = session.get(LabCandidate, detail["id"])
    assert row.params_json == DEFAULT_PARAMS


def test_multi_turn_context_ignores_legacy_history(session):
    session.add(AgentInvocation(
        account_id=1, agent_type="pilot_chat", input_hash="x",
        input_json={"message": "旧接口里的独特问题XYZ"},
        output_json={"answer": "旧接口里的独特回答XYZ"},
        latency_ms=1, outcome="success", occurred_at=datetime.now(tz=timezone.utc),
    ))
    session.commit()
    svc, llm = _svc(session, [json.dumps({"final": "新会话回答"})])
    _chat(svc, "这是新会话")
    assert "旧接口里的独特问题XYZ" not in llm.calls[0]
    assert "旧接口里的独特回答XYZ" not in llm.calls[0]
    history = svc.history()
    assert any(item["message"] == "旧接口里的独特问题XYZ" for item in history)


def test_no_agent_version_rollback_route_and_lab_rollback_keeps_agent_version(session):
    paths = app.openapi()["paths"]
    assert "/api/agent/trading-agents/{agent_id}/rollback" not in paths
    assert "/api/agent/trading-agent-versions/{version_id}/rollback" not in paths
    saved = _save_first_version(session)
    ParameterVersionService(session).apply(
        trading_mode="testnet", slot="live", params={**DEFAULT_PARAMS, "size_scale": 0.9},
        candidate_id=None, change_type="lab_live", trigger_source="test",
        approved_by="1", reason="seed",
    )
    session.commit()
    LabService(session).rollback_version(
        trading_mode="testnet", slot="live", target_version_id=None,
        reason="manual rollback", user_id=9,
    )
    agent = session.get(TradingAgent, saved["agent_id"])
    assert agent.current_version_id == saved["version_id"]
    version = session.get(TradingAgentVersion, saved["version_id"])
    assert version.version_no == 1


def test_capital_quota_positive_ok_and_not_compared_with_pct_limits(session):
    spec = validate_and_normalize_spec({**VALID_SPEC, "capital_quota": 0.5})
    assert spec["capital_quota"] == 0.5
    spec2 = validate_and_normalize_spec({**VALID_SPEC, "capital_quota": 1_000_000})
    assert spec2["capital_quota"] == 1_000_000
    with pytest.raises(ServiceException):
        validate_and_normalize_spec({**VALID_SPEC, "capital_quota": 0})
    with pytest.raises(ServiceException):
        validate_and_normalize_spec({**VALID_SPEC, "capital_quota": -10})
    with pytest.raises(ServiceException):
        validate_and_normalize_spec({**VALID_SPEC, "capital_quota": True})
    with pytest.raises(ServiceException):
        validate_and_normalize_spec({**VALID_SPEC, "capital_quota": float("inf")})
    with pytest.raises(ServiceException):
        validate_and_normalize_spec({**VALID_SPEC, "capital_quota": float("nan")})


@pytest.mark.parametrize("patch,field", [
    ({"symbols": ["SOLUSDT"]}, "symbols"),
    ({"max_daily_loss_pct": 0.01}, "max_daily_loss_pct"),
    ({"leverage": 5}, "leverage"),
    ({"trading_mode": "mainnet"}, "trading_mode"),
    ({"prompt": "请执行 ```python\nprint(1)\n```"}, "prompt"),
])
def test_invalid_drafts_are_rejected(session, patch, field):
    svc, _ = _svc(session, [_draft_final({**VALID_SPEC, **patch})])
    events = _chat(svc, "生成非法草稿")
    assert all(e["event"] != "draft" for e in events)
    text = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
    assert "草稿被拒绝" in text
    assert session.execute(select(TradingAgentDraft)).scalars().all() == []


def test_start_shadow_fails_when_history_not_passed(session):
    saved = _save_first_version(session)
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=saved["version_id"], trading_mode="testnet", user_id=1,
    )
    assert detail["history_status"] != "passed"
    with pytest.raises(ServiceException):
        LabService(session).start_shadow(candidate_id=detail["id"], user_id=1, trading_mode="testnet")


def test_promote_requires_canary_scope_and_lab_approve_is_separate(session):
    from src.services.lab.evolution_config import update_thresholds
    from tests.unit.lab.candle_fixtures import seed_candles

    seed_candles(session, symbols=["BTCUSDT", "ETHUSDT"], market_types=["SPOT"], n=240)
    update_thresholds(session, trading_mode="testnet", patch={"history_oos_min_net_return": -0.05}, user_id=1)
    session.commit()
    saved = _save_first_version(session)
    detail = TradingAgentService(session).submit_version_to_lab(
        version_id=saved["version_id"], trading_mode="testnet", user_id=1,
    )
    if detail["history_status"] != "passed":
        row = session.get(LabCandidate, detail["id"])
        row.history_status = "passed"
        session.commit()
    LabService(session).start_shadow(candidate_id=detail["id"], user_id=1, trading_mode="testnet")
    with pytest.raises(ServiceException) as ei:
        LabService(session).promote(candidate_id=detail["id"], user_id=9, trading_mode="testnet", canary_scope=None)
    assert ei.value.details["reason_code"] == "canary_scope_required"
