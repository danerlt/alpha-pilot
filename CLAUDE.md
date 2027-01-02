# AlphaPilot — Claude 补充说明

通用入口、目录地图、常用命令、交易与风控红线、技能索引见 [`AGENTS.md`](AGENTS.md)。本文件只保留 Claude 会话需要的补充。

## 快速恢复

1. 克隆仓库并进入项目目录。
2. 读取 [`AGENTS.md`](AGENTS.md)、[`docs/第一阶段范围.md`](docs/第一阶段范围.md)、[`docs/project.md`](docs/project.md)，以及 [`.claude/memory/`](.claude/memory/MEMORY.md) 下的记忆文件。
3. 按任务打开 [`.agents/skills/`](.agents/skills/) 中对应 Skill。

编码前优先级：用户明确指示 → `docs/第一阶段范围.md` → `docs/project.md` → `AGENTS.md`。结构细节以 `docs/project.md` 为权威。

## Python 环境

- Python 3.12，版本钉在 `backend/.python-version`。
- 唯一虚拟环境是 `backend/.venv/`。
- 包管理用 `uv`。重建：`cd backend && uv venv --seed --python 3.12 && uv sync --extra dev`。
- 新增依赖：`cd backend && uv add <包名>`，然后提交 `uv.lock`。

## 后端导入

- PYTHONPATH 根目录是 `backend/`。
- 项目内部 import 一律以 `src.` 开头，例如 `from src.app import app`。
- ASGI 入口是 `src.app:app`。

## 环境变量

- 可读写：`example.env`。
- 禁止访问：项目根 `.env`、`envs/` 整个目录、任何子目录真实 env（`example.env` 除外）。
- 配置变更只改 `example.env` 和代码默认值。怀疑真实值导致问题时，等用户粘贴相关行，不要主动读取黑名单文件。

## Claude 记忆

记忆文件在 `.claude/memory/`：

- `MEMORY.md` — 索引
- `project_alphapilot.md` — 项目概览
- `project_webapp_architecture.md` — webapp 为前端主线
- `feedback_auto_push.md` — 提交后推送
- `feedback_no_coauthor.md` — commit 不加 Co-Authored-By

工程推进过程写入 `docs/worklog/`。提交说明用中文，不加 Co-Authored-By 行。
