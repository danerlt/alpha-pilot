---
name: alphapilot-backend
description: 后端开发规范。Python 3.12、FastAPI、SQLAlchemy、Alembic 迁移、交易所接入时使用。
---

# 后端开发

权威规范：[`docs/project.md`](../../../docs/project.md)。范围：[`docs/第一阶段范围.md`](../../../docs/第一阶段范围.md)。

## 开发实现说明

### 环境与分层

- Python 3.12，venv 在 `backend/.venv/`，依赖用 `uv add` / `uv sync --extra dev`。
- 导入一律 `src.` 开头。ASGI 入口 `src.app:app`。
- 分层：`controllers` → `services` → `cruds` → `models`。controller 不写业务、不直接访问 crud。
- HTTP、scheduler、CRUD 使用同步 `Session`。

### 数据库与迁移

- 业务表带 `trading_mode`。禁止外键，关系靠业务层 ID。
- schema 变更必须 `alembic -c src/db/alembic.ini revision -m "..."` 生成骨架，再编辑 `upgrade()` / `downgrade()`。禁止手写整份迁移文件。
- 迁移使用 psycopg2 驱动。部署与测试都要能在空库上 `upgrade head`，并重复执行保持幂等。
- 历史问题：迁移默认驱动缺失会导致 Deploy 失败，改驱动时同步检查 `ensure_psycopg2_driver`。

### API

- 统一 `Response[T]` 包。业务异常 HTTP 200 + `success: false`。
- 所有 controller 加 `@api_response()`。
- 契约变更后导出 OpenAPI。

### 交易与交易所

- 现货只做多；永续可开空。自动开仓必须带配置的 `market_type`，省略时不得默默落到 `SPOT`（L-0005）。
- 自动合约单省略杠杆时使用默认杠杆：加密货币 3x、股票代币 2x，不得落到 1x（L-0005）。
- 合约行情走合约接口，不走现货 ticker（L-0005）。
- 合约保证金映射以交易所实际值为准。全仓若交易所返回 `CROSSED`，按仓库现有映射处理，不要另造枚举。
- 下单幂等：`trace_id = SHA256(decision_id:symbol:action)`。
- 平仓单先返回未完全成交、之后才成交时，必须继续更新持仓（L-0005）。

### 测试

- 先写能失败的测试，再写实现。
- 前置：`make deps-up`。
- `make test-unit` / `make test`。动了契约就跑 `python scripts/check_openapi_contract.py`。

## 独立质检核验清单

- [ ] 导入、分层、同步 Session 符合 `docs/project.md`
- [ ] 迁移由 alembic 生成，空库可升级，重复 upgrade 不失败
- [ ] 新查询带 `trading_mode`
- [ ] 自动开仓带 `market_type` 与默认杠杆
- [ ] 合约行情、保证金模式、杠杆上限与第一阶段规则一致
- [ ] OpenAPI 已更新
- [ ] 相关 pytest 实际跑过并留下输出
- [ ] 未削弱硬风控、幂等或 LLM 回退 HOLD
