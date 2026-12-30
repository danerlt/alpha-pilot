# 修复 Deploy Dev 迁移 psycopg 缺失与合约全仓 CROSS 映射

日期：2026-12-30
分支：`cursor/fix-psycopg-margin-mode-8682`
基线：`dev` `cfbd6ea`

## 做了什么

1. **数据库迁移驱动**：`DATABASE_URL=postgresql://...`（compose 部署写法）在 SQLAlchemy 2.1 下会被当成 psycopg v3。镜像只装了 `psycopg2-binary`，所以 `Deploy Dev` 在 `[6/7]` 执行 `alembic upgrade head` 时报 `ModuleNotFoundError: No module named 'psycopg'`。
   - 新增 `ensure_psycopg2_driver()`，把未指定驱动的 `postgresql://` / `postgres://` 改写成 `postgresql+psycopg2://`。
   - `db_uri` 与 alembic `env.py` 都走这一层归一，保证只有 psycopg2-binary 时也能迁移。
2. **合约保证金模式**：应用层全仓值是 `CROSS`，币安 USDT-M `marginType` 要求 `CROSSED`。`BinanceAdapter.set_margin_mode` 现在把 `CROSS` / `CROSSED` 都发给币安 `CROSSED`，`ISOLATED` 保持不变。

未改 compose、Dockerfile、依赖清单，也未把项目栈切到 psycopg v3。

## 为什么这样做

- 工程宪法与 `pyproject.toml` 既定栈是 PostgreSQL + `psycopg2-binary`。
- Docker 构建执行 `uv pip install --system -e ".[dev]"`，不锁 `uv.lock`，会装到 SQLAlchemy 2.1；2.1 把 `postgresql://` 默认驱动从 psycopg2 改成了 psycopg。
- 在 URL 上显式写 `+psycopg2` 与现有测试库、`db_uri` 拼接结果一致，SQLAlchemy 2.0 / 2.1 都能工作。

## 如何验证

- 复现：独立环境安装 `sqlalchemy==2.1.0` + `psycopg2-binary==2.9.13`、不装 `psycopg` 时，`create_engine("postgresql://...")` 报 `No module named 'psycopg'`；改成 `postgresql+psycopg2://` 后 dialect 为 `psycopg2`。
- 修复后：`DATABASE_URL=postgresql://alphapilot:alphapilot@127.0.0.1:5442/alphapilot_alembic_check` 下，`alembic -c src/db/alembic.ini upgrade head` 在 SQLAlchemy 2.0.48 与 2.1.0 均升到 `f21b3c4d5e60 (head)`。
- `pytest tests/unit tests/api`：801 passed。
- 新增单测：`tests/unit/test_psycopg2_driver.py`、`tests/unit/execution/test_binance_margin_mode.py`。

## 对应提交

- `968e9a0188ab56117a1d03f037d372bb2e8882c5` fix: 修复迁移默认 psycopg 驱动与合约全仓 CROSSED 映射
