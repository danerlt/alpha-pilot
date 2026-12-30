"""BinanceAdapter 保证金模式：应用层 CROSS 必须映射为币安合约 API 的 CROSSED。"""

from src.core.exchange.binance_adapter import BinanceAdapter, to_binance_margin_type


class _MarginTypeClient:
    """记录 futures_change_margin_type 实际发出的 marginType。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def futures_change_margin_type(self, symbol: str, marginType: str) -> dict[str, object]:
        self.calls.append((symbol, marginType))
        return {"code": 200, "msg": "success"}


def _adapter_with_client(client: _MarginTypeClient) -> BinanceAdapter:
    return BinanceAdapter(
        api_key="k",
        api_secret="s",
        trading_mode="testnet",
        _client_override=client,
    )


def test_to_binance_margin_type_maps_cross_to_crossed():
    assert to_binance_margin_type("CROSS") == "CROSSED"


def test_to_binance_margin_type_keeps_crossed():
    assert to_binance_margin_type("CROSSED") == "CROSSED"


def test_to_binance_margin_type_keeps_isolated():
    assert to_binance_margin_type("ISOLATED") == "ISOLATED"


def test_to_binance_margin_type_normalizes_case_and_whitespace():
    assert to_binance_margin_type(" cross ") == "CROSSED"
    assert to_binance_margin_type("isolated") == "ISOLATED"


def test_set_margin_mode_cross_sends_crossed_to_binance():
    client = _MarginTypeClient()
    _adapter_with_client(client).set_margin_mode("BTCUSDT", "CROSS")
    assert client.calls == [("BTCUSDT", "CROSSED")]


def test_set_margin_mode_crossed_sends_crossed_to_binance():
    client = _MarginTypeClient()
    _adapter_with_client(client).set_margin_mode("BTCUSDT", "CROSSED")
    assert client.calls == [("BTCUSDT", "CROSSED")]


def test_set_margin_mode_isolated_sends_isolated_to_binance():
    client = _MarginTypeClient()
    _adapter_with_client(client).set_margin_mode("ETHUSDT", "ISOLATED")
    assert client.calls == [("ETHUSDT", "ISOLATED")]
