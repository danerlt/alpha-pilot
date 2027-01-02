---
name: alphapilot-frontend
description: webapp 前端开发规范。只改 webapp/，不改已退役的 frontend/。界面实现时同时阅读仓库内设计系统 Skill。
---

# 前端开发

前端主线是 `webapp/`。`frontend/` 已退役，禁止继续开发。架构见 [`docs/webapp前端架构.md`](../../../docs/webapp前端架构.md)。设计纪律见 [`AlphaPilot Design System/SKILL.md`](../../../AlphaPilot%20Design%20System/SKILL.md) 与 [`AlphaPilot Design System/handoff/`](../../../AlphaPilot%20Design%20System/handoff/)。

## 开发实现说明

### 范围

- 只改 `webapp/`。
- 页面 `webapp/src/pages/`，组件 `webapp/src/components/`，API 在 `webapp/src/api/`。
- 业务请求只走 `services.ts` → `client.ts`。类型优先使用 OpenAPI 生成的 `src/api/generated/schema.d.ts`，wire 映射放在 `wire.ts`。

### 契约对齐

实现前对照冻结契约或后端实际返回，不要只按 mock 实现（C-0001 工程检查）。

- 恢复引擎：`POST /api/commands/resume` 必须发送 `confirmation: "RESUME"`（L-0003）。
- ticker / klines 请求带查询参数 `market_type`；展示按本次请求的市场类型，不因响应缺字段而当成现货（L-0003）。
- 实验室分组指标按后端平铺 `groups[]` 解析；当前版本看 `is_current_live` / `is_current_canary`（L-0010）。
- 减仓路径要覆盖 Reduce-Only 与默认开仓意图的组合（L-0004）。

### 设计纪律

- 色值只用 `--ap-*` token。
- 数字用 JetBrains Mono + tabular-nums。
- violet 仅用于 AI 产物。
- 涨跌色只用于真实数值正负。
- 不用 emoji，图标用 `lucide-react`。
- 危险操作走 `ConfirmDialog`，高危操作加口令确认。
- 现货页不显示合约字段；永续页显示杠杆、保证金、标记价、强平价、资金费率。

### 验证

```bash
cd webapp && npm run typecheck
cd webapp && npm run build
cd webapp && npm test
```

契约变更后先让后端重导 OpenAPI，再 `npm run gen:api`，然后跑 `python scripts/check_openapi_contract.py`。

## 独立质检核验清单

- [ ] 没有改 `frontend/`
- [ ] 请求字段与 OpenAPI 一致，恢复请求含 `confirmation: "RESUME"`
- [ ] 行情展示按请求 `market_type`，不是响应缺省成 SPOT
- [ ] 实验室版本与分组指标按后端字段解析
- [ ] 现货/永续展示符合 WP6
- [ ] 设计 token、确认弹窗、危险操作口令符合设计系统
- [ ] `npm run typecheck` 与 `npm run build` 通过
- [ ] 契约检查脚本通过
