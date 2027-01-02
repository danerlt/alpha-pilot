---
name: alphapilot-test-deploy
description: TDD、回归测试、testnet 验收、PostgreSQL 迁移幂等与部署前检查。开发自测和独立质检复核时使用。
---

# 测试与部署前检查

测试规范见 [`docs/project.md`](../../../docs/project.md) 第 11 节。testnet 清单见 [`docs/testnet验收手册.md`](../../../docs/testnet验收手册.md)。PR 自动门禁见 [`.github/workflows/pr-ci.yml`](../../../.github/workflows/pr-ci.yml)。

## 开发实现说明

### TDD 与回归

- 先写会失败的测试，再写实现。
- 修 Bug 的同一 PR 必须补回归测试。L-0008：旧测试因缺少 `stop_loss` 仍通过，没有证明 `min_confidence` 仍生效。
- 测试覆盖真正生效的路径，不只覆盖会提前返回的旁路。
- 不禁用失败测试来凑绿。

### 本地命令

```bash
make deps-up
make test-unit
make test
cd webapp && npm run typecheck && npm run build && npm test
python scripts/check_openapi_contract.py
```

后端测试依赖本机 PostgreSQL `5442` 上的 `alphapilot_test`。`tests/conftest.py` 会建库并执行 Alembic。

### 迁移

- 空库执行 `alembic -c src/db/alembic.ini upgrade head` 必须成功。
- 再执行一次 `upgrade head` 必须保持幂等。
- 迁移文件由 alembic 生成，不手写整文件。

### testnet

- 加密货币现货和永续必须通过 testnet。
- 代币若无 testnet，先模拟验证，再小额主网验证。
- 部署前确认 `trading_mode` 与目标环境一致。

### 部署边界

- 不改现有 `deploy-dev.yml` / `deploy-test.yml` / `deploy-prod.yml`，除非任务明确要求且走高风险审批。
- 进入 `uat` / `main` / 生产需要用户审批。
- PR 指向 `dev` 或 `main` 时，必须通过 `.github/workflows/pr-ci.yml`。

## 独立质检核验清单

- [ ] 开发提供了实际测试输出，不是口头通过
- [ ] 修复类 PR 含回归测试，且测试打在真正失效的路径上
- [ ] 后端 pytest 通过
- [ ] `webapp` 类型检查与构建通过
- [ ] OpenAPI 契约检查通过
- [ ] Alembic 在临时 PostgreSQL 上可升级且重复执行成功
- [ ] 需要 testnet 的交易改动有验收记录
- [ ] 质检报告写明被测 commit SHA
- [ ] 未把「修改后通过」当成可合并
