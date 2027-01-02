#!/usr/bin/env python3
"""对照 FastAPI 实时 OpenAPI、仓库契约文件与 webapp 调用/类型，防止前后端字段错位。

覆盖 C-0001 以及历史教训 L-0003、L-0010：
- 恢复请求必须带 confirmation
- ticker 按请求 market_type 展示
- 实验室 groups[] 使用后端平铺字段
- 当前版本使用 is_current_live / is_current_canary

用法（仓库根目录）:
    python scripts/check_openapi_contract.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
COMMITTED_OPENAPI = ROOT / "docs" / "api" / "openapi.json"
WEBAPP = ROOT / "webapp"
SERVICES_TS = WEBAPP / "src" / "api" / "services.ts"
WIRE_TS = WEBAPP / "src" / "api" / "wire.ts"
SCHEMA_D_TS = WEBAPP / "src" / "api" / "generated" / "schema.d.ts"

os.environ.setdefault("ALPHAPILOT_SKIP_SECRET_VALIDATION", "1")
sys.path.insert(0, str(BACKEND))

from src.app import app  # noqa: E402


class ContractError(Exception):
    """契约检查失败。"""


def _fail(errors: list[str], message: str) -> None:
    errors.append(message)


def _load_live_schema() -> dict[str, Any]:
    return app.openapi()


def _load_committed_schema() -> dict[str, Any]:
    if not COMMITTED_OPENAPI.is_file():
        raise ContractError(f"缺少契约文件: {COMMITTED_OPENAPI}")
    return json.loads(COMMITTED_OPENAPI.read_text(encoding="utf-8"))


def _canonical(schema: dict[str, Any]) -> str:
    return json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _schema_props(schema: dict[str, Any], name: str) -> set[str]:
    component = schema.get("components", {}).get("schemas", {}).get(name)
    if not isinstance(component, dict):
        return set()
    props = component.get("properties") or {}
    return set(props)


def _schema_required(schema: dict[str, Any], name: str) -> set[str]:
    component = schema.get("components", {}).get("schemas", {}).get(name)
    if not isinstance(component, dict):
        return set()
    return set(component.get("required") or [])


def _normalize_path(path: str) -> str:
    path = path.split("?", 1)[0]
    path = re.sub(r"/\$\{[^}]+\}", "/{}", path)
    path = re.sub(r"\$\{[^}]+\}", "", path)
    path = re.sub(r"\{[^}]+\}", "{}", path)
    return path.rstrip("/") or "/"


def _extract_webapp_paths(source: str) -> set[str]:
    found: set[str] = set()
    for match in re.finditer(r"""['"`](/api/[^'"`]+)['"`]""", source):
        found.add(_normalize_path(match.group(1)))
    for match in re.finditer(r"`(/api/[^`]+)`", source):
        found.add(_normalize_path(match.group(1)))
    return found


def _extract_ts_interface_fields(source: str, name: str) -> set[str]:
    pattern = rf"export interface {name} \{{(.*?)\n\}}"
    match = re.search(pattern, source, flags=re.S)
    if not match:
        return set()
    fields: set[str] = set()
    for line in match.group(1).splitlines():
        field = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\??:", line)
        if field:
            fields.add(field.group(1))
    return fields


def check_live_matches_committed(live: dict[str, Any], committed: dict[str, Any], errors: list[str]) -> None:
    if _canonical(live) != _canonical(committed):
        live_paths = set(live.get("paths", {}))
        committed_paths = set(committed.get("paths", {}))
        missing = sorted(live_paths - committed_paths)
        extra = sorted(committed_paths - live_paths)
        detail = []
        if missing:
            detail.append(f"openapi.json 缺少路径: {missing[:12]}")
        if extra:
            detail.append(f"openapi.json 多余路径: {extra[:12]}")
        if not detail:
            detail.append("paths 相同但 schema 内容已漂移")
        _fail(errors, "实时 FastAPI OpenAPI 与 docs/api/openapi.json 不一致。" + "；".join(detail) + "。请运行 backend/scripts/export_openapi.py 并重新生成前端类型。")


def check_generated_schema_paths(live: dict[str, Any], errors: list[str]) -> None:
    if not SCHEMA_D_TS.is_file():
        _fail(errors, f"缺少生成类型: {SCHEMA_D_TS}")
        return
    generated = SCHEMA_D_TS.read_text(encoding="utf-8")
    missing = [path for path in live.get("paths", {}) if f'"{path}"' not in generated]
    if missing:
        _fail(errors, f"webapp/src/api/generated/schema.d.ts 缺少 OpenAPI 路径: {missing[:12]}")


def check_webapp_paths_exist(live: dict[str, Any], errors: list[str]) -> None:
    source = SERVICES_TS.read_text(encoding="utf-8")
    live_norm = {_normalize_path(path) for path in live.get("paths", {})}
    missing = sorted(path for path in _extract_webapp_paths(source) if path not in live_norm)
    if missing:
        _fail(errors, f"webapp services.ts 调用了 OpenAPI 中不存在的路径: {missing}")


def check_c0001_resume(live: dict[str, Any], errors: list[str]) -> None:
    required = _schema_required(live, "ResumeCreate")
    props = _schema_props(live, "ResumeCreate")
    if "confirmation" not in props or "confirmation" not in required:
        _fail(errors, "L-0003: OpenAPI ResumeCreate 必须包含必填字段 confirmation")
    services = SERVICES_TS.read_text(encoding="utf-8")
    resume_block = re.search(r'resume:\s*\(reason[\s\S]*?/api/commands/resume[\s\S]*?JSON\.stringify\(\{([^}]+)\}\)', services)
    if not resume_block:
        _fail(errors, "L-0003: 未在 webapp/src/api/services.ts 找到 /api/commands/resume 请求体")
        return
    body = resume_block.group(1)
    if "confirmation" not in body or "RESUME" not in body:
        _fail(errors, "L-0003: commandsApi.resume 必须发送 confirmation: \"RESUME\"，不能只发 reason")


def check_c0001_ticker(errors: list[str]) -> None:
    services = SERVICES_TS.read_text(encoding="utf-8")
    if "/api/market/ticker?" not in services or "market_type=" not in services:
        _fail(errors, "L-0003: ticker 请求必须带查询参数 market_type")
    wire = WIRE_TS.read_text(encoding="utf-8")
    ticker_fn = re.search(r"export function fromWireTicker\([\s\S]*?\n\}", wire)
    if not ticker_fn:
        _fail(errors, "L-0003: 未找到 fromWireTicker")
        return
    body = ticker_fn.group(0)
    if "requestMarketType" not in body:
        _fail(errors, "L-0003: fromWireTicker 必须按本次请求的 market_type 展示，不能在响应缺字段时默认 SPOT")
    if re.search(r"asMarketType\(\s*w\.market_type", body) and "requestMarketType" not in body.split("marketType", 1)[-1][:80]:
        _fail(errors, "L-0003: fromWireTicker 仍在用响应 market_type 作为主判断")


def check_c0001_lab_versions(live: dict[str, Any], errors: list[str]) -> None:
    props = _schema_props(live, "LabVersionRead")
    required = _schema_required(live, "LabVersionRead")
    for field in ("is_current_live", "is_current_canary"):
        if field not in props or field not in required:
            _fail(errors, f"L-0010: OpenAPI LabVersionRead 必须包含必填字段 {field}")
    wire = WIRE_TS.read_text(encoding="utf-8")
    wire_fields = _extract_ts_interface_fields(wire, "WireLabVersion")
    missing_wire = sorted(field for field in props if field not in wire_fields)
    if missing_wire:
        _fail(errors, f"L-0010: WireLabVersion 缺少后端 LabVersionRead 字段: {missing_wire}")
    mapper = re.search(r"export function fromWireLabVersion\([\s\S]*?\n\}", wire)
    if not mapper:
        _fail(errors, "L-0010: 未找到 fromWireLabVersion")
        return
    body = mapper.group(0)
    if "w.is_current_live" not in body or "w.is_current_canary" not in body:
        _fail(errors, "L-0010: fromWireLabVersion 必须读取 is_current_live / is_current_canary，不能把 live 槽历史版本都标成当前上线")


def check_c0001_lab_groups(errors: list[str]) -> None:
    wire = WIRE_TS.read_text(encoding="utf-8")
    parser = re.search(r"function parseMetricGroups\([\s\S]*?\n\}", wire)
    if not parser:
        _fail(errors, "L-0010: 未找到 parseMetricGroups")
        return
    body = "\n".join(line for line in parser.group(0).splitlines() if not line.strip().startswith("//"))
    if re.search(r"\bg\.shadow\b", body) or re.search(r"\bg\.live\b", body):
        _fail(errors, "L-0010: parseMetricGroups 不能按 mock 嵌套结构读取 g.shadow / g.live")
    for field in ("g.market_type", "g.decisions", "g.live_trades", "g.live_net_pnl_pct"):
        if field not in body:
            _fail(errors, f"L-0010: parseMetricGroups 必须读取后端平铺字段 {field}")


def check_confirmation_endpoints(live: dict[str, Any], errors: list[str]) -> None:
    services = SERVICES_TS.read_text(encoding="utf-8")
    required_calls = {
        "/api/commands/close-all": "CLOSE ALL",
        "/api/commands/emergency-stop": "EMERGENCY STOP",
        "/api/commands/resume": "RESUME",
        "/api/risk/limits": "UPDATE RISK LIMITS",
    }
    for path, token in required_calls.items():
        if path not in live.get("paths", {}):
            _fail(errors, f"OpenAPI 缺少危险操作路径 {path}")
            continue
        if path not in services or token not in services:
            _fail(errors, f"webapp 调用 {path} 时必须带 confirmation 原文 {token}")


def main() -> int:
    errors: list[str] = []
    live = _load_live_schema()
    committed = _load_committed_schema()
    check_live_matches_committed(live, committed, errors)
    check_generated_schema_paths(live, errors)
    check_webapp_paths_exist(live, errors)
    check_c0001_resume(live, errors)
    check_c0001_ticker(errors)
    check_c0001_lab_versions(live, errors)
    check_c0001_lab_groups(errors)
    check_confirmation_endpoints(live, errors)
    if errors:
        print("OpenAPI 契约检查失败:")
        for item in errors:
            print(f"- {item}")
        return 1
    path_count = len(live.get("paths", {}))
    print(f"OpenAPI 契约检查通过: {path_count} paths；C-0001 / L-0003 / L-0010 关键字段已对齐。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
