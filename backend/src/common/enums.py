from enum import Enum


class TradingMode(str, Enum):
    TESTNET = "testnet"
    MAINNET = "mainnet"


class UserRole(str, Enum):
    USER = "user"  # legacy, 权限矩阵按 trader 解释 (P4 RBAC 过渡)
    ADMIN = "admin"
    OWNER = "owner"
    TRADER = "trader"
    VIEWER = "viewer"


class UserStatus(str, Enum):
    ACTIVE = "active"
    DISABLED = "disabled"
    PENDING = "pending"  # 注册待批准 (handoff 3.7)


class Action(str, Enum):
    OPEN_LONG = "OPEN_LONG"
    CLOSE_LONG = "CLOSE_LONG"
    OPEN_SHORT = "OPEN_SHORT"
    CLOSE_SHORT = "CLOSE_SHORT"
    HOLD = "HOLD"


class AssetClass(str, Enum):
    CRYPTO = "CRYPTO"
    US_STOCK_TOKEN = "US_STOCK_TOKEN"
    HK_STOCK_TOKEN = "HK_STOCK_TOKEN"


class MarketType(str, Enum):
    SPOT = "SPOT"
    USDM_PERP = "USDM_PERP"
    USDM_DELIVERY = "USDM_DELIVERY"


class PositionSide(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class OrderIntent(str, Enum):
    OPEN_LONG = "OPEN_LONG"
    CLOSE_LONG = "CLOSE_LONG"
    OPEN_SHORT = "OPEN_SHORT"
    CLOSE_SHORT = "CLOSE_SHORT"
    REDUCE = "REDUCE"


class MarginMode(str, Enum):
    ISOLATED = "ISOLATED"
    CROSS = "CROSS"


class SymbolStatus(str, Enum):
    TRADING = "TRADING"
    HALT = "HALT"
    DELISTING = "DELISTING"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    UNKNOWN = "UNKNOWN"


class CorporateAction(str, Enum):
    NONE = "NONE"
    SUSPENSION = "SUSPENSION"
    SPLIT = "SPLIT"
    DELIST = "DELIST"


class CloseState(str, Enum):
    PENDING_CLOSE = "pending_close"


class EntryType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class StrategyMode(str, Enum):
    TREND_FOLLOWING = "trend_following"
    BREAKOUT = "breakout"
    OBSERVATION = "observation"


class RegimeType(str, Enum):
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    CHAOTIC = "chaotic"


class GuardResult(str, Enum):
    PASS = "PASS"
    REJECT = "REJECT"
    DEGRADE = "DEGRADE"


class OrderStatus(str, Enum):
    PENDING = "pending"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    FAILED = "failed"


class PositionStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"


class TradeExitReason(str, Enum):
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    AI_CLOSE = "ai_close"
    MANUAL_CLOSE = "manual_close"
    CIRCUIT_BREAKER = "circuit_breaker"
    PARTIAL = "partial"
