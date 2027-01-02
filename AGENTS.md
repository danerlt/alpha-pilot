# AlphaPilot Agent 入口

本文件是仓库内 Agent 的统一精简入口。编码前先读本文，再按任务打开对应 Skill。工程细节以 [`docs/project.md`](docs/project.md) 为准，产品范围以 [`docs/第一阶段范围.md`](docs/第一阶段范围.md) 为准。

Claude 会话另读 [`CLAUDE.md`](CLAUDE.md)。协作流程见 [`docs/workflow/自动开发流程.md`](docs/workflow/自动开发流程.md)。

## 项目范围文档

| 文档 | 用途 |
|------|------|
| [docs/第一阶段范围.md](docs/第一阶段范围.md) | 现行产品范围与已确认规则 |
| [docs/project.md](docs/project.md) | 工程宪法：结构、命名、分层、API 契约、异常、测试、Git |
| [docs/webapp前端架构.md](docs/webapp前端架构.md) | 前端主线与前后端对接契约 |
| [docs/总体架构.md](docs/总体架构.md) | 系统平面、数据流、演进路线 |
| [docs/workflow/自动开发流程.md](docs/workflow/自动开发流程.md) | 4-Bot 风险分级流程 |
| [docs/workflow/团队自进化.md](docs/workflow/团队自进化.md) | 教训、候选、试用、沉淀规则 |
| [docs/workflow/evolution/](docs/workflow/evolution/README.md) | L-0001～L-0010、C-0001 登记 |
| [docs/testnet验收手册.md](docs/testnet验收手册.md) | testnet 验收清单 |
| [docs/本地启动指南.md](docs/本地启动指南.md) | 本地全栈启动 |

旧文档若仍写「仅现货做多」或「仅数字货币」，以 `docs/第一阶段范围.md` 为准。

## 目录地图

```text
alpha-pilot/
├── AGENTS.md                      # 本入口
├── CLAUDE.md                      # Claude 特有补充
├── .agents/skills/                # 按需技能
├── backend/                       # FastAPI 后端（Python 3.12，导入一律 src. 开头）
│   ├── src/                       # controllers / services / cruds / models / core / db
│   ├── scripts/                   # start_api / start_scheduler / export_openapi
│   └── tests/                     # unit + api + integration
├── webapp/                        # 前端主线：Vite + React 18 + TypeScript
├── frontend/                      # Next.js 旧前端，已退役，禁止继续开发
├── AlphaPilot Design System/      # 设计 token、组件预览、handoff
├── docker/                        # compose 与 nginx
├── scripts/                       # 部署脚本与契约检查
└── docs/                          # 范围、宪法、流程、验收、worklog
```

- 前端只改 `webapp/`。`frontend/` 冻结退役，不要在其中加功能或修业务。
- 后端 ASGI 入口是 `src.app:app`。
- 设计系统 Skill 在 [`AlphaPilot Design System/SKILL.md`](AlphaPilot%20Design%20System/SKILL.md)。

## 常用命令

```bash
# 依赖栈：PostgreSQL 5442 + Redis 6389
make deps-up

# 后端
cd backend && uv venv --seed --python 3.12 && uv sync --extra dev
make upgrade-db
make test-unit
make test
make lint

# 前端主线
cd webapp && npm ci
cd webapp && npm run typecheck
cd webapp && npm run build
cd webapp && npm test

# OpenAPI 契约
cd backend && ALPHAPILOT_SKIP_SECRET_VALIDATION=1 uv run python scripts/export_openapi.py
cd webapp && npm run gen:api
python scripts/check_openapi_contract.py
```

全新环境先 `make deps-up`，再装后端与 `webapp/` 依赖。不要改 `frontend/` 来“顺便”修前端。

## 不可逾越的交易与风控红线

1. **硬风控不可绕过。** 日亏损熔断、连续亏损、仓位上限、单笔风险、止损必填、杠杆上限、资金费率开仓限制等，AI 与人工覆盖都不能突破。LLM 失败、缺止损或非法动作一律回退 `HOLD`。
2. **`trading_mode` 隔离。** 业务表与业务查询必须带 `trading_mode`（`testnet` / `mainnet`）。跨模式读写视为缺陷。
3. **审计可追溯。** 下单、急停、恢复、硬风控阈值变更、策略晋级都必须能追到操作者、前后值与时间。
4. **策略升级人工审批。** 候选策略只能按 `QUEUED → SHADOW → CANARY → LIVE` 推进，每一步晋级需要人工确认，不能由开发 Agent 或交易 Agent 自行切到 LIVE。
5. **急停后只允许人工恢复。** 急停撤销全部挂单；恢复必须二次确认并写审计。
6. **密钥与本机路径不入库。** 只改 `example.env` 与代码默认值。禁止把个人路径、Bot 标识、密码、密钥或真实 env 写入仓库。

第一阶段范围：币安上的加密货币、美股代币、港股代币；现货与永续都做。合约允许开空，现货只做多。合约逐仓。加密货币合约杠杆上限 5x、默认 3x；代币合约上限 3x、默认 2x。实际杠杆取系统上限与交易所档位上限的较小者。

## 按需技能索引

需要时再打开对应 Skill，不要一次读完全部。

| Skill | 何时打开 |
|-------|----------|
| [alphapilot-control](.agents/skills/alphapilot-control/SKILL.md) | 总控：分级、派单、核对质检 SHA、合并 `dev`、升级人工审批 |
| [alphapilot-product-spec](.agents/skills/alphapilot-product-spec/SKILL.md) | 写需求、范围边界与验收标准 |
| [alphapilot-architecture-contract](.agents/skills/alphapilot-architecture-contract/SKILL.md) | 多资产模型、OpenAPI、前后端字段对齐 |
| [alphapilot-backend](.agents/skills/alphapilot-backend/SKILL.md) | 后端实现、迁移、交易所接入 |
| [alphapilot-frontend](.agents/skills/alphapilot-frontend/SKILL.md) | `webapp/` 开发 |
| [alphapilot-quant-backtest](.agents/skills/alphapilot-quant-backtest/SKILL.md) | 回测证据生成与独立复核 |
| [alphapilot-risk-review](.agents/skills/alphapilot-risk-review/SKILL.md) | 独立质检专用风控清单 |
| [alphapilot-test-deploy](.agents/skills/alphapilot-test-deploy/SKILL.md) | TDD、回归、testnet、迁移与部署前检查 |
| [alphapilot-self-evolution](.agents/skills/alphapilot-self-evolution/SKILL.md) | 教训台账、回归、候选沉淀、回滚点 |

开发实现说明与独立质检核验清单分开写在各 Skill 内。开发不得改写验收标准；质检不得替开发改实现来“凑通过”。
