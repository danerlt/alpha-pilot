# PR #31 第 2 轮 R2-H1 跨路径止损成交漏扣修复

## 做了什么

- 保护性止损单在 15s 订单同步、定时对账、撤单三条路径上，先走 `settle_protective_order` / `apply_unsettled_sl_fills` 扣减本地仓位，再更新 `Order.filled_quantity`。
- 全额成交或微尘闭仓时清理 `sl_order_id` / `sl_exchange_order_id`。
- 现货剩余名义价值低于 `min_notional` 或 5 USDT 时按微尘闭仓。
- 收紧急停异常单测断言为必须重挂成功。

## 为什么做

第 2 轮复审发现订单同步、对账、撤单会先覆写止损单成交量，导致后续差额结算跳过扣仓，出现持仓虚悬或平仓数量过大。

## 如何验证

- `cd backend && uv run pytest tests/ -q --tb=line`
- `cd backend && uv run ruff check src/ tests/`
- `backend/.venv/bin/python scripts/check_openapi_contract.py`
- `webapp`：`typecheck`、`build`、`npm test`

## 对应 commit

本修复提交推送到 PR #31。
