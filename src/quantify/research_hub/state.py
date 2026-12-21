from __future__ import annotations

"""Phase 2 顶层状态聚合：Phase 1 题材状态保持不变，并联动量/期货/账本。"""

import copy
from pathlib import Path

from .common import read_json, shanghai_iso
from .futures_adapter import empty_futures, read_futures
from .ledger_store import build_ledger
from .momentum_adapter import empty_momentum, read_momentum

BUILTIN_PHASE2_FIXTURE = "phase2_2026-12-21.json"


def phase2_fixture_path(fixture_dir: str | Path | None) -> Path | None:
    if not fixture_dir:
        return None
    path = Path(fixture_dir) / BUILTIN_PHASE2_FIXTURE
    return path if path.is_file() else None


def builtin_phase2_state(fixture_dir: str | Path | None) -> dict | None:
    path = phase2_fixture_path(fixture_dir)
    if path is None:
        return None
    payload = read_json(path)
    if not isinstance(payload, dict):
        return None
    return copy.deepcopy(payload)


def attach_phase2_state(
    base_state: dict,
    root: str | Path,
    *,
    replay: bool = False,
    dry_run: bool = False,
    fixture_dir: str | Path | None = None,
) -> dict:
    state = base_state
    state["generated_at"] = shanghai_iso()
    state["phase2_replay_available"] = phase2_fixture_path(fixture_dir) is not None
    state["phase2_replay_date"] = "2026-12-21"
    if replay:
        fixture = builtin_phase2_state(fixture_dir)
        if fixture is None:
            raise FileNotFoundError("缺少内置 Phase 2 回放夹具 phase2_2026-12-21.json")
        state["builtin_replay"] = True
        state["builtin_replay_label"] = "内置回放夹具"
        state["builtin_replay_note"] = fixture.get("note")
        state["momentum"] = copy.deepcopy(fixture.get("momentum") or empty_momentum())
        state["futures"] = copy.deepcopy(fixture.get("futures") or empty_futures())
        state["ledger"] = copy.deepcopy(fixture.get("ledger") or {})
        for key in ("momentum", "futures", "ledger"):
            state[key]["source_mode"] = "builtin_replay"
            state[key]["replay_available"] = True
            state[key]["generated_at"] = fixture.get("generated_at") or shanghai_iso()
        return state

    state["builtin_replay"] = False
    state["dry_run"] = bool(dry_run)
    state["momentum"] = read_momentum(root, dry_run=dry_run)
    state["futures"] = read_futures(root, dry_run=dry_run)
    state["ledger"] = build_ledger(root, dry_run=dry_run)
    return state
