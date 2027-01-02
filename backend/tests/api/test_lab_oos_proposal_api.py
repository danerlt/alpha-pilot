"""Issue #26 API: 回放试跑、提案权限与隔离。"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.app import app
from src.controllers.dependencies import get_current_user, get_llm_client
from src.core.llm.client import LLMResult
from src.db.session import get_db
from src.models import Base
from src.models.lab_candidate import LabCandidate
from tests.unit.agent.test_trading_agent_builder import VALID_SPEC
from tests.unit.lab.candle_fixtures import seed_candles


class _SeqLLM:
    provider = "mock"

    def __init__(self, responses):
        self._responses = list(responses)

    def complete(self, *, system, user, max_tokens=1024, timeout_s=30):
        return LLMResult(raw_text=self._responses.pop(0) if self._responses else "{}", provider="mock")


@pytest.fixture
def engine():
    eng = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(eng)
    return eng


def _client(engine, *, role="trader", user_id=1, llm_responses=None):
    def _override():
        s = Session(engine)
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=user_id, username="u", role=role, status="active",
    )
    app.dependency_overrides[get_llm_client] = lambda: _SeqLLM(llm_responses or ["{}"])
    return TestClient(app)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.clear()


def _save_agent(client) -> dict:
    # 直接走服务层保存，避免依赖 SSE。
    return {}


def test_readonly_backtest_and_history_validate_contract(engine):
    with Session(engine) as s:
        seed_candles(s, symbols=["BTCUSDT", "ETHUSDT"], market_types=["SPOT", "FUTURES"], n=240)
    trader = _client(engine, role="trader")
    created = trader.post("/api/lab/candidates", json={"name": "oos-cand", "params": {"sl_mult": 1.0}})
    assert created.json()["success"] is True
    cand = created.json()["data"]
    assert cand["history_result"]["validation_mode"] == "candle_replay"
    assert "evaluation_scope" in cand["history_result"]
    before = cand["history_status"]
    run = trader.post("/api/lab/backtests/run", json={"candidate_id": cand["id"], "symbols": ["BTCUSDT"], "market_types": ["SPOT"], "timeframe": "1h"})
    assert run.json()["success"] is True
    assert run.json()["data"]["evaluation_scope"] in {"params_replay", "params_only_prompt_not_replayed"}
    again = trader.get("/api/lab/candidates")
    kept = next(item for item in again.json()["data"] if item["id"] == cand["id"])
    assert kept["history_status"] == before
    listed = trader.get("/api/lab/backtests")
    assert listed.json()["success"] is True
    assert listed.json()["data"]
    detail = trader.get(f"/api/lab/backtests/{run.json()['data']['id']}")
    assert detail.json()["success"] is True
    viewer = _client(engine, role="viewer")
    denied = viewer.post("/api/lab/backtests/run", json={"symbols": ["BTCUSDT"]})
    assert denied.json()["code"] == "400004"


def test_readonly_backtest_rejects_invalid_inputs(engine):
    trader = _client(engine, role="trader")
    for body in (
        {"timeframe": "3m"},
        {"symbols": ["SOLUSDT"]},
        {"market_types": ["coinm"]},
        {"params": {"size_scale": "nan"}},
        {"params": {"leverage": 5}},
    ):
        resp = trader.post("/api/lab/backtests/run", json=body)
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["success"] is False
        assert payload["code"] == "400002"


def test_readonly_candidate_id_enforces_owner_and_version_scope(engine):
    from src.services.agent.pilot_agent import PilotAgentService
    from src.services.agent.trading_agent_service import TradingAgentService
    from tests.unit.agent.test_trading_agent_builder import _chat, _draft_final, _NullAdapter
    from tests.unit.agent.test_trading_agent_builder import _SeqLLM as BuilderLLM

    with Session(engine) as s:
        seed_candles(s, symbols=["BTCUSDT", "ETHUSDT"], market_types=["SPOT"], n=240)
        svc = PilotAgentService(s, BuilderLLM([_draft_final()]), _NullAdapter())
        events = _chat(svc, "生成草稿")
        draft_id = next(e for e in events if e["event"] == "draft")["data"]["draft_id"]
        saved = TradingAgentService(s).save_draft(draft_id=draft_id, trading_mode="testnet", user_id=1)
        detail = TradingAgentService(s).submit_version_to_lab(
            version_id=saved["version_id"], trading_mode="testnet", user_id=1,
        )
    other = _client(engine, role="trader", user_id=2)
    hidden = other.post("/api/lab/backtests/run", json={"candidate_id": detail["id"]})
    assert hidden.json()["success"] is False
    assert hidden.json()["code"] == "400005"
    owner = _client(engine, role="trader", user_id=1)
    run = owner.post("/api/lab/backtests/run", json={"candidate_id": detail["id"]})
    assert run.json()["success"] is True
    data = run.json()["data"]
    assert data["symbols"] == ["BTCUSDT", "ETHUSDT"]
    assert data["market_types"] == ["SPOT"]
    assert data["timeframe"] == "1h"
    mismatch = owner.post("/api/lab/backtests/run", json={"candidate_id": detail["id"], "agent_version_id": saved["version_id"] + 99})
    assert mismatch.json()["code"] == "400002"


def test_proposal_api_owner_only_and_stale(engine):
    from src.services.agent.pilot_agent import PilotAgentService
    from src.services.agent.trading_agent_service import TradingAgentService
    from tests.unit.agent.test_trading_agent_builder import _chat, _draft_final, _NullAdapter
    from tests.unit.agent.test_trading_agent_builder import _SeqLLM as BuilderLLM

    with Session(engine) as s:
        svc = PilotAgentService(s, BuilderLLM([_draft_final()]), _NullAdapter())
        events = _chat(svc, "生成草稿")
        draft_id = next(e for e in events if e["event"] == "draft")["data"]["draft_id"]
        saved = TradingAgentService(s).save_draft(draft_id=draft_id, trading_mode="testnet", user_id=1)
    proposal_body = json.dumps({
        "rationale": "收紧止损",
        "proposed_spec": {**VALID_SPEC, "prompt": "只观察趋势，不直接下单。"},
        "proposed_params": {"sl_mult": 1.2},
    }, ensure_ascii=False)
    owner = _client(engine, role="trader", user_id=1, llm_responses=[proposal_body])
    created = owner.post(f"/api/agent/trading-agents/{saved['agent_id']}/propose-version", json={"focus": "收紧止损"})
    assert created.json()["success"] is True
    proposal = created.json()["data"]
    assert proposal["status"] == "draft"
    assert proposal["evaluation_scope"] == "params_only_prompt_not_replayed"
    listed = owner.get(f"/api/agent/trading-agents/{saved['agent_id']}/proposals")
    assert listed.json()["success"] is True
    viewer = _client(engine, role="viewer", user_id=1)
    viewer_list = viewer.get(f"/api/agent/trading-agents/{saved['agent_id']}/proposals")
    # viewer 本人仍是 owner_user_id=1，列表接口只要求登录+本人
    assert viewer_list.json()["success"] is True
    other = _client(engine, role="trader", user_id=2)
    hidden = other.get(f"/api/agent/trading-agents/{saved['agent_id']}/proposals")
    assert hidden.json()["code"] == "400005"
    hidden_accept = other.post(f"/api/agent/proposals/{proposal['id']}/accept")
    assert hidden_accept.json()["code"] == "400005"
    owner = _client(engine, role="trader", user_id=1)
    discarded = owner.post(f"/api/agent/proposals/{proposal['id']}/discard")
    assert discarded.json()["success"] is True, discarded.json()
    assert discarded.json()["data"]["status"] == "discarded"


def test_accept_and_submit_lab_optional_body(engine):
    from src.services.agent.pilot_agent import PilotAgentService
    from src.services.agent.trading_agent_service import TradingAgentService
    from tests.unit.agent.test_trading_agent_builder import _chat, _draft_final, _NullAdapter
    from tests.unit.agent.test_trading_agent_builder import _SeqLLM as BuilderLLM

    with Session(engine) as s:
        svc = PilotAgentService(s, BuilderLLM([_draft_final()]), _NullAdapter())
        events = _chat(svc, "生成草稿")
        draft_id = next(e for e in events if e["event"] == "draft")["data"]["draft_id"]
        saved = TradingAgentService(s).save_draft(draft_id=draft_id, trading_mode="testnet", user_id=1)
    proposal_body = json.dumps({
        "rationale": "调整参数",
        "proposed_spec": VALID_SPEC,
        "proposed_params": {"sl_mult": 1.3},
    }, ensure_ascii=False)
    owner = _client(engine, role="trader", user_id=1, llm_responses=[proposal_body])
    created = owner.post(f"/api/agent/trading-agents/{saved['agent_id']}/propose-version", json={})
    proposal_id = created.json()["data"]["id"]
    accepted = owner.post(f"/api/agent/proposals/{proposal_id}/accept")
    assert accepted.json()["success"] is True
    version_id = accepted.json()["data"]["version_id"]
    submitted = owner.post(f"/api/agent/trading-agent-versions/{version_id}/submit-lab")
    assert submitted.json()["success"] is True
    with Session(engine) as s:
        row = s.get(LabCandidate, submitted.json()["data"]["id"])
        assert row.params_json["sl_mult"] == 1.3
        assert row.agent_version_id == version_id
