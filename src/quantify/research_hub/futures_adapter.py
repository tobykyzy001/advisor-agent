from __future__ import annotations

"""期货 CTA 只读快照编排与离线沙盒。"""

import statistics
import tempfile
from pathlib import Path
from typing import Any

from .common import (
    StrategyRunError,
    atomic_write_json,
    read_json,
    run_script,
    shanghai_iso,
)

PROFILE_LABELS = {
    "core2_rp": "核心两腿·等风险（35% KAMA双线 + 65% Carry_EMA20）",
    "core2_eq": "核心两腿·等权（50% KAMA双线 + 50% Carry_EMA20）",
    "core3": "精简三腿（KAMA + Goulding + Carry）",
    "full": "四维三全景（Donchian15% + KAMA20% + Goulding20% + Carry25% + Baltas20%）",
}
SECTOR_ORDER = ["贵金属", "有色", "黑色", "能化", "新能源", "农产品", "航运"]
FUTURES_SANDBOX_KEYS = {
    "profile",
    "universe",
    "vol_target",
    "portfolio_vol_target",
    "rebalance_buffer",
    "seasonal_carry_filter",
    "top_n",
    "top_n_hold_ratio",
}


def _hub_dir(root: Path, dry_run: bool = False) -> Path:
    if dry_run:
        return root / "output" / "research-hub" / "_dryrun" / "futures"
    return root / "output" / "research-hub" / "futures"


def build_sector_summary(items: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = {sector: [] for sector in SECTOR_ORDER}
    for item in items:
        grouped.setdefault(item.get("sector", "其他"), []).append(item)
    rows: list[dict] = []
    for sector in SECTOR_ORDER + [name for name in grouped if name not in SECTOR_ORDER]:
        members = grouped.get(sector) or []
        if not members and sector not in SECTOR_ORDER:
            continue
        carries = [
            float(item["carry_ema20_pct"])
            for item in members
            if item.get("carry_ema20_pct") is not None
        ]
        scores = [float(item.get("composite") or 0.0) for item in members]
        rows.append({
            "sector": sector,
            "count": len(members),
            "long_count": sum(1 for item in members if item.get("composite_dir") == "多"),
            "short_count": sum(1 for item in members if item.get("composite_dir") == "空"),
            "neutral_count": sum(1 for item in members if item.get("composite_dir") == "中性"),
            "mean_composite": round(statistics.mean(scores), 4) if scores else None,
            "mean_carry_ema20": round(statistics.mean(carries), 4) if carries else None,
        })
    return rows


def decorate_futures_payload(raw: dict) -> dict:
    items = [dict(item) for item in (raw.get("items") or [])]
    for item in items:
        target = float(item.get("target_weight_pct") or 0.0)
        exec_weight = float(item.get("exec_weight_pct", item.get("weight_pct", 0.0)) or 0.0)
        action = item.get("rebalance_action")
        if abs(exec_weight) <= 1e-4 and abs(target) <= 1e-4:
            item["rebalance_action"] = "空仓观望"
        elif action in {"缓冲带免动", "无变化"} and abs(target - exec_weight) <= 1e-4:
            item["rebalance_action"] = "持仓一致"
    action_counts = {
        "rebalance": sum(1 for item in items if item.get("rebalance_action") in {"需调仓", "需调仓(转向)", "需调仓(轮出)"}),
        "roll": sum(1 for item in items if item.get("rebalance_action") == "换月移仓"),
        "buffered": sum(1 for item in items if item.get("rebalance_action") == "缓冲带免动"),
        "aligned": sum(1 for item in items if item.get("rebalance_action") == "持仓一致"),
        "flat": sum(1 for item in items if item.get("rebalance_action") == "空仓观望"),
        "init": sum(1 for item in items if item.get("rebalance_action") == "首建"),
    }
    params = raw.get("params") or {}
    sector_summary = raw.get("sector_summary") or build_sector_summary(items)
    long_exp = sum(max(float(item.get("exec_weight_pct") or 0.0), 0.0) for item in items)
    short_exp = sum(min(float(item.get("exec_weight_pct") or 0.0), 0.0) for item in items)
    roll_alerts = [
        {"code": item["code"], "name": item["name"], "alert": item["roll_alert"]}
        for item in items if item.get("roll_alert")
    ]
    high_vol = [
        {
            "code": item["code"],
            "name": item["name"],
            "vol20_pct": item.get("vol20_pct"),
        }
        for item in items
        if item.get("vol20_pct") is not None and float(item["vol20_pct"]) >= 35.0
    ]
    seasonal = [
        {"code": item["code"], "name": item["name"]}
        for item in items if item.get("carry_seasonal_excluded")
    ]
    profile = params.get("profile") or "core2_rp"
    return {
        "schema_version": 1,
        "status": "ok",
        "as_of": raw.get("as_of", ""),
        "generated_at": raw.get("generated_at") or shanghai_iso(),
        "wsr_date": raw.get("wsr_date"),
        "profile": profile,
        "profile_label": PROFILE_LABELS.get(profile, profile),
        "top_n": int(params.get("top_n", 0) or 0),
        "top_n_hold_ratio": float(params.get("top_n_hold_ratio", 1.5) or 1.5),
        "params": params,
        "items": items,
        "skipped": raw.get("skipped") or [],
        "changes": raw.get("changes") or [],
        "sector_summary": sector_summary,
        "summary": {
            "exposure": {
                "long_pct": round(long_exp, 4),
                "short_pct": round(short_exp, 4),
                "net_pct": round(long_exp + short_exp, 4),
                "gross_pct": round(long_exp - short_exp, 4),
                "portfolio_vol_multiplier": params.get("portfolio_vol_multiplier"),
                "portfolio_base_vol": params.get("portfolio_base_vol"),
                "portfolio_vol_target": params.get("portfolio_vol_target"),
            },
            "buffer_counts": params.get("buffer_counts") or {
                "rebalance": 0, "roll": 0, "hold": 0, "init": 0,
            },
            "action_counts": action_counts,
            "risk": {
                "roll_alerts": roll_alerts,
                "high_volatility": high_vol,
                "seasonal_no_carry": seasonal,
            },
        },
    }


def _run_futures(
    root: Path,
    *,
    fetch_remote: bool,
    token: str | None,
    universe: str = "standard",
    extra_args: list[str] | None = None,
    output_json: Path,
    out_dir: Path,
    cache_dir: Path | None = None,
    timeout: float = 120.0,
) -> None:
    state_path = root / "output" / "futures-signal" / "state.json"
    cache = cache_dir or (root / "output" / "futures-signal" / "cache")
    args = [
        "--universe", universe,
        "--cache-dir", str(cache),
        "--out-dir", str(out_dir),
        "--state", str(state_path),
        "--dry-run",
        "--json", str(output_json),
    ]
    if fetch_remote:
        if token:
            args.extend(["--token", token])
    else:
        args.extend(["--no-fetch", "--no-wsr"])
    if extra_args:
        args.extend(extra_args)
    run_script("futures_signal.py", args, cwd=root, timeout=timeout, token=token)


def sync_futures(
    root: str | Path,
    *,
    fetch_remote: bool = False,
    token: str | None = None,
    universe: str = "standard",
    dry_run: bool = False,
) -> dict:
    root = Path(root).resolve()
    if dry_run:
        fetch_remote = False
    hub = _hub_dir(root, dry_run)
    raw_path = hub / "raw" / "latest.json"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _run_futures(
            root,
            fetch_remote=fetch_remote,
            token=token,
            universe=universe,
            output_json=raw_path,
            out_dir=hub / "reports",
            timeout=180 if fetch_remote else 120,
        )
    except StrategyRunError as exc:
        return {
            "schema_version": 1,
            "status": "error",
            "as_of": None,
            "generated_at": shanghai_iso(),
            "error": str(exc),
            "guidance": "确认期货单合约缓存存在且未过期，或点击「刷库并预览」增量刷新。",
            "items": [],
            "sector_summary": [],
            "replay_available": True,
        }
    raw = read_json(raw_path) or {}
    snapshot = decorate_futures_payload(raw)
    snapshot["source_mode"] = "dryrun_snapshot" if dry_run else "hub_snapshot"
    snapshot["replay_available"] = True
    atomic_write_json(hub / "latest.json", snapshot)
    as_of = snapshot.get("as_of") or "unknown"
    atomic_write_json(hub / "history" / f"{as_of}.json", snapshot)
    return snapshot


def empty_futures(reason: str | None = None) -> dict:
    return {
        "schema_version": 1,
        "status": "empty",
        "as_of": None,
        "generated_at": shanghai_iso(),
        "replay_available": True,
        "gaps": [reason or "尚无期货 CTA 缓存或快照"],
        "guidance": "先刷新 output/futures-signal/cache 单合约缓存；或查看内置回放夹具。",
        "items": [],
        "sector_summary": [],
        "summary": {
            "exposure": {},
            "buffer_counts": {"rebalance": 0, "roll": 0, "hold": 0, "init": 0},
            "risk": {"roll_alerts": [], "high_volatility": [], "seasonal_no_carry": []},
        },
    }


def read_futures(root: str | Path, *, dry_run: bool = False) -> dict:
    root = Path(root).resolve()
    latest = read_json(_hub_dir(root, dry_run) / "latest.json")
    if isinstance(latest, dict) and latest.get("items"):
        latest.setdefault("source_mode", "hub_snapshot")
        latest["replay_available"] = True
        return latest
    if dry_run:
        formal = read_json(_hub_dir(root, False) / "latest.json")
        if isinstance(formal, dict) and formal.get("items"):
            formal["source_mode"] = "formal_readonly"
            formal["replay_available"] = True
            return formal
        state = read_json(root / "output" / "futures-signal" / "state.json")
        if isinstance(state, dict) and state.get("items"):
            snapshot = decorate_futures_payload(state)
            snapshot["source_mode"] = "formal_readonly"
            snapshot["replay_available"] = True
            return snapshot
        return empty_futures("演练模式尚无隔离快照；不会自动写正式 latest.json")
    state = read_json(root / "output" / "futures-signal" / "state.json")
    if isinstance(state, dict) and state.get("items"):
        snapshot = decorate_futures_payload(state)
        snapshot["source_mode"] = "workspace_state"
        snapshot["replay_available"] = True
        return snapshot
    return empty_futures()


def sandbox_futures(root: str | Path, overrides: dict | None = None) -> dict:
    root = Path(root).resolve()
    clean: dict[str, Any] = {}
    for key, value in (overrides or {}).items():
        if key == "tab":
            continue
        if key not in FUTURES_SANDBOX_KEYS:
            raise ValueError(f"期货沙盒不支持参数：{key}")
        clean[key] = value
    if clean.get("profile") not in {None, "core2_rp", "core2_eq", "core3", "full"}:
        raise ValueError("期货沙盒 profile 仅支持 core2_rp/core2_eq/core3/full")
    if clean.get("universe") not in {None, "standard", "core20", "emerging", "all_active"}:
        raise ValueError("期货沙盒 universe 仅支持 standard/core20/emerging/all_active")
    extra: list[str] = []
    mapping = {
        "profile": "--profile",
        "vol_target": "--vol-target",
        "portfolio_vol_target": "--portfolio-vol-target",
        "rebalance_buffer": "--rebalance-buffer",
        "top_n": "--top-n",
        "top_n_hold_ratio": "--top-n-hold-ratio",
    }
    for key, flag in mapping.items():
        if key in clean and clean[key] is not None:
            extra.extend([flag, str(clean[key])])
    if "seasonal_carry_filter" in clean:
        value = clean["seasonal_carry_filter"]
        if isinstance(value, str):
            text = "true" if value.strip().lower() in {"true", "1", "yes", "on"} else "false"
        else:
            text = "true" if bool(value) else "false"
        extra.extend(["--seasonal-carry-filter", text])
    universe = str(clean.get("universe") or "standard")
    with tempfile.TemporaryDirectory(prefix="research-hub-futures-sandbox-") as tmp:
        temp = Path(tmp)
        raw_path = temp / "raw.json"
        _run_futures(
            root,
            fetch_remote=False,
            token=None,
            universe=universe,
            extra_args=extra,
            output_json=raw_path,
            out_dir=temp / "reports",
            timeout=120,
        )
        raw = read_json(raw_path) or {}
    result = decorate_futures_payload(raw)
    result["sandbox"] = True
    result["config_override"] = clean
    return result
