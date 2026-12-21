from __future__ import annotations

"""双轨动量只读快照编排：观察仓个股周频 + ETF 截面轮动。

正式 state.json 只作为老仓基线读取；所有 Research Hub 预览/沙盒恒以
--dry-run 调用现有策略脚本，报告、JSON 与聚合快照全部落在
output/research-hub/momentum/ 或临时目录。
"""

import tempfile
from pathlib import Path
from typing import Any

from .common import (
    StrategyRunError,
    atomic_write_json,
    now_shanghai,
    read_json,
    run_script,
    shanghai_iso,
    today_shanghai,
)

STOCK_SANDBOX_KEYS = {
    "max_positions",
    "fast_top",
    "slow_top",
    "buffer_rank",
    "ma_dev_max",
    "rush_max",
    "use_vol_target",
    "vol_target",
    "market_guard",
}
ETF_SANDBOX_KEYS = {"k", "buffer_ratio", "r2_min", "loss_limit"}


def _hub_dir(root: Path, dry_run: bool = False) -> Path:
    if dry_run:
        return root / "output" / "research-hub" / "_dryrun" / "momentum"
    return root / "output" / "research-hub" / "momentum"


def _as_bool_text(value: Any) -> str:
    if isinstance(value, str):
        return "true" if value.strip().lower() in {"true", "1", "yes", "on"} else "false"
    return "true" if bool(value) else "false"


def _stock_frequency_note(raw: dict, is_friday_window: bool) -> str:
    if raw.get("weekly_guard_triggered"):
        return (
            f"周频策略（建议周五 14:45–14:50 调仓；距上次调仓 "
            f"{raw.get('days_since_prev_rebalance')} 日，当前为周中只读预览，未改写 state.json）"
        )
    if is_friday_window:
        return "周频策略（当前处于周五 14:45 调仓观察窗；本面板仍只读预览，未改写 state.json）"
    return "周频策略（建议周五 14:45–14:50 调仓；当前为只读预览，未改写 state.json）"


def normalize_stock_snapshot(raw: dict, *, is_friday_window: bool) -> dict:
    return {
        "status": "ok",
        "as_of": raw.get("as_of", ""),
        "generated_at": raw.get("generated_at"),
        "signal": raw.get("signal"),
        "frequency_note": _stock_frequency_note(raw, is_friday_window),
        "prev_rebalance_date": raw.get("prev_rebalance_date") or "",
        "days_since_prev_rebalance": raw.get("days_since_prev_rebalance"),
        "weekly_guard_triggered": bool(raw.get("weekly_guard_triggered")),
        "rt_bar_count": int(raw.get("rt_bar_count") or 0),
        "rt_codes": raw.get("rt_codes") or [],
        "pool_size": raw.get("pool_size") or len(raw.get("decisions") or []),
        "coverage": raw.get("coverage"),
        "regime": raw.get("regime"),
        "regime_median_mom60": raw.get("regime_median_mom60"),
        "market_guard_enabled": bool(raw.get("market_guard_enabled")),
        "vol_target": raw.get("vol_target") or {},
        "clean_summary": raw.get("clean_summary") or {},
        "diff": raw.get("diff") or {"kept": [], "added": [], "removed": []},
        "decisions": raw.get("decisions") or [],
        "params": raw.get("params") or {},
        "buffer24": (raw.get("params") or {}).get("buffer_rank", 24),
    }


def normalize_etf_snapshot(raw: dict) -> dict:
    diff = raw.get("diff") or {
        "kept": raw.get("kept") or [],
        "added": raw.get("added") or [],
        "removed": raw.get("removed") or [],
    }
    return {
        "status": "ok",
        "as_of": raw.get("as_of", ""),
        "generated_at": raw.get("generated_at"),
        "signal": raw.get("signal"),
        "prev_rebalance_date": raw.get("prev_rebalance_date") or "",
        "rt_bar_count": int(raw.get("rt_bar_count") or 0),
        "rt_codes": raw.get("rt_codes") or [],
        "pool_size": raw.get("pool_size") or len(raw.get("decisions") or []),
        "coverage": raw.get("coverage"),
        "k": (raw.get("params") or {}).get("k", 4),
        "buffer": (raw.get("params") or {}).get("buffer"),
        "params": raw.get("params") or {},
        "equity_pct": raw.get("equity_pct"),
        "defensive": raw.get("defensive") or {},
        "qdii_warnings": raw.get("qdii_warnings") or raw.get("held_qdii_warnings") or [],
        "held_qdii_warnings": raw.get("held_qdii_warnings") or raw.get("qdii_warnings") or [],
        "diff": diff,
        "decisions": raw.get("decisions") or [],
    }


def _empty_track(reason: str, *, guidance: str) -> dict:
    return {"status": "empty", "gap": reason, "guidance": guidance, "decisions": []}


def _error_track(error: str, *, guidance: str) -> dict:
    return {"status": "error", "error": error, "guidance": guidance, "decisions": []}


def _fetch_quotes(
    root: Path,
    *,
    watchlist: Path,
    realtime: str,
    min_bars: int,
    full_days: int,
    token: str | None,
) -> None:
    args = [
        "--watchlist", str(watchlist),
        "--store", str(root / "output" / "quotes-store"),
        "--min-bars", str(min_bars),
        "--full-days", str(full_days),
        "--realtime", realtime,
        "--env", str(root / ".env"),
    ]
    run_script("fetch_quotes.py", args, cwd=root, timeout=110, token=token)


def sync_momentum(
    root: str | Path,
    *,
    mode: str = "preview",
    fetch_remote: bool = False,
    token: str | None = None,
    dry_run: bool = False,
) -> dict:
    """只读生成双轨聚合快照；fetch_remote 时先幂等刷共享行情库。"""
    root = Path(root).resolve()
    if dry_run:
        fetch_remote = False
    hub = _hub_dir(root, dry_run)
    raw_dir = hub / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    reports = hub / "reports"
    watchlist = root / "output" / "watchlist" / "watchlist.yaml"
    pool = root / "output" / "etf-rotation" / "pool.yaml"
    store_dir = root / "output" / "quotes-store"
    realtime = "off" if mode == "close" else "auto"
    fetch_errors: list[str] = []

    if fetch_remote:
        if watchlist.is_file():
            try:
                _fetch_quotes(
                    root, watchlist=watchlist, realtime=realtime,
                    min_bars=121, full_days=420, token=token,
                )
            except StrategyRunError as exc:
                fetch_errors.append(f"股票行情刷库失败：{exc}")
        if pool.is_file():
            try:
                _fetch_quotes(
                    root, watchlist=pool, realtime=realtime,
                    min_bars=45, full_days=120, token=token,
                )
            except StrategyRunError as exc:
                fetch_errors.append(f"ETF 行情刷库失败：{exc}")

    stock: dict
    etf: dict
    if not watchlist.is_file():
        stock = _empty_track(
            "缺少 output/watchlist/watchlist.yaml",
            guidance="先由 watchlist-manager 初始化观察仓；本面板不另建第二份观察仓文件。",
        )
    elif not store_dir.is_dir():
        stock = _empty_track(
            "缺少共享行情库 output/quotes-store/",
            guidance="点击「刷库并预览」或先运行 fetch_quotes.py。",
        )
    else:
        raw_json = raw_dir / "stock.json"
        try:
            run_script(
                "momentum_strategy.py",
                [
                    "--watchlist", str(watchlist),
                    "--state", str(root / "output" / "momentum" / "state.json"),
                    "--store", str(store_dir),
                    "--out-dir", str(reports / "stock"),
                    "--dry-run",
                    "--json", str(raw_json),
                ],
                cwd=root,
                timeout=120,
                token=token,
            )
            stock = normalize_stock_snapshot(
                read_json(raw_json) or {}, is_friday_window=_in_friday_window()
            )
        except StrategyRunError as exc:
            stock = _error_track(str(exc), guidance="查看行情库新鲜度/前复权链路后点击「刷库并预览」。")

    if not pool.is_file():
        etf = _empty_track(
            "缺少 output/etf-rotation/pool.yaml",
            guidance="先运行 etf-rotation 技能的 pool-build；Research Hub 不自造 ETF 名单。",
        )
    elif not store_dir.is_dir():
        etf = _empty_track(
            "缺少共享行情库 output/quotes-store/",
            guidance="点击「刷库并预览」或先运行 fetch_quotes.py。",
        )
    else:
        raw_json = raw_dir / "etf.json"
        try:
            run_script(
                "etf_rotation_strategy.py",
                [
                    "--pool", str(pool),
                    "--state", str(root / "output" / "etf-rotation" / "state.json"),
                    "--store-dir", str(store_dir),
                    "--out-dir", str(reports / "etf"),
                    "--dry-run",
                    "--json", str(raw_json),
                ],
                cwd=root,
                timeout=120,
                token=token,
            )
            etf = normalize_etf_snapshot(read_json(raw_json) or {})
        except StrategyRunError as exc:
            etf = _error_track(str(exc), guidance="先确认 ETF 池由 pool-build 生成并刷新共享行情库。")

    ok_tracks = [track for track in (stock, etf) if track.get("status") == "ok"]
    as_of_candidates = [track.get("as_of") for track in ok_tracks if track.get("as_of")]
    as_of = max(as_of_candidates) if as_of_candidates else today_shanghai().isoformat()
    rt_count = sum(int(track.get("rt_bar_count") or 0) for track in ok_tracks)
    generated_at = shanghai_iso()
    status = "ok" if len(ok_tracks) == 2 else ("partial" if ok_tracks else "empty")
    gaps = list(fetch_errors)
    for name, track in (("观察仓个股", stock), ("ETF 轮动", etf)):
        if track.get("status") != "ok":
            gaps.append(f"{name}：{track.get('gap') or track.get('error') or '暂无数据'}")

    snapshot = {
        "schema_version": 1,
        "as_of": as_of,
        "generated_at": generated_at,
        "status": status,
        "source_mode": "dryrun_snapshot" if dry_run else "hub_snapshot",
        "is_friday_window": _in_friday_window(),
        "rt_bar_count": rt_count,
        "gaps": gaps,
        "stock_momentum": stock,
        "etf_rotation": etf,
    }
    if status in {"ok", "partial"}:
        atomic_write_json(hub / "latest.json", snapshot)
        atomic_write_json(hub / "history" / f"{as_of}.json", snapshot)
    return snapshot


def _in_friday_window() -> bool:
    now = now_shanghai()
    return now.weekday() == 4 and (now.hour, now.minute) >= (14, 45)


def empty_momentum(reason: str | None = None) -> dict:
    return {
        "schema_version": 1,
        "status": "empty",
        "source_mode": "empty",
        "as_of": None,
        "generated_at": shanghai_iso(),
        "replay_available": True,
        "gaps": [reason or "尚无动量运行产物"],
        "guidance": "先在目标工作区运行 momentum-rotation / etf-rotation，或点击「查看内置回放夹具」作只读演示。",
        "stock_momentum": _empty_track(
            "尚未生成个股动量快照",
            guidance="初始化观察仓并刷新共享行情库后运行只读预览。",
        ),
        "etf_rotation": _empty_track(
            "尚未生成 ETF 轮动快照",
            guidance="先运行 etf-rotation 的 pool-build，再刷新共享行情库。",
        ),
    }


def read_momentum(
    root: str | Path, *, allow_compute: bool = True, dry_run: bool = False
) -> dict:
    root = Path(root).resolve()
    hub = _hub_dir(root, dry_run)
    latest = read_json(hub / "latest.json")
    if isinstance(latest, dict) and latest.get("stock_momentum"):
        latest.setdefault("source_mode", "hub_snapshot")
        latest["replay_available"] = True
        return latest
    if dry_run:
        formal = read_json(_hub_dir(root, False) / "latest.json")
        if isinstance(formal, dict) and formal.get("stock_momentum"):
            formal["source_mode"] = "formal_readonly"
            formal["replay_available"] = True
            return formal
        return empty_momentum("演练模式尚无冻结快照；不会自动重算或写正式 latest.json")
    if not allow_compute:
        return empty_momentum()
    has_state = (root / "output" / "momentum" / "state.json").is_file() or (
        (root / "output" / "etf-rotation" / "state.json").is_file()
        and (root / "output" / "quotes-store").is_dir()
    )
    if not has_state:
        return empty_momentum()
    snapshot = sync_momentum(root, mode="preview", fetch_remote=False)
    if snapshot.get("status") == "ok" or snapshot.get("status") == "partial":
        snapshot["replay_available"] = True
        return snapshot
    # 两轨都失败时返回错误/空状态，保留真正缺口，不回退伪造数据。
    if snapshot.get("status") == "empty":
        snapshot["replay_available"] = True
        return snapshot
    snapshot["replay_available"] = True
    return snapshot


def _parse_overrides(track: str, overrides: dict | None) -> dict:
    allowed = STOCK_SANDBOX_KEYS if track == "stock" else ETF_SANDBOX_KEYS
    clean: dict[str, Any] = {}
    for key, value in (overrides or {}).items():
        if key in {"track", "strategy", "tab"}:
            continue
        if key not in allowed:
            raise ValueError(f"动量沙盒不支持参数：{key}")
        clean[key] = value
    return clean


def sandbox_momentum(root: str | Path, track: str, overrides: dict | None = None) -> dict:
    root = Path(root).resolve()
    if track not in {"stock", "etf"}:
        raise ValueError("momentum 沙盒 track 须为 stock 或 etf")
    params = _parse_overrides(track, overrides)
    with tempfile.TemporaryDirectory(prefix="research-hub-momentum-sandbox-") as tmp:
        temp = Path(tmp)
        raw_json = temp / "raw.json"
        out_dir = temp / "reports"
        if track == "stock":
            watchlist = root / "output" / "watchlist" / "watchlist.yaml"
            if not watchlist.is_file():
                raise FileNotFoundError("缺少 output/watchlist/watchlist.yaml")
            args = [
                "--watchlist", str(watchlist),
                "--state", str(root / "output" / "momentum" / "state.json"),
                "--store", str(root / "output" / "quotes-store"),
                "--out-dir", str(out_dir),
                "--dry-run",
                "--json", str(raw_json),
            ]
            mapping = {
                "max_positions": "--max-positions",
                "fast_top": "--fast-top",
                "slow_top": "--slow-top",
                "buffer_rank": "--buffer-rank",
                "ma_dev_max": "--ma-dev-max",
                "rush_max": "--rush-max",
                "vol_target": "--vol-target",
            }
            for key, value in params.items():
                if key in mapping:
                    args.extend([mapping[key], str(value)])
                elif key in {"use_vol_target", "market_guard"}:
                    args.extend([f"--{key.replace('_', '-')}", _as_bool_text(value)])
            run_script("momentum_strategy.py", args, cwd=root, timeout=120)
            raw = read_json(raw_json) or {}
            result = normalize_stock_snapshot(raw, is_friday_window=_in_friday_window())
        else:
            pool = root / "output" / "etf-rotation" / "pool.yaml"
            if not pool.is_file():
                raise FileNotFoundError("缺少 output/etf-rotation/pool.yaml，先跑 pool-build")
            args = [
                "--pool", str(pool),
                "--state", str(root / "output" / "etf-rotation" / "state.json"),
                "--store-dir", str(root / "output" / "quotes-store"),
                "--out-dir", str(out_dir),
                "--dry-run",
                "--json", str(raw_json),
            ]
            mapping = {
                "k": "--k",
                "buffer_ratio": "--buffer-ratio",
                "r2_min": "--r2-min",
                "loss_limit": "--loss-limit",
            }
            for key, value in params.items():
                args.extend([mapping[key], str(value)])
            run_script("etf_rotation_strategy.py", args, cwd=root, timeout=120)
            raw = read_json(raw_json) or {}
            result = normalize_etf_snapshot(raw)
    result["track"] = track
    result["sandbox"] = True
    return result
