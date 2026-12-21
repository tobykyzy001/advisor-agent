from __future__ import annotations

"""Research Hub 纯 Python 命令行入口。

宿主定时器只负责在 08:00:00 / 09:25:02 拉起本命令；选股、竞价读取和打分全部
在本进程内完成。每个阶段均独立落盘，可以用同一命令手工复现/排查。
"""

import argparse
import json
import sys
from pathlib import Path

from ..research_hub.futures_adapter import sandbox_futures, sync_futures
from ..research_hub.ledger_store import build_ledger, ledger_action
from ..research_hub.momentum_adapter import sandbox_momentum, sync_momentum
from ..research_hub.state import attach_phase2_state
from .data_sources import dashed_date, shanghai_now
from .hub_runtime import (
    STAGE2_TIME,
    HubRuntimeError,
    backfill_stage2,
    dryrun_stage_root,
    freeze_stage1,
    get_state_with_dryrun,
    import_legacy_panel,
    import_replay_fixture,
    load_fixture,
    run_stage2,
    sandbox_replay,
    write_failure_status,
)


def default_fixture_dir() -> Path:
    # .../src/quantify/theme_catalyst/hub_cli.py -> .../src/research-hub/replays
    return Path(__file__).resolve().parents[2] / "research-hub" / "replays"


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _stage_run_root(root: Path, dryrun: bool) -> Path:
    return dryrun_stage_root(root) if dryrun else root


def _stage2_time_guard(trade_date: str) -> None:
    now = shanghai_now()
    target = dashed_date(trade_date)
    if now.date().isoformat() != target:
        raise HubRuntimeError(
            f"实时 Stage 2 仅允许在 {target} {STAGE2_TIME} 至 09:27:00 运行；"
            "其他日期请使用已固化快照 replay"
        )
    start = now.replace(hour=9, minute=25, second=0, microsecond=0)
    end = now.replace(hour=9, minute=29, second=59, microsecond=0)
    if not start <= now <= end:
        raise HubRuntimeError(
            f"当前 {now.strftime('%H:%M:%S')} 不在 09:25:00–09:29:59 竞价窗口；"
            "错过不补跑，避免拿连续竞价数据冒充 09:25 截面"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Research Hub 两阶段与多策略运行时")
    sub = parser.add_subparsers(dest="command", required=True)

    stage1 = sub.add_parser("stage1", help="08:00 冻结盘前计划与 T-1 历史")
    stage1.add_argument("--root", default=".", help="目标工作区根目录")
    stage1.add_argument("--date", required=True, help="交易日 YYYY-MM-DD")
    stage1.add_argument("--plan", default=None, help="盘前计划 JSON，默认 output/research-hub/plans/<date>.json")
    stage1.add_argument("--token", default=None, help="Tushare token，省略则读环境变量/工作区 .env")
    stage1.add_argument("--dryrun", action="store_true", help="演练：输出重定向至 output/research-hub/_dryrun/")

    stage2 = sub.add_parser("stage2", help="09:25:02 纯 Python 抓竞价并运行引擎")
    stage2.add_argument("--root", default=".", help="目标工作区根目录")
    stage2.add_argument("--date", required=True, help="交易日 YYYY-MM-DD")
    stage2.add_argument("--wait-seconds", type=float, default=8.0, help="等待报价时间进入 09:25 的最长秒数")
    stage2.add_argument("--ignore-time-guard", action="store_true", help="仅联调：跳过实时时间窗口检查，仍会真实请求盘口")
    stage2.add_argument("--backfill", action="store_true", help="09:30 后盘后回补：东财分时首条还原当日 09:25 竞价")
    stage2.add_argument("--dryrun", action="store_true", help="演练：输出重定向至 output/research-hub/_dryrun/")

    replay = sub.add_parser("replay", help="导入已固化的真实截面并写成回放基线")
    replay.add_argument("--root", default=".", help="目标工作区根目录")
    replay.add_argument("--fixture", default=None, help="回放夹具 JSON；省略则按 --date 找内置夹具")
    replay.add_argument("--date", default=None, help="配合内置夹具使用")
    replay.add_argument("--force", action="store_true", help="允许回放覆盖同日的实时基线")

    legacy = sub.add_parser("import-legacy", help="将旧面板 panel_payload.json + overlay 导入为基线")
    legacy.add_argument("--root", default=".")
    legacy.add_argument("--date", default=None)

    sandbox = sub.add_parser("sandbox", help="在冻结快照上用参数覆盖重算，不改基线")
    sandbox.add_argument("--root", default=".", help="目标工作区根目录")
    sandbox.add_argument("--date", required=True, help="交易日 YYYY-MM-DD")
    sandbox.add_argument("--tab", choices=["theme", "momentum", "futures"], default="theme")
    sandbox.add_argument("--config-json", default="{}", help="对应 Tab 的参数覆盖 JSON")
    sandbox.add_argument("--dryrun", action="store_true", help="主题沙盒优先读取 _dryrun/stage_runtime 演练产物")

    state = sub.add_parser("state", help="读取 Research Hub 状态/回放日期")
    state.add_argument("--root", default=".", help="目标工作区根目录")
    state.add_argument("--date", default=None, help="指定日期，省略为最新")
    state.add_argument("--fixture-dir", default=str(default_fixture_dir()), help="内置回放夹具目录")
    state.add_argument("--replay", action="store_true", help="返回显式标注的内置 Phase 2 回放夹具")
    state.add_argument("--dryrun", action="store_true", help="账本与隔离快照读取演练目录")

    refresh = sub.add_parser("refresh", help="只读刷新动量/期货/账本快照")
    refresh.add_argument("--root", default=".")
    refresh.add_argument("--target", choices=["momentum", "futures", "ledger"], required=True)
    refresh.add_argument("--fetch-remote", action="store_true")
    refresh.add_argument("--dryrun", action="store_true")

    momentum_sync = sub.add_parser("momentum-sync", help="双轨动量只读同步（恒 --dry-run）")
    momentum_sync.add_argument("--root", default=".")
    momentum_sync.add_argument("--mode", choices=["preview", "close"], default="preview")
    momentum_sync.add_argument("--fetch-remote", action="store_true")
    momentum_sync.add_argument("--dryrun", action="store_true")

    futures_sync = sub.add_parser("futures-sync", help="期货 CTA 只读同步（恒 --dry-run）")
    futures_sync.add_argument("--root", default=".")
    futures_sync.add_argument("--fetch-remote", action="store_true")
    futures_sync.add_argument("--universe", default="standard")
    futures_sync.add_argument("--dryrun", action="store_true")

    close_sync = sub.add_parser("close-sync", help="17:35 收盘后双轨动量 + 期货日终只读同步")
    close_sync.add_argument("--root", default=".")
    close_sync.add_argument("--fetch-remote", action="store_true")
    close_sync.add_argument("--dryrun", action="store_true")

    ledger = sub.add_parser("ledger", help="人工确认成交流水/冲正/本金配置")
    ledger.add_argument("--root", default=".")
    ledger.add_argument("--action", choices=["record_fill", "void_fill", "update_meta", "clear_dryrun"], required=True)
    ledger.add_argument("--payload-json", default="{}")
    ledger.add_argument("--dryrun", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.command == "stage1":
            if args.dryrun:
                dry_root = _stage_run_root(root, True)
                default_plan = root / "output" / "research-hub" / "plans" / f"{args.date}.json"
                dry_plan = root / "output" / "research-hub" / "_dryrun" / "plans" / f"{args.date}.json"
                plan_file = args.plan or str(dry_plan if dry_plan.is_file() else default_plan)
                result = freeze_stage1(
                    dry_root, args.date, plan_file=plan_file, token=args.token, token_root=root,
                )
                _print({"ok": True, "stage": "stage1", "dry_run": True, "trade_date": result["trade_date"], "frozen_at": result["frozen_at"], "payload_sha256": result["payload_sha256"], "path": str(dry_root / "output/research-hub/runs" / args.date / "stage1.json")})
                return 0
            result = freeze_stage1(
                root,
                args.date,
                plan_file=args.plan,
                token=args.token,
                token_root=root,
            )
            _print(
                {
                    "ok": True,
                    "stage": "stage1",
                    "trade_date": result["trade_date"],
                    "frozen_at": result["frozen_at"],
                    "payload_sha256": result["payload_sha256"],
                    "path": str(root / "output" / "research-hub" / "runs" / args.date / "stage1.json"),
                }
            )
            return 0
        if args.command == "stage2":
            run_root = _stage_run_root(root, args.dryrun)
            if args.backfill:
                result = backfill_stage2(run_root, args.date)
                _print({"ok": True, "stage": "stage2_backfill", "dry_run": bool(args.dryrun), "trade_date": args.date, "mode": "post_open_backfill", "result": result})
                return 0
            if not args.ignore_time_guard:
                _stage2_time_guard(args.date)
            result = run_stage2(run_root, args.date, wait_seconds=args.wait_seconds)
            _print({"ok": True, "stage": "stage2", "dry_run": bool(args.dryrun), "trade_date": args.date, "result": result})
            return 0
        if args.command == "replay":
            fixture = Path(args.fixture) if args.fixture else None
            if fixture is None:
                if not args.date:
                    raise HubRuntimeError("replay 需要 --fixture 或 --date")
                fixture = default_fixture_dir() / f"{dashed_date(args.date)}.json"
            result = import_replay_fixture(root, fixture, force=args.force)
            replay_date = load_fixture(fixture)["trade_date"]
            _print(
                {
                    "ok": True,
                    "stage": "replay",
                    "trade_date": replay_date,
                    "fixture": str(fixture),
                    "result": result,
                }
            )
            return 0
        if args.command == "import-legacy":
            result = import_legacy_panel(root, args.date)
            _print({"ok": True, "stage": "import_legacy", "result": result})
            return 0
        if args.command == "sandbox":
            override = json.loads(args.config_json)
            if not isinstance(override, dict):
                raise HubRuntimeError("config-json 必须是对象")
            if args.tab == "theme":
                theme_root = root
                if args.dryrun:
                    dry_stage = dryrun_stage_root(root) / "output" / "research-hub" / "runs" / args.date
                    if (dry_stage / "status.json").is_file() or (dry_stage / "result.json").is_file():
                        theme_root = dryrun_stage_root(root)
                result = sandbox_replay(theme_root, args.date, config_override=override)
                result["tab"] = "theme"
                _print(result)
            elif args.tab == "momentum":
                config = dict(override)
                track = config.pop("track", config.pop("strategy", None))
                if track is None:
                    track = "etf" if any(k in config for k in ("k", "buffer_ratio", "r2_min", "loss_limit")) else "stock"
                result = sandbox_momentum(root, str(track), config)
                _print({"sandbox": True, "tab": "momentum", "track": str(track), "result": result})
            else:
                result = sandbox_futures(root, override)
                _print({"sandbox": True, "tab": "futures", "result": result})
            return 0
        if args.command == "state":
            base_state = get_state_with_dryrun(
                root,
                trade_date=args.date,
                fixture_dir=args.fixture_dir,
                dryrun=args.dryrun,
            )
            _print(
                attach_phase2_state(
                    base_state,
                    root,
                    replay=args.replay,
                    dry_run=args.dryrun,
                    fixture_dir=args.fixture_dir,
                )
            )
            return 0
        if args.command == "refresh":
            if args.target == "momentum":
                data = sync_momentum(root, mode="preview", fetch_remote=args.fetch_remote, dry_run=args.dryrun)
            elif args.target == "futures":
                data = sync_futures(root, fetch_remote=args.fetch_remote, universe="standard", dry_run=args.dryrun)
            else:
                data = build_ledger(root, dry_run=args.dryrun)
            _print({
                "ok": data.get("status") not in {"error", "empty"},
                "target": args.target,
                "data": data,
            })
            return 0
        if args.command == "momentum-sync":
            _print(sync_momentum(root, mode=args.mode, fetch_remote=args.fetch_remote, dry_run=args.dryrun))
            return 0
        if args.command == "futures-sync":
            _print(sync_futures(root, fetch_remote=args.fetch_remote, universe=args.universe, dry_run=args.dryrun))
            return 0
        if args.command == "close-sync":
            momentum = sync_momentum(root, mode="close", fetch_remote=args.fetch_remote, dry_run=args.dryrun)
            futures = sync_futures(root, fetch_remote=args.fetch_remote, universe="standard", dry_run=args.dryrun)
            _print({
                "ok": momentum.get("status") != "error" and futures.get("status") != "error",
                "momentum": momentum,
                "futures": futures,
            })
            return 0
        if args.command == "ledger":
            payload = json.loads(args.payload_json)
            if not isinstance(payload, dict):
                raise HubRuntimeError("payload-json 必须是对象")
            _print(ledger_action(root, args.action, payload, dry_run=args.dryrun))
            return 0
        raise HubRuntimeError(f"未知命令：{args.command}")
    except (RuntimeError, ValueError, KeyError, TypeError, OSError) as exc:
        message = f"{type(exc).__name__}: {exc}"
        if args.command in ("stage1", "stage2") and getattr(args, "date", None):
            try:
                failure_root = _stage_run_root(root, bool(getattr(args, "dryrun", False)))
                write_failure_status(failure_root, args.date, args.command, message)
            except (OSError, RuntimeError) as status_error:
                print(f"写入失败状态也失败：{status_error}", file=sys.stderr)
        print(json.dumps({"ok": False, "error": message}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
