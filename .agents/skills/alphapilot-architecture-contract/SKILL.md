---
name: alphapilot-architecture-contract
description: 多资产模型、OpenAPI 契约与前后端类型对齐。方案冻结、契约变更、字段核对时使用。吸收 L-0001、L-0003、L-0007、L-0010 与隔离中的 C-0001。
---

# 架构契约

工程契约见 [`docs/project.md`](../../../docs/project.md) 第 6 节。前端主线契约见 [`docs/webapp前端架构.md`](../../../docs/webapp前端架构.md)。导出脚本是 `backend/scripts/export_openapi.py`，前端类型由 `webapp` 的 `npm run gen:api` 生成。

## 开发实现说明

### 多资产模型

同一 `symbol` 可以同时存在现货和永续。请求必须能区分 `market_type`：`SPOT` / `USDM_PERP` / `USDM_DELIVERY`。省略 `market_type` 时的行为必须在契约里写明，禁止前后端各自默认。

订单、成交、持仓需要的字段包括：`market_type`、`position_side`、`reduce_only`、`intent`、`leverage`。列表接口要写清返回哪些字段、能否按 `market_type` 筛选。

待平仓状态字段名必须前后一致。历史教训 L-0001：模型写 `reduce_pending` / `close_reason`，接口写 `close_state`，并行开发会对不上。

所有新增查询、急停、自动平仓必须按 `trading_mode` 过滤。历史教训 L-0006：任务查询漏了 `trading_mode`。

### OpenAPI

- 路由提供稳定且唯一的 `operation_id`。
- 响应 `data` 使用具体 Pydantic 模型，避免 `dict[str, Any]` 生成 `unknown`。
- 端点或字段变更后重新导出 `docs/api/openapi.json`，再生成 `webapp/src/api/generated/schema.d.ts`。
- 危险操作请求体必须包含契约规定的 `confirmation` 原文。L-0003：恢复接口后端要求 `confirmation: "RESUME"`，前端只发了 `reason`。

### 前后端对齐（C-0001，隔离中，非正式流程规则，但是开发与质检都要执行的工程检查）

实现前对照冻结契约或后端实际返回，核对：

1. 请求字段
2. 响应结构
3. 用于判断当前状态的字段

不要只按 mock 或页面默认状态实现。

历史教训：

- L-0003：ticker 展示应按本次请求的 `market_type`，不能在响应缺字段时一律当 `SPOT`。
- L-0010：实验室 `groups[]` 是后端平铺字段，不是 mock 里的嵌套 `g.shadow` / `g.live`；当前版本要用 `is_current_live` / `is_current_canary`，不能把 live 槽历史版本都标成当前上线。
- L-0007：策略版本列表要冻结响应字段；`parameter_versions` 必须能按 `trading_mode` 隔离；CANARY 范围外仍使用当前上线版本。

契约检查命令：

```bash
python scripts/check_openapi_contract.py
```

## 独立质检核验清单

- [ ] 省略 `market_type`、`cancel_open_orders` 等字段时的默认行为已写明
- [ ] 列表/详情字段名与数据模型一致，没有两套待平仓字段
- [ ] OpenAPI 已重导，生成类型已更新
- [ ] 前端请求字段与 OpenAPI required 字段一致，尤其是 `confirmation`
- [ ] 前端读取的是后端实际字段（snake_case wire），不是 mock 嵌套结构
- [ ] 当前上线 / 当前灰度使用 `is_current_live` / `is_current_canary`
- [ ] 查询按 `trading_mode` 隔离
- [ ] `python scripts/check_openapi_contract.py` 通过
- [ ] C-0001 仍为隔离中候选，没有被写成已沉淀正式规则；工程检查仍要执行
