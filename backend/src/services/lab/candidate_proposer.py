"""Periodic candidate generation from learning records (E-03 / Q5)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.experience import ExperienceRecord
from src.services.lab.evolution_config import get_state_row, get_thresholds, upsert_state
from src.services.lab.lab_service import LabService
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.whitelist import merge_params


class CandidateProposer:
    def __init__(self, session: Session, lab: LabService):
        self._session = session
        self._lab = lab

    def maybe_run(self, *, trading_mode: str, force: bool = False) -> dict:
        thresholds = get_thresholds(self._session, trading_mode)
        now = datetime.now(tz=timezone.utc)
        last_row = get_state_row(self._session, trading_mode, "last_cycle_at")
        last_at = None
        if last_row is not None and last_row.value_json:
            last_at = datetime.fromisoformat(str(last_row.value_json))
            if last_at.tzinfo is None:
                last_at = last_at.replace(tzinfo=timezone.utc)
        records = list(
            self._session.execute(
                select(ExperienceRecord)
                .where(ExperienceRecord.trading_mode == trading_mode)
                .order_by(ExperienceRecord.id.asc())
            )
            .scalars()
        )
        new_records = [r for r in records if last_at is None or (r.recorded_at and r.recorded_at > last_at)]
        due_cycle = last_at is None or (now - last_at) >= timedelta(days=int(thresholds["cycle_days"]))
        due_trigger = len(new_records) >= int(thresholds["cycle_min_new_closes"])
        if not force and not due_cycle and not due_trigger:
            return {"ran": False, "reason": "not_due"}

        source = "auto_triggered" if due_trigger and not due_cycle else "auto_cycle"
        result = self._generate(trading_mode=trading_mode, records=records, new_records=new_records, source=source, limit=int(thresholds["cycle_max_candidates"]))
        upsert_state(self._session, trading_mode, "last_cycle_at", now.isoformat())
        upsert_state(self._session, trading_mode, "last_cycle_result", result["result"])
        return result

    def _generate(self, *, trading_mode: str, records: list[ExperienceRecord], new_records: list[ExperienceRecord], source: str, limit: int) -> dict:
        if not records:
            return {"ran": True, "result": "no_candidate", "reason": "no_learning_records", "created": []}
        live = ParameterVersionService(self._session).live_params(trading_mode)
        proposals = self._propose(records, live)[:limit]
        if not proposals:
            return {"ran": True, "result": "no_candidate", "reason": "no_improvement", "created": []}
        created = []
        sample_scope = {
            "from": (records[0].closed_at or records[0].recorded_at).isoformat() if records else None,
            "to": (records[-1].closed_at or records[-1].recorded_at).isoformat() if records else None,
            "trading_mode": trading_mode,
        }
        for idx, params in enumerate(proposals, start=1):
            row = self._lab.submit(
                name=f"auto {source} #{idx}",
                description="generated from closed-trade learning records",
                params=params,
                trading_mode=trading_mode,
                user_id=0,
                source=source,
                sample_scope=sample_scope,
                sample_count=len(records),
            )
            created.append(row.id)
        return {"ran": True, "result": "generated", "created": created, "source": source}

    def _propose(self, records: list[ExperienceRecord], live: dict) -> list[dict]:
        pnls = [float(r.pnl_pct or 0) for r in records]
        net = sum(pnls)
        stop_exits = sum(1 for r in records if (r.exit_reason or "").lower() in {"stop_loss", "sl", "stop"})
        proposals: list[dict] = []
        base = merge_params(live, None)
        if net < 0:
            nxt = dict(base)
            nxt["size_scale"] = round(max(0.1, float(base.get("size_scale") or 1.0) * 0.9), 4)
            proposals.append({k: nxt[k] for k in ("size_scale",)})
        if records and stop_exits / len(records) >= 0.5:
            proposals.append({"sl_mult": round(max(0.5, float(base.get("sl_mult") or 1.0) * 0.9), 4)})
        losses = [r for r in records if float(r.pnl or 0) < 0]
        if losses:
            summary = f"近期 {len(losses)} 笔亏损，优先控制仓位并保持止损。"
            proposals.append({"experience_summary": summary})
        # de-dup identical params
        uniq = []
        seen = set()
        for p in proposals:
            key = tuple(sorted((k, str(v)) for k, v in p.items()))
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        return uniq
