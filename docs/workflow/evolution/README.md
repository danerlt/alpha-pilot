# 团队自进化登记目录

> 本目录保存开发团队自进化的教训、候选、试用、变更和规则提议。
> 规则正文见 [../团队自进化.md](../团队自进化.md)。流程入口见 [../自动开发流程.md](../自动开发流程.md)。
>
> 本目录只服务开发团队自进化。issue #10 AI 交易员自进化的记录不放在这里。
>
> L-0001～L-0010 与 C-0001 的编号和历史正文保持不变。后续整理按根因归类，不再按旧角色拆分。

---

## 1. 文件

| 文件 | 用途 | 写入方式 |
|------|------|----------|
| [教训记录.md](./教训记录.md) | 全部教训，一条一节 | 只追加；写错时追加更正，保留原文 |
| [候选检查项.md](./候选检查项.md) | 候选与已沉淀检查项，含当前状态 | 按编号登记；状态变化同步变更日志 |
| [试用记录.md](./试用记录.md) | 每个候选的试用任务与结果 | 按候选编号登记 |
| [变更日志.md](./变更日志.md) | 每次状态变化一行 | 只追加 |
| [规则提议.md](./规则提议.md) | 涉及受保护规则的提议及用户决定 | 按编号登记 |

教训记录、候选检查项和变更日志已有第一次整理的登记。试用记录和规则提议仍为空。是否用第一阶段已有退回评论补记教训，由总控决定，不是本目录启用的前提。第一次整理已决定补记。

---

## 2. 编号

- 教训：`L-0001` 起递增，不复用已用编号
- 候选：`C-0001` 起递增，不复用已用编号
- 提议：`P-0001` 起递增，不复用已用编号

下一条可用编号：

| 类型 | 下一条编号 |
|------|------------|
| 教训 | L-0016 |
| 候选 | C-0005 |
| 提议 | P-0001 |

---

## 3. 索引

### 3.1 教训

| 编号 | 事件类型 | 所属 | 原始依据 |
|------|----------|------|----------|
| L-0001 | 方案审查退回 | 父 issue #4 | https://github.com/danerlt/alpha-pilot/issues/4#issuecomment-8185697054 |
| L-0002 | 方案审查退回 | 父 issue #4（G-12 契约补充） | https://github.com/danerlt/alpha-pilot/issues/4#issuecomment-8187143568 |
| L-0003 | 测试退回 | 父 issue #4 / 子 issue #5 | https://github.com/danerlt/alpha-pilot/issues/5#issuecomment-8187089952 |
| L-0004 | 测试退回 | 父 issue #4 / 子 issue #5 | https://github.com/danerlt/alpha-pilot/issues/5#issuecomment-8187765566 |
| L-0005 | 测试退回 | 父 issue #4 / 子 issue #6 | https://github.com/danerlt/alpha-pilot/issues/6#issuecomment-8186994212 |
| L-0006 | PR 审查退回 | 父 issue #4 / 子 issue #6 | https://github.com/danerlt/alpha-pilot/issues/6#issuecomment-8187604670 |
| L-0007 | 方案审查退回 | 父 issue #10 | https://github.com/danerlt/alpha-pilot/issues/10#issuecomment-8189435402 |
| L-0008 | 测试退回 | 父 issue #10 / 子 issue #13 | https://github.com/danerlt/alpha-pilot/issues/13#issuecomment-8208062775 |
| L-0009 | PR 审查退回 | 父 issue #10 / 子 issue #13 | https://github.com/danerlt/alpha-pilot/issues/13#issuecomment-8208343027 |
| L-0010 | 测试退回 | 父 issue #10 / 子 issue #14 | https://github.com/danerlt/alpha-pilot/issues/14#issuecomment-8208078605 |
| L-0011 | 合并后出问题 | issue #22 | https://github.com/danerlt/alpha-pilot/actions/runs/52744275749 |
| L-0012 | 方案预审退回 | issue #24 | https://github.com/danerlt/alpha-pilot/issues/24#issuecomment-8300272811 |
| L-0013 | PR 审查退回 | issue #24 | https://github.com/danerlt/alpha-pilot/issues/24#issuecomment-8300838291 |
| L-0014 | 方案预审退回 | issue #26 | https://github.com/danerlt/alpha-pilot/issues/26#issuecomment-8301475390 |
| L-0015 | PR 审查退回 | issue #26 | https://github.com/danerlt/alpha-pilot/issues/26#issuecomment-8302084483 |

### 3.2 候选检查项

| 编号 | 当前状态 | 适用角色 | 来源教训 |
|------|----------|----------|----------|
| C-0001 | 隔离中 | 前端 | L-0003、L-0010 |
| C-0002 | 隔离中 | 全栈开发 | L-0001、L-0002、L-0007、L-0012、L-0014 |
| C-0003 | 隔离中 | 全栈开发 | L-0006、L-0015 |
| C-0004 | 隔离中 | 全栈开发 | L-0004、L-0013 |

### 3.3 规则提议

当前没有规则提议。

---

## 4. 入库

教训可以先写在对应 issue 评论中，再随下一次文档 PR 汇总进本目录。本目录中的登记文件是最终可查的位置。

本目录文件的修改通过文档 PR 进入 `dev`，合并前须满足 [自动开发流程.md](../自动开发流程.md) 第 10.1 节。

「隔离中」「试用中」「需用户决定」的候选只出现在本目录，不写入流程文档或交接模板作为正式规则。
