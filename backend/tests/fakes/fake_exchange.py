"""确定性离线 FakeExchangeAdapter，覆盖故障注入。"""
from __future__ import annotations

from src.core.exchange.simulated_adapter import SimulatedAdapter


class FakeExchangeAdapter(SimulatedAdapter):
    """测试专用别名：零外网、可注入 -2010/-2011/-2021/-4061/-1013 等故障。"""

    def inject_submit_error(self, message: str) -> None:
        self._next_error = message

    def submit_order(self, request, *, retry_on_transient: bool = True):
        err = getattr(self, "_next_error", None)
        if err:
            self._next_error = None
            from src.core.exchange.retry import PermanentExchangeError
            raise PermanentExchangeError(err)
        return super().submit_order(request, retry_on_transient=retry_on_transient)
