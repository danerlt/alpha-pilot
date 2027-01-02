# 2027-01-02 Issue #30 首次启动向导、对账、浮亏风控与交易所止损单

## 做了什么

按冻结方案落地 Issue #30：首次启动向导、持仓/挂单对账、未实现盈亏硬风控、交易所端保护性止损单，以及 `webapp/` 对应页面。

## 为什么做

核心主线第 3 步，补齐上线前启动引导与实盘安全护栏。

## 如何验证

- 后端 `pytest tests/`：929 passed, 2 skipped
- `ruff check src/ tests/` 通过
- Alembic `upgrade head` / 重复 upgrade / `downgrade 4a6d3cd1d813` / 再 `upgrade head` 通过
- OpenAPI 导出与 `scripts/check_openapi_contract.py` 通过
- `webapp` typecheck / build / vitest 84 passed

## 对应提交

见本分支后续 commit。
