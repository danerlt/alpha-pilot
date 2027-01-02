"""Issue #24 API: 会话、保存、送入实验室与权限。"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.app import app
from src.controllers.dependencies import get_adapter, get_current_user, get_llm_client
from src.core.llm.client import LLMResult
from src.db.session import get_db
from src.models import Base
from tests.unit.agent.test_trading_agent_builder import VALID_SPEC
from tests.unit.execution.test_manual_trade import _StubAdapter


class _SeqLLM:
    provider = "mock"

    def __init__(self, responses):
        self._responses = list(responses)

    def complete(self, *, system, user, max_tokens=1024, timeout_s=30):
        return LLMResult(raw_text=self._responses.pop(0), provider="mock")


@pytest.fixture
def engine():
    eng = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(eng)
    return eng


def _client(engine, *, role="user", user_id=1, llm_responses=None):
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
    app.dependency_overrides[get_adapter] = lambda: _StubAdapter()
    app.dependency_overrides[get_llm_client] = lambda: _SeqLLM(
        llm_responses or [json.dumps({"final": "OK"})]
    )
    return TestClient(app)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.clear()


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for frame in body.split("\n\n"):
        if "event:" not in frame:
            continue
        ev = None
        data = None
        for line in frame.splitlines():
            if line.startswith("event: "):
                ev = line[7:]
            if line.startswith("data: "):
                data = json.loads(line[6:])
        if ev and data is not None:
            events.append((ev, data))
    return events


def test_chat_returns_session_and_draft_event(engine):
    cli = _client(engine, llm_responses=[json.dumps({"final": "草稿如下", "draft": VALID_SPEC})])
    with cli.stream("POST", "/api/agent/chat", json={"message": "生成智能体"}) as r:
        body = "".join(r.iter_text())
    events = _parse_sse(body)
    kinds = [k for k, _ in events]
    assert "draft" in kinds
    done = next(d for k, d in events if k == "done")
    assert done["session_id"]
    session_id = done["session_id"]
    payload = cli.get(f"/api/agent/sessions/{session_id}").json()["data"]
    assert payload["session_id"] == session_id
    assert len(payload["messages"]) == 2


def test_save_and_submit_lab_requires_permission_and_saved_version(engine):
    cli = _client(engine, role="user", llm_responses=[json.dumps({"final": "草稿如下", "draft": VALID_SPEC})])
    with cli.stream("POST", "/api/agent/chat", json={"message": "生成智能体"}) as r:
        events = _parse_sse("".join(r.iter_text()))
    draft_id = next(d for k, d in events if k == "draft")["draft_id"]
    saved = cli.post(f"/api/agent/drafts/{draft_id}/save").json()
    assert saved["success"] is True
    version_id = saved["data"]["version_id"]
    submitted = cli.post(f"/api/agent/trading-agent-versions/{version_id}/submit-lab").json()
    assert submitted["success"] is True
    assert submitted["data"]["stage"] == "QUEUED"
    assert submitted["data"]["agent_version_id"] == version_id

    viewer = _client(engine, role="viewer", user_id=1)
    denied = viewer.post(f"/api/agent/trading-agent-versions/{version_id}/submit-lab").json()
    assert denied["success"] is False


def test_promote_and_rollback_require_approve_permission(engine):
    trader = _client(engine, role="user")
    promote = trader.post("/api/lab/candidates/1/promote", json={"canary_scope": {"symbols": ["BTCUSDT"]}}).json()
    assert promote["code"] == "400004"
    rollback = trader.post("/api/lab/versions/rollback", json={"reason": "x", "slot": "live"}).json()
    assert rollback["code"] == "400004"


def test_legacy_chat_without_session_still_works(engine):
    cli = _client(engine, llm_responses=[json.dumps({"final": "现在一切正常。"})])
    with cli.stream("POST", "/api/agent/chat", json={"message": "风控现在什么状态?"}) as r:
        body = "".join(r.iter_text())
    assert "event: delta" in body
    assert "event: done" in body
    assert "session_id" in body
