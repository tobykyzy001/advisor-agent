from __future__ import annotations

"""Research Hub 两阶段运行时：冻结、竞价、回放、沙盒与状态读取。"""

import copy
import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .data_sources import (
    DataSourceError,
    TushareClient,
    dashed_date,
    fetch_eastmoney_history_first_sample,
    fetch_history_bundle,
    fetch_tencent_live_auction,
    read_token,
    shanghai_now,
)
from .engine import (
    AuctionBar,
    CatalystEvent,
    EngineConfig,
    HistoricalMemoryInput,
    evaluate_auction_dispatch,
    validate_no_lookahead,
)

SCHEMA_VERSION = 1
HUB_DIR = Path("output") / "research-hub"
STAGE1_TIME = "09:00:00"
STAGE2_TIME = "09:25:02"
CONFIG_TUPLE_FIELDS = ("elastic_20cm_open_range", "core_10cm_open_range")


class HubRuntimeError(RuntimeError):
    """阶段产物不完整、被篡改或调用顺序错误。"""


class FrozenStageInvalid(HubRuntimeError):
    """冻结文件哈希、日期或防穿越检查不通过。"""


def now_iso(moment: datetime | None = None) -> str:
    return (moment or shanghai_now()).isoformat(timespec="seconds")


def _normalize_date(value: str) -> str:
    return dashed_date(value)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except (OSError, ValueError, TypeError, KeyError):
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise HubRuntimeError(f"缺少文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise HubRuntimeError(f"JSON 损坏：{path}：{exc}") from exc


def hub_root(root: str | Path) -> Path:
    return Path(root).resolve() / HUB_DIR


def run_dir(root: str | Path, trade_date: str) -> Path:
    return hub_root(root) / "runs" / _normalize_date(trade_date)


def dryrun_stage_root(root: str | Path) -> Path:
    return Path(root).resolve() / "output" / "research-hub" / "_dryrun" / "stage_runtime"


def plan_path(root: str | Path, trade_date: str) -> Path:
    return hub_root(root) / "plans" / f"{_normalize_date(trade_date)}.json"


def _config_tuple(value: list | tuple) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise HubRuntimeError("区间参数必须是长度为 2 的数组")
    return float(value[0]), float(value[1])


def normalize_config(raw: dict | None) -> dict:
    config = copy.deepcopy(raw or {})
    for field in CONFIG_TUPLE_FIELDS:
        if field in config:
            config[field] = _config_tuple(config[field])
    return config


def config_to_json(raw: dict | None) -> dict:
    config = normalize_config(raw)
    for field in CONFIG_TUPLE_FIELDS:
        if field in config:
            config[field] = list(config[field])
    return config


def _active_members(theme_meta: dict, decision_time: str) -> list[dict]:
    decision_date = decision_time[:10]
    blacklisted = {
        item["ts_code"]
        for item in theme_meta.get("blacklist", [])
        if item.get("invalidated_at", "1900-01-01") <= decision_date
    }
    return [
        item
        for item in theme_meta.get("members", [])
        if item.get("ts_code") not in blacklisted and item.get("active", True) is not False
    ]


def normalize_plan_themes(plan: dict) -> list[dict]:
    """兼容单题材与多热点数组，统一返回 1～3 个 {event, theme_meta}。"""
    raw_themes = plan.get("themes")
    if isinstance(raw_themes, list) and raw_themes:
        themes = [
            {"event": copy.deepcopy(t.get("event")), "theme_meta": copy.deepcopy(t.get("theme_meta"))}
            for t in raw_themes if isinstance(t, dict)
        ]
    else:
        themes = [{
            "event": copy.deepcopy(plan.get("event")),
            "theme_meta": copy.deepcopy(plan.get("theme_meta")),
        }]
    if not 1 <= len(themes) <= 3:
        raise HubRuntimeError("盘前计划 themes 必须包含 1～3 个候选热点")
    return themes


def _payload_active_codes(payload: dict) -> list[str]:
    themes = normalize_plan_themes(payload)
    codes: list[str] = []
    for theme in themes:
        event = CatalystEvent(**theme["event"])
        for code in _active_member_codes(theme["theme_meta"], event.decision_time):
            if code not in codes:
                codes.append(code)
    for held in payload.get("held_positions") or []:
        code = held.get("ts_code")
        if code and code not in codes:
            codes.append(code)
    return codes


def collect_held_positions(root: str | Path, trade_date: str, *, dryrun: bool = False) -> list[dict]:
    """收集在途短线持仓：题材账本多头、投机持仓、前一交易日 picks。"""
    root = Path(root).resolve()
    rows: dict[str, dict] = {}
    try:
        from ..research_hub.ledger_store import build_ledger
        ledger = build_ledger(root, dry_run=dryrun)
        for pos in ledger.get("positions") or []:
            code = str(pos.get("symbol") or "")
            if (pos.get("strategy_source") == "theme_catalyst"
                    and pos.get("direction") == "LONG"
                    and float(pos.get("quantity") or 0) > 0
                    and code.endswith((".SH", ".SZ", ".BJ"))):
                rows[code] = {
                    "ts_code": code, "name": pos.get("name") or "",
                    "source": "theme_ledger", "quantity": pos.get("quantity"),
                    "avg_cost": pos.get("avg_cost"),
                }
    except (OSError, ValueError, TypeError, KeyError):
        pass
    try:
        from ..research_hub.ledger_store import load_holdings_view
        view = load_holdings_view(root)
        for item in view.get("items") or []:
            code = str(item.get("code") or "")
            if (item.get("investment_type") == "投机"
                    and code.endswith((".SH", ".SZ", ".BJ")) and code not in rows):
                rows[code] = {
                    "ts_code": code, "name": item.get("name") or "",
                    "source": "speculative_holding", "quantity": item.get("quantity"),
                    "avg_cost": item.get("cost_price"),
                }
    except (OSError, ValueError, TypeError, KeyError):
        pass
    try:
        runs_dir = root / "output" / "research-hub" / "runs"
        prev_dates = sorted(
            d.name for d in runs_dir.iterdir()
            if d.is_dir() and d.name < trade_date and (d / "result.json").is_file()
        )
        if prev_dates:
            prev = _read_json(runs_dir / prev_dates[-1] / "result.json") or {}
            for pick in prev.get("picks") or []:
                code = str(pick.get("ts_code") or "")
                if code.endswith((".SH", ".SZ", ".BJ")) and code not in rows:
                    rows[code] = {
                        "ts_code": code, "name": pick.get("name") or "",
                        "source": "prev_day_pick", "prev_trade_date": prev_dates[-1],
                    }
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return list(rows.values())


def _validate_plan(plan: dict, trade_date: str) -> None:
    if not isinstance(plan, dict):
        raise HubRuntimeError("盘前计划必须是 JSON 对象")
    if _normalize_date(str(plan.get("trade_date", ""))) != trade_date:
        raise HubRuntimeError("盘前计划 trade_date 与冻结日期不一致")
    themes = normalize_plan_themes(plan)
    seen_theme_ids: set[str] = set()
    for theme in themes:
        event = theme.get("event")
        theme_meta = theme.get("theme_meta")
        if not isinstance(event, dict) or not isinstance(theme_meta, dict):
            raise HubRuntimeError("盘前计划缺少 event 或 theme_meta")
        if not isinstance(theme_meta.get("members"), list) or not theme_meta["members"]:
            raise HubRuntimeError("盘前计划 theme_meta.members 不能为空")
        if str(event.get("decision_time", ""))[:10] != trade_date:
            raise HubRuntimeError("event.decision_time 必须落在冻结交易日")
        if event.get("theme_id") in seen_theme_ids:
            raise HubRuntimeError("盘前计划 themes 存在重复 theme_id")
        seen_theme_ids.add(str(event.get("theme_id")))
        ok, message = validate_no_lookahead(CatalystEvent(**event))
        if not ok:
            raise FrozenStageInvalid(message)
        codes = [member.get("ts_code") for member in theme_meta["members"]]
        if any(not isinstance(code, str) or not code for code in codes):
            raise HubRuntimeError("题材成员存在空 ts_code")
        if len(codes) != len(set(codes)):
            raise HubRuntimeError("同一题材成员 ts_code 重复")
    quantile = float(plan.get("macro_sentiment_quantile", 0.55))
    if not 0.0 <= quantile <= 1.0:
        raise HubRuntimeError("macro_sentiment_quantile 必须在 [0,1]")
    try:
        EngineConfig(**normalize_config(plan.get("config") or {}))
    except (TypeError, ValueError) as exc:
        raise HubRuntimeError(f"引擎参数无效：{exc}") from exc


def _make_stage1_envelope(
    payload: dict, frozen_at: str, trade_date: str
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "stage": "stage1",
        "trade_date": trade_date,
        "frozen_at": frozen_at,
        "payload": payload,
        "payload_sha256": payload_hash(payload),
    }


def verify_stage1(envelope: dict, trade_date: str | None = None) -> dict:
    if not isinstance(envelope, dict) or envelope.get("stage") != "stage1":
        raise FrozenStageInvalid("不是 Stage 1 冻结文件")
    if envelope.get("schema_version") != SCHEMA_VERSION:
        raise FrozenStageInvalid("Stage 1 schema_version 不匹配")
    normalized = _normalize_date(str(envelope.get("trade_date", "")))
    if trade_date is not None and normalized != _normalize_date(trade_date):
        raise FrozenStageInvalid("Stage 1 交易日期不匹配")
    payload = envelope.get("payload")
    if not isinstance(payload, dict):
        raise FrozenStageInvalid("Stage 1 payload 缺失")
    if envelope.get("payload_sha256") != payload_hash(payload):
        raise FrozenStageInvalid("Stage 1 哈希不匹配，冻结快照可能被修改")
    if _normalize_date(str(payload.get("trade_date", ""))) != normalized:
        raise FrozenStageInvalid("Stage 1 payload 交易日期不一致")
    event = CatalystEvent(**payload["event"])
    ok, message = validate_no_lookahead(event)
    if not ok:
        raise FrozenStageInvalid(message)
    if event.decision_time[:10] != normalized:
        raise FrozenStageInvalid("event.decision_time 与冻结日期不一致")
    for code in _payload_active_codes(payload):
        if code not in payload.get("market_context", {}):
            raise FrozenStageInvalid(f"冻结上下文缺少 {code} T-1 市值/成交额字段")
    return payload


def _active_member_codes(theme_meta: dict, decision_time: str) -> list[str]:
    return [member["ts_code"] for member in _active_members(theme_meta, decision_time)]


def _plan_from_payload(payload: dict, trade_date: str) -> dict:
    result = {
        "trade_date": _normalize_date(str(payload.get("trade_date") or trade_date)),
        "event": copy.deepcopy(payload["event"]),
        "theme_meta": copy.deepcopy(payload["theme_meta"]),
        "macro_sentiment_quantile": float(payload.get("macro_sentiment_quantile", 0.55)),
        "config": copy.deepcopy(payload.get("config") or {}),
        "sources": copy.deepcopy(
            (payload.get("sources") or {}).get("plan", {}).get("declared_sources", [])
        ),
    }
    if payload.get("themes"):
        result["themes"] = copy.deepcopy(payload["themes"])
    return result


def resolve_or_synthesize_plan(
    root: str | Path,
    trade_date: str,
    *,
    dryrun: bool = False,
    explicit_plan: str | Path | dict | None = None,
) -> dict:
    """按固定优先级解析盘前计划；缺失 plan 文件时从旧冻结或旧面板 payload 合成。"""
    root = Path(root).resolve()
    trade_date = _normalize_date(trade_date)
    if explicit_plan is not None:
        if isinstance(explicit_plan, dict):
            return copy.deepcopy(explicit_plan)
        path = Path(explicit_plan)
        if not path.is_absolute():
            path = root / path
        return copy.deepcopy(_read_json(path))
    dry_plan = root / "output" / "research-hub" / "_dryrun" / "plans" / f"{trade_date}.json"
    formal_plan = plan_path(root, trade_date)
    for path in ([dry_plan, formal_plan] if dryrun else [formal_plan]):
        if path.is_file():
            return copy.deepcopy(_read_json(path))
    stage_files = [dryrun_stage_root(root) / "output" / "research-hub" / "runs" / trade_date / "stage1.json"]
    stage_files.append(run_dir(root, trade_date) / "stage1.json")
    if not dryrun:
        stage_files.reverse()
    for stage_file in stage_files:
        if stage_file.is_file():
            payload = verify_stage1(_read_json(stage_file), trade_date)
            return _plan_from_payload(payload, trade_date)
    legacy = _load_legacy_panel(root, trade_date)
    if legacy is not None:
        return _plan_from_payload(legacy["stage1"]["payload"], trade_date)
    raise HubRuntimeError(
        f"尚未生成 {trade_date} 的盘前题材计划；请先点击「🤖 搜热点生成今日计划」由 Agent 检索盘前催化并建池。"
    )


def freeze_stage1(
    root: str | Path,
    trade_date: str,
    *,
    plan_file: str | Path | None = None,
    plan: dict | None = None,
    plan_source: str | None = None,
    token: str | None = None,
    token_root: str | Path | None = None,
    dryrun: bool = False,
) -> dict:
    trade_date = _normalize_date(trade_date)
    path = Path(plan_file) if plan_file else plan_path(root, trade_date)
    plan_supplied = plan is not None
    plan = copy.deepcopy(plan) if plan is not None else copy.deepcopy(_read_json(path))
    _validate_plan(plan, trade_date)
    themes = normalize_plan_themes(plan)
    event = themes[0]["event"]
    active_by_code: dict[str, dict] = {}
    for theme in themes:
        for member in _active_members(theme["theme_meta"], theme["event"]["decision_time"]):
            active_by_code.setdefault(member["ts_code"], member)
    active = list(active_by_code.values())
    held_positions = collect_held_positions(root, trade_date, dryrun=dryrun)
    for held in held_positions:
        held["themes"] = [
            theme["event"].get("theme_id") for theme in themes
            if any(m.get("ts_code") == held["ts_code"] for m in theme["theme_meta"].get("members") or [])
        ]
    fetch_members = list(active)
    known_codes = {m["ts_code"] for m in fetch_members}
    for held in held_positions:
        if held["ts_code"] not in known_codes:
            fetch_members.append({"ts_code": held["ts_code"], "name": held.get("name", "")})
    client = TushareClient(read_token(token, token_root or root))
    open_days = client.trade_calendar(trade_date, trade_date)
    if not open_days or open_days[0] != trade_date.replace("-", ""):
        raise HubRuntimeError(f"{trade_date} 不是 A 股交易日，Stage 1 不冻结")
    histories, market_context, history_source = fetch_history_bundle(
        client, trade_date, fetch_members
    )
    payload = {
        "trade_date": trade_date,
        "event": event,
        "theme_meta": themes[0]["theme_meta"],
        "themes": themes,
        "macro_sentiment_quantile": float(plan.get("macro_sentiment_quantile", 0.55)),
        "config": config_to_json(plan.get("config") or {}),
        "histories": histories,
        "market_context": market_context,
        "held_positions": held_positions,
        "sources": {
            "plan": {
                "path": plan_source or (str(path) if not plan_supplied else "synthesized"),
                "declared_sources": plan.get("sources", []),
                "note": "event/theme/pool 属盘前冻结输入；历史价量换手由 Python 从公开数据源补齐",
            },
            "history": history_source,
        },
    }
    envelope = _make_stage1_envelope(payload, now_iso(), trade_date)
    directory = run_dir(root, trade_date)
    atomic_write_json(directory / "stage1.json", envelope)
    atomic_write_json(
        directory / "status.json",
        {
            "schema_version": SCHEMA_VERSION,
            "trade_date": trade_date,
            "mode": "live",
            "updated_at": now_iso(),
            "stages": {
                "stage1": {
                    "state": "done",
                    "at": envelope["frozen_at"],
                    "label": f"{STAGE1_TIME[:5]} 冻结",
                    "detail": f"已冻结 {len(active)} 只成员的 T-1 历史与盘前计划",
                },
                "stage2": {
                    "state": "pending",
                    "at": None,
                    "label": f"{STAGE2_TIME[:5]} 竞价",
                    "detail": f"等待 {trade_date} {STAGE2_TIME} 纯 Python 抓取竞价",
                },
            },
            "errors": {},
        },
    )
    return envelope


def _bar_from_sample(code: str, sample: dict) -> AuctionBar:
    ref_day_amt = sample.get("ref_day_amt")
    return AuctionBar(
        ts_code=code,
        open_pct=float(sample["open_pct"]),
        auction_amt=float(sample["auction_amt"]),
        prev_day_amt=float(sample["prev_day_amt"]),
        bid_lock_ratio=float(sample.get("bid_lock_ratio", 0.0)),
        ref_day_amt=float(ref_day_amt) if ref_day_amt is not None else None,
        is_backfill=bool(sample.get("is_backfill", False)),
    )


def _annotate_theme_result(result: dict, theme: dict, theme_index: int) -> dict:
    event = theme["event"]
    theme_meta = theme["theme_meta"]
    fields = {
        "theme_id": event.get("theme_id"),
        "theme_name": theme_meta.get("name") or event.get("theme_id"),
        "catalyst_level": event.get("catalyst_level"),
        "theme_action": result.get("action"),
        "theme_anchor_confirmed": bool(result.get("anchors")),
        "theme_index": theme_index,
    }
    for group in ("candidate_diagnostics", "anchors", "picks"):
        for row in result.get(group) or []:
            row.update(copy.deepcopy(fields))
    return result


def _theme_summary(theme: dict, result: dict) -> dict:
    event = theme["event"]
    theme_meta = theme["theme_meta"]
    anchors = result.get("anchors") or []
    picks = result.get("picks") or []
    return {
        "theme_id": event.get("theme_id"),
        "theme_name": theme_meta.get("name") or event.get("theme_id"),
        "catalyst_level": event.get("catalyst_level"),
        "pub_time": event.get("pub_time"),
        "summary": event.get("summary", ""),
        "action": result.get("action"),
        "reason": result.get("reason", ""),
        "anchor_confirmed": bool(anchors),
        "anchors": anchors,
        "pool_size": int((result.get("diagnostic_summary") or {}).get("pool_size", 0)),
        "pick_count": len(picks),
    }


def _aggregate_theme_results(themes: list[dict], results: list[dict]) -> dict:
    pairs = []
    for index, (theme, result) in enumerate(zip(themes, results)):
        annotated = _annotate_theme_result(copy.deepcopy(result), theme, index)
        summary = _theme_summary(theme, annotated)
        pairs.append((theme, annotated, summary))
    if len(pairs) == 1:
        only = pairs[0][1]
        only["theme_summaries"] = [pairs[0][2]]
        return only

    action_rank = {"TRIGGER_ENTRY": 0, "ANCHOR_OK_NO_COMFORT_TARGET": 1}
    level_rank = {"S": 0, "A": 1, "B": 2}
    def summary_key(pair):
        _theme, res, summary = pair
        anchors = summary["anchors"] or []
        strength = max(
            [float(a.get("robust_auc_ratio") or 0.0) for a in anchors]
            + [float(a.get("open_pct") or 0.0) / 100.0 for a in anchors] + [0.0]
        )
        top_pick = max([float(p.get("composite_score") or 0.0) for p in (res.get("picks") or [])] + [0.0])
        return (
            action_rank.get(summary["action"], 2),
            level_rank.get(summary["catalyst_level"], 3),
            -strength,
            -top_pick,
        )
    pairs.sort(key=summary_key)
    summaries = [p[2] for p in pairs]

    merged_by_code: dict[str, dict] = {}
    ordered_codes: list[str] = []
    for _theme, res, summary in pairs:
        for row in res.get("candidate_diagnostics") or []:
            code = row["ts_code"]
            if code not in merged_by_code:
                item = copy.deepcopy(row)
                item["also_in_themes"] = []
                merged_by_code[code] = item
                ordered_codes.append(code)
            else:
                merged_by_code[code]["also_in_themes"].append({
                    "theme_id": summary["theme_id"],
                    "theme_name": summary["theme_name"],
                    "catalyst_level": summary["catalyst_level"],
                    "theme_action": summary["action"],
                })
    merged_diags = [merged_by_code[code] for code in ordered_codes]
    merged_diags.sort(key=lambda d: (
        -int(bool(d.get("eligible_for_pick"))),
        -int(bool(d.get("theme_anchor_confirmed"))),
        -float(d.get("composite_score") or 0.0),
    ))
    for rank, item in enumerate(merged_diags, start=1):
        item["rank"] = rank

    picks_pool = []
    for _theme, res, summary in pairs:
        if summary["anchor_confirmed"]:
            picks_pool.extend(res.get("picks") or [])
    picks_pool.sort(key=lambda p: -float(p.get("composite_score") or 0.0))
    picks = picks_pool[:3]
    for rank, pick in enumerate(picks, start=1):
        pick["rank"] = rank

    anchors = []
    filtered_out = []
    for _theme, res, summary in pairs:
        anchors.extend(res.get("anchors") or [])
        filtered_out.extend(res.get("filtered_out") or [])

    if any(s["action"] == "TRIGGER_ENTRY" for s in summaries):
        top_action = "TRIGGER_ENTRY"
    elif any(s["anchor_confirmed"] for s in summaries):
        top_action = "ANCHOR_OK_NO_COMFORT_TARGET"
    else:
        top_action = summaries[0]["action"]
    top = summaries[0]
    return {
        "action": top_action,
        "reason": top["reason"],
        "theme_name": top["theme_name"],
        "catalyst_level": top["catalyst_level"],
        "anchors": anchors,
        "picks": picks,
        "filtered_out": filtered_out,
        "candidate_diagnostics": merged_diags,
        "diagnostic_summary": {
            "pool_size": len(merged_diags),
            "diagnosed": len(merged_diags),
            "eligible_for_pick": sum(1 for d in merged_diags if d.get("eligible_for_pick")),
            "stock_filters_passed": sum(1 for d in merged_diags if d.get("stock_filters_passed")),
            "anchor_confirmed": any(s["anchor_confirmed"] for s in summaries),
        },
        "theme_summaries": summaries,
        "themes_evaluated": len(themes),
    }


def evaluate_holding_exits(stage1_payload: dict, snapshot: dict, aggregate: dict, cfg: EngineConfig) -> list[dict]:
    """09:25 在途短线持仓去留体检；只输出预警，不写交易。"""
    held_positions = stage1_payload.get("held_positions") or []
    if not held_positions:
        return []
    summaries = {s["theme_id"]: s for s in aggregate.get("theme_summaries") or []}
    themes = normalize_plan_themes(stage1_payload)
    samples = snapshot.get("samples") or {}
    histories = stage1_payload.get("histories") or {}
    context = stage1_payload.get("market_context") or {}
    exits: list[dict] = []
    for held in held_positions:
        code = held.get("ts_code")
        sample = samples.get(code)
        if not sample:
            continue
        bar = _bar_from_sample(code, sample)
        raw_hist = histories.get(code) or {}
        hist = HistoricalMemoryInput(ts_code=code, **{k: v for k, v in raw_hist.items() if k != "ts_code"})
        ctx = context.get(code) or {}
        peak_price = hist.peak_price or float(ctx.get("peak_price") or 0.0)
        prev_close = float(ctx.get("prev_close") or 0.0)
        open_price = prev_close * (1 + bar.open_pct / 100.0) if prev_close > 0 and peak_price > 0 else 0.0
        member = None
        theme_id = None
        event = None
        for theme in themes:
            found = next((m for m in theme["theme_meta"].get("members") or [] if m.get("ts_code") == code), None)
            if found:
                member = found
                theme_id = theme["event"].get("theme_id")
                event = theme["event"]
                break
        summary = summaries.get(theme_id) if theme_id else None
        board_limit = float((member or {}).get("board_limit") or (20.0 if (member or {}).get("tier") == "elastic_20cm" else 10.0))
        robust = bar.auction_amt / max(bar.ref_day_amt or bar.prev_day_amt, 1.0)
        reasons: list[str] = []
        if prev_close > 0 and peak_price > 0 and hist.days_since_spike_peak < cfg.min_cooldown_days and hist.cum_turnover_since_peak < cfg.min_turnover_digestion and hist.max_drawdown_since_peak >= 0.12:
            ratio = open_price / peak_price
            if 0.92 <= ratio <= 1.01 and bar.open_pct < board_limit - 0.25:
                reasons.append(f"竞价撞未消化左肩套牢峰（{open_price:.2f}/{peak_price:.2f}={ratio:.3f}）")
        if member and member.get("risk_flag") == "clarification_deny":
            reasons.append("T-1 澄清无相关业务/无在手订单")
        if member and member.get("risk_flag") == "cooling_warning" and int((event or {}).get("cooling_notice_count") or 0) >= 3:
            reasons.append("板块集中降温/风险提示潮")
        if 1 in hist.limit_up_days_ago and bar.open_pct < 0:
            reasons.append("昨日涨停但今日竞价翻绿，强转弱不及预期")
        if summary is not None:
            if not summary.get("anchor_confirmed"):
                reasons.append("所属题材无锚点共识")
            if "容量中军竞价水下负反馈" in str(summary.get("reason") or ""):
                reasons.append("容量中军绿盘负反馈")
        else:
            reasons.append("无明确题材锚点归属")
        is_limit_up_open = bar.open_pct >= board_limit - 0.25
        strong_lock = bar.bid_lock_ratio >= cfg.anchor_lock_ratio_min * 2
        if is_limit_up_open and robust > cfg.anchor_lock_max_robust_auc_ratio and not strong_lock:
            reasons.append("一字/触板竞价爆量漏单风险")
        if reasons:
            action = "EXIT_NOW"
        elif (is_limit_up_open and (strong_lock or bar.is_backfill) and robust <= cfg.anchor_lock_max_robust_auc_ratio
              and summary and summary.get("anchor_confirmed")):
            action = "HOLD_STRONG"
        else:
            action = "WATCH_SEAL_OR_TRIM"
        reason = "；".join(dict.fromkeys(reasons)) if reasons else (
            "竞价强封且板块锚点稳固，锁板晋级；炸板止盈" if action == "HOLD_STRONG"
            else "高开强势但尚未封板，开盘3分钟不封板或跌破开盘价/分时均价线即止盈"
        )
        exits.append({
            "ts_code": code, "name": held.get("name") or "", "source": held.get("source") or "",
            "theme_id": theme_id, "theme_name": (summary or {}).get("theme_name") or "",
            "open_pct": bar.open_pct, "auction_amt": bar.auction_amt,
            "action": action, "reason": reason, "reasons": reasons,
        })
    return exits


def evaluate_snapshot(
    stage1_payload: dict,
    snapshot: dict,
    *,
    config_override: dict | None = None,
) -> dict:
    trade_date = _normalize_date(stage1_payload["trade_date"])
    if _normalize_date(str(snapshot.get("trade_date", ""))) != trade_date:
        raise HubRuntimeError("竞价快照 trade_date 与冻结阶段不一致")
    samples = snapshot.get("samples")
    if not isinstance(samples, dict):
        raise HubRuntimeError("竞价快照缺少 samples")
    themes = normalize_plan_themes(stage1_payload)
    expected_codes = _payload_active_codes(stage1_payload)
    missing = [code for code in expected_codes if code not in samples]
    if missing:
        raise HubRuntimeError(f"竞价截面不完整，缺少：{', '.join(missing)}")
    config_dict = copy.deepcopy(stage1_payload.get("config") or {})
    if config_override:
        config_dict.update(copy.deepcopy(config_override))
    try:
        cfg = EngineConfig(**normalize_config(config_dict))
    except (TypeError, ValueError) as exc:
        raise HubRuntimeError(f"沙盒引擎参数无效：{exc}") from exc
    market_context = stage1_payload.get("market_context") or {}
    histories = {}
    for code, raw in stage1_payload.get("histories", {}).items():
        values = {k: v for k, v in raw.items() if k != "ts_code"}
        ctx = market_context.get(code) or {}
        if not values.get("peak_price") and ctx.get("peak_price") is not None:
            values["peak_price"] = ctx.get("peak_price")
        if not values.get("prev_close") and ctx.get("prev_close") is not None:
            values["prev_close"] = ctx.get("prev_close")
        histories[code] = HistoricalMemoryInput(ts_code=code, **values)
    results = []
    for theme in themes:
        event = CatalystEvent(**theme["event"])
        theme_codes = _active_member_codes(theme["theme_meta"], event.decision_time)
        auctions = {code: _bar_from_sample(code, samples[code]) for code in theme_codes}
        theme_histories = {code: histories[code] for code in theme_codes if code in histories}
        result = evaluate_auction_dispatch(
            theme_meta=theme["theme_meta"], event=event, histories=theme_histories,
            auctions=auctions,
            macro_sentiment_quantile=float(stage1_payload.get("macro_sentiment_quantile", 0.55)),
            cfg=cfg,
        )
        results.append(result)
    aggregate = _aggregate_theme_results(themes, results)
    aggregate["holding_exits"] = evaluate_holding_exits(stage1_payload, snapshot, aggregate, cfg)
    aggregate["intraday_discipline"] = "开盘首 1-3 分钟若冲前高不破并放量跌破开盘价与分时均价线，无条件清仓离场。"
    return aggregate


def _require_sha(stage1_envelope: dict, snapshot: dict) -> None:
    expected = stage1_envelope.get("payload_sha256")
    if expected != payload_hash(stage1_envelope.get("payload")):
        raise FrozenStageInvalid("Stage 1 哈希不匹配")
    if snapshot.get("stage1_payload_sha256") != expected:
        raise FrozenStageInvalid("竞价快照未绑定当前 Stage 1 冻结版本")
    samples = snapshot.get("samples")
    if not isinstance(samples, dict) or not samples:
        raise HubRuntimeError("竞价快照为空")


def _write_completed_run(
    root: str | Path,
    trade_date: str,
    stage1_envelope: dict,
    snapshot: dict,
    result: dict,
    *,
    mode: str,
    detail: str,
) -> dict:
    trade_date = _normalize_date(trade_date)
    directory = run_dir(root, trade_date)
    stage1_payload = stage1_envelope["payload"]
    expected_codes = _payload_active_codes(stage1_payload)
    missing = [code for code in expected_codes if code not in snapshot.get("samples", {})]
    if missing:
        raise HubRuntimeError(f"竞价截面不完整，缺少：{', '.join(missing)}")
    snapshot = copy.deepcopy(snapshot)
    snapshot["stage1_payload_sha256"] = stage1_envelope["payload_sha256"]
    snapshot["schema_version"] = SCHEMA_VERSION
    stage2_envelope = {
        "schema_version": SCHEMA_VERSION,
        "stage": "stage2",
        "trade_date": trade_date,
        "completed_at": now_iso(),
        "payload": {
            "mode": mode,
            "stage1_payload_sha256": stage1_envelope["payload_sha256"],
            "auction_snapshot_sha256": payload_hash(snapshot),
            "result_sha256": payload_hash(result),
            "result_action": result.get("action"),
        },
    }
    status = {
        "schema_version": SCHEMA_VERSION,
        "trade_date": trade_date,
        "mode": mode,
        "updated_at": now_iso(),
        "stages": {
            "stage1": {
                "state": "done",
                "at": stage1_envelope.get("frozen_at"),
                "label": f"{STAGE1_TIME[:5]} 冻结",
                "detail": f"冻结 {len(expected_codes)} 只成员、T-1 历史与参数哈希",
            },
            "stage2": {
                "state": "done",
                "at": snapshot.get("captured_at") or now_iso(),
                "label": f"{STAGE2_TIME[:5]} 竞价",
                "detail": detail,
            },
        },
        "result_action": result.get("action"),
        "baseline": {
            "mode": mode,
            "stage1_payload_sha256": stage1_envelope["payload_sha256"],
            "auction_snapshot_sha256": payload_hash(snapshot),
            "result_sha256": payload_hash(result),
        },
        "errors": {},
    }
    atomic_write_json(directory / "stage1.json", stage1_envelope)
    atomic_write_json(directory / "auction_snapshot.json", snapshot)
    atomic_write_json(directory / "result.json", result)
    atomic_write_json(directory / "stage2.json", stage2_envelope)
    atomic_write_json(directory / "status.json", status)
    return status


def _build_live_snapshot(
    stage1_payload: dict,
    trade_date: str,
    *,
    wait_seconds: float = 8.0,
) -> dict:
    codes = _payload_active_codes(stage1_payload)
    context = stage1_payload["market_context"]
    samples: dict[str, dict] = {}
    for code in codes:
        quote = fetch_tencent_live_auction(
            code, trade_date, wait_seconds=wait_seconds
        )
        frozen_prev_close = float(context[code]["prev_close"])
        if abs(float(quote["prev_close"]) - frozen_prev_close) > 0.005:
            raise DataSourceError(
                f"{code} 实时昨收 {quote['prev_close']} 与冻结昨收 {frozen_prev_close} 不一致"
            )
        samples[code] = {
            "open_pct": round(
                (float(quote["open_price"]) / frozen_prev_close - 1.0) * 100.0, 4
            ),
            "auction_amt": float(quote["auction_amt"]),
            "prev_day_amt": float(context[code]["prev_day_amt"]),
            "ref_day_amt": context[code].get("ref_day_amt"),
            "bid_lock_ratio": float(quote.get("bid_lock_ratio", 0.0)),
            "is_backfill": False,
            "raw": quote,
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "trade_date": trade_date,
        "captured_at": now_iso(),
        "source": {
            "live": "tencent_qt_live",
            "endpoint": "https://qt.gtimg.cn/q=<symbol>",
            "semantic_time": f"{trade_date} 09:25 集合竞价撮合结果",
            "fields": {
                "open_price": "Tencent 字段 5",
                "prev_close": "Tencent 字段 4",
                "auction_amt": "Tencent 字段 37（万元，09:25:02 时为竞价成交额）",
                "bid_lock_ratio": "买一价×买一量×100 / 流通市值×100；字段 9/10/44",
            },
        },
        "samples": samples,
    }


def backfill_stage2(root: str | Path, trade_date: str) -> dict:
    """09:30 之后用东财分时首条补齐当日 09:25 竞价；仅作盘后复盘回补。"""
    trade_date = _normalize_date(trade_date)
    directory = run_dir(root, trade_date)
    stage1_envelope = _read_json(directory / "stage1.json")
    stage1_payload = verify_stage1(stage1_envelope, trade_date)
    codes = _payload_active_codes(stage1_payload)
    context = stage1_payload["market_context"]
    samples: dict[str, dict] = {}
    for code in codes:
        sample = fetch_eastmoney_history_first_sample(code, trade_date)
        prev_close = float(context[code]["prev_close"])
        if prev_close <= 0:
            raise DataSourceError(f"{code} 冻结上下文缺少有效昨收，无法换算竞价高开")
        samples[code] = {
            "open_pct": round(
                (float(sample["open_price"]) / prev_close - 1.0) * 100.0, 4
            ),
            "auction_amt": float(sample["auction_amt"]),
            "prev_day_amt": float(context[code]["prev_day_amt"]),
            "ref_day_amt": context[code].get("ref_day_amt"),
            "bid_lock_ratio": 0.0,
            "is_backfill": True,
            "raw": sample,
        }
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "trade_date": trade_date,
        "captured_at": now_iso(),
        "mode": "post_open_backfill",
        "stage1_payload_sha256": stage1_envelope["payload_sha256"],
        "source": {
            "backfill": "eastmoney_trends2_first_sample",
            "semantic_time": f"{trade_date} 09:25 集合竞价撮合结果（盘后回补）",
            "method": "分时首条 09:30 行承载 09:25 竞价成交；只取首条价量额。",
            "bid_lock_ratio": "历史分时不提供买一队列，缺口语义固化 0.0。",
        },
        "samples": samples,
    }
    result = evaluate_snapshot(stage1_payload, snapshot)
    _write_completed_run(
        root,
        trade_date,
        stage1_envelope,
        snapshot,
        result,
        mode="post_open_backfill",
        detail="09:30 后盘后回补：东财分时首条还原 09:25 竞价；bid_lock_ratio 缺口为 0",
    )
    return result


def run_stage2(
    root: str | Path,
    trade_date: str,
    *,
    wait_seconds: float = 8.0,
) -> dict:
    trade_date = _normalize_date(trade_date)
    directory = run_dir(root, trade_date)
    stage1_envelope = _read_json(directory / "stage1.json")
    stage1_payload = verify_stage1(stage1_envelope, trade_date)
    snapshot = _build_live_snapshot(
        stage1_payload, trade_date, wait_seconds=wait_seconds
    )
    result = evaluate_snapshot(stage1_payload, snapshot)
    _write_completed_run(
        root,
        trade_date,
        stage1_envelope,
        snapshot,
        result,
        mode="live",
        detail="纯 Python 读取实时竞价截面并完成确定性路由",
    )
    return result


def load_fixture(path: str | Path) -> dict:
    fixture = _read_json(Path(path))
    if fixture.get("schema_version") != SCHEMA_VERSION:
        raise HubRuntimeError("回放夹具 schema_version 不匹配")
    stage1_envelope = fixture.get("stage1")
    snapshot = fixture.get("auction_snapshot")
    if not isinstance(stage1_envelope, dict) or not isinstance(snapshot, dict):
        raise HubRuntimeError("回放夹具必须包含 stage1 与 auction_snapshot")
    trade_date = _normalize_date(str(fixture.get("trade_date", "")))
    payload = verify_stage1(stage1_envelope, trade_date)
    if snapshot.get("stage1_payload_sha256") != stage1_envelope["payload_sha256"]:
        raise FrozenStageInvalid("夹具竞价快照未绑定 Stage 1 冻结版本")
    fixture["trade_date"] = trade_date
    fixture["stage1_payload"] = payload
    return fixture


def import_replay_fixture(
    root: str | Path,
    fixture_file: str | Path,
    *,
    force: bool = False,
) -> dict:
    fixture = load_fixture(fixture_file)
    trade_date = fixture["trade_date"]
    directory = run_dir(root, trade_date)
    existing_status_path = directory / "status.json"
    if existing_status_path.is_file() and not force:
        existing_status = _read_json(existing_status_path)
        if existing_status.get("mode") == "live":
            raise HubRuntimeError("该日期已有实时基线，回放夹具不会覆盖；需显式 --force")
    snapshot = copy.deepcopy(fixture["auction_snapshot"])
    snapshot["captured_at"] = fixture.get("captured_at") or snapshot.get("captured_at")
    snapshot.setdefault("source", {})["fixture_note"] = (
        fixture.get("provenance", {}).get("note", "真实公开数据固化截面")
    )
    result = evaluate_snapshot(fixture["stage1_payload"], snapshot)
    _write_completed_run(
        root,
        trade_date,
        fixture["stage1"],
        snapshot,
        result,
        mode="replay",
        detail="2026-12-21 真实截面回放：仅使用冻结快照，不触网",
    )
    return result


def sandbox_replay(
    root: str | Path,
    trade_date: str,
    *,
    config_override: dict | None = None,
) -> dict:
    trade_date = _normalize_date(trade_date)
    directory = run_dir(root, trade_date)
    stage1_envelope = _read_json(directory / "stage1.json")
    payload = verify_stage1(stage1_envelope, trade_date)
    snapshot = _read_json(directory / "auction_snapshot.json")
    _require_sha(stage1_envelope, snapshot)
    result = evaluate_snapshot(payload, snapshot, config_override=config_override)
    return {
        "sandbox": True,
        "trade_date": trade_date,
        "config_override": config_to_json(config_override or {}),
        "result": result,
    }


def _fixture_paths(fixture_dir: str | Path | None) -> dict[str, Path]:
    if not fixture_dir:
        return {}
    directory = Path(fixture_dir)
    if not directory.is_dir():
        return {}
    result: dict[str, Path] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("stage1") or not data.get("auction_snapshot"):
                raise ValueError("非题材两阶段夹具")
            key = _normalize_date(str(data["trade_date"]))
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            # 目录里可能混有说明文件；非夹具 JSON 不参与日期索引。
            result.pop(path.stem, None)
        else:
            result[key] = path
    return result


def _load_legacy_panel(root: str | Path, trade_date: str | None = None) -> dict | None:
    """只读适配旧「投研工具 → 题材催化」的 panel_payload.json + overlay。"""
    root = Path(root).resolve()
    payload_path = root / "output" / "theme-catalyst" / "panel_payload.json"
    if not payload_path.is_file():
        return None
    payload = _read_json(payload_path)
    event = payload.get("event") if isinstance(payload, dict) else None
    if not isinstance(event, dict) or not event.get("decision_time"):
        return None
    panel_date = str(event["decision_time"])[:10]
    if trade_date is not None and panel_date != _normalize_date(trade_date):
        return None
    overlay_path = root / "output" / "theme-catalyst" / "themes_registry.overlay.json"
    themes: dict = {}
    if overlay_path.is_file():
        overlay = _read_json(overlay_path) or {}
        themes = dict(overlay.get("themes") or {})
    theme_id = event.get("theme_id")
    if theme_id not in themes:
        raise HubRuntimeError(f"旧面板 theme_id={theme_id} 不在工作区动态题材记忆库内")
    theme_meta = copy.deepcopy(themes[theme_id])
    auctions = payload.get("auctions") or {}
    active_codes = _active_member_codes(theme_meta, event["decision_time"])
    missing = [code for code in active_codes if code not in auctions]
    if missing:
        raise HubRuntimeError("旧面板竞价截面缺少：" + ", ".join(missing))
    stage1_payload = {
        "trade_date": panel_date,
        "event": copy.deepcopy(event),
        "theme_meta": theme_meta,
        "macro_sentiment_quantile": float(payload.get("macro_sentiment_quantile", 0.55)),
        "config": payload.get("config") or {},
        "histories": copy.deepcopy(payload.get("histories") or {}),
        "market_context": {
            code: {
                "prev_day_amt": float(auctions[code].get("prev_day_amt", 0.0)),
                "prev_close": None,
                "source": "legacy_panel_payload",
            }
            for code in active_codes
        },
        "sources": {
            "legacy_panel": {
                "payload_path": str(payload_path),
                "overlay_path": str(overlay_path) if overlay_path.is_file() else None,
                "theme_id": theme_id,
            }
        },
    }
    frozen_at = datetime.fromtimestamp(payload_path.stat().st_mtime).astimezone().isoformat(
        timespec="seconds"
    )
    envelope = _make_stage1_envelope(stage1_payload, frozen_at, panel_date)
    samples = {
        code: {
            "open_pct": float(auctions[code]["open_pct"]),
            "auction_amt": float(auctions[code]["auction_amt"]),
            "prev_day_amt": float(auctions[code]["prev_day_amt"]),
            "bid_lock_ratio": float(auctions[code].get("bid_lock_ratio", 0.0)),
            "raw": {"source": "legacy_panel_payload", "auction": auctions[code]},
        }
        for code in active_codes
    }
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "trade_date": panel_date,
        "captured_at": frozen_at,
        "stage1_payload_sha256": envelope["payload_sha256"],
        "source": {
            "legacy_panel": "output/theme-catalyst/panel_payload.json",
            "overlay": str(overlay_path) if overlay_path.is_file() else None,
            "read_only": True,
        },
        "samples": samples,
    }
    return {
        "trade_date": panel_date,
        "stage1": envelope,
        "auction_snapshot": snapshot,
        "result": evaluate_snapshot(stage1_payload, snapshot),
        "payload_path": str(payload_path),
        "theme_id": theme_id,
    }


def import_legacy_panel(root: str | Path, trade_date: str | None = None) -> dict:
    legacy = _load_legacy_panel(root, trade_date)
    if legacy is None:
        raise HubRuntimeError("没有与指定日期匹配的旧面板 panel_payload.json")
    trade_date = legacy["trade_date"]
    snapshot = copy.deepcopy(legacy["auction_snapshot"])
    snapshot["stage1_payload_sha256"] = legacy["stage1"]["payload_sha256"]
    result = evaluate_snapshot(legacy["stage1"]["payload"], snapshot)
    _write_completed_run(
        root,
        trade_date,
        legacy["stage1"],
        snapshot,
        result,
        mode="legacy_import",
        detail="由旧投研工具 panel_payload.json 与工作区 overlay 只读适配导入",
    )
    return result


def _state_from_files(
    root: str | Path,
    trade_date: str,
    directory: Path,
    fixture_path: Path | None,
) -> dict | None:
    if (directory / "result.json").is_file() and (directory / "status.json").is_file():
        stage1_envelope = _read_json(directory / "stage1.json")
        payload = verify_stage1(stage1_envelope, trade_date)
        snapshot = _read_json(directory / "auction_snapshot.json")
        _require_sha(stage1_envelope, snapshot)
        result = _read_json(directory / "result.json")
        status = _read_json(directory / "status.json")
        baseline = status.get("baseline", {})
        if baseline.get("result_sha256") != payload_hash(result):
            raise FrozenStageInvalid("result.json 与状态清单哈希不一致")
        return {
            "trade_date": trade_date,
            "mode": status.get("mode", "live"),
            "status": status,
            "result": result,
            "auction_snapshot": snapshot,
            "stage1_meta": {
                "frozen_at": stage1_envelope.get("frozen_at"),
                "payload_sha256": stage1_envelope["payload_sha256"],
                "event": payload["event"],
                "theme_name": payload["theme_meta"].get("name", payload["event"]["theme_id"]),
                "macro_sentiment_quantile": payload.get("macro_sentiment_quantile"),
                "config": payload.get("config", {}),
                "sources": payload.get("sources", {}),
            },
        }
    legacy = _load_legacy_panel(root, trade_date)
    if legacy is not None:
        payload = legacy["stage1"]["payload"]
        snapshot = legacy["auction_snapshot"]
        result = legacy["result"]
        at = legacy["stage1"].get("frozen_at")
        return {
            "trade_date": trade_date,
            "mode": "legacy_panel",
            "importable": True,
            "legacy_source": legacy["payload_path"],
            "status": {
                "schema_version": SCHEMA_VERSION,
                "trade_date": trade_date,
                "mode": "legacy_panel",
                "updated_at": now_iso(),
                "stages": {
                    "stage1": {
                        "state": "done",
                        "at": at,
                        "label": f"{STAGE1_TIME[:5]} 冻结",
                        "detail": "旧面板 payload + overlay 只读适配（尚未导入基线）",
                    },
                    "stage2": {
                        "state": "done",
                        "at": snapshot.get("captured_at"),
                        "label": f"{STAGE2_TIME[:5]} 竞价",
                        "detail": f"旧面板竞价截面 {len(snapshot.get('samples') or {})} 只，可一键导入",
                    },
                },
                "result_action": result["action"],
                "errors": {},
            },
            "result": result,
            "auction_snapshot": snapshot,
            "stage1_meta": {
                "frozen_at": at,
                "payload_sha256": legacy["stage1"]["payload_sha256"],
                "event": payload["event"],
                "theme_name": payload["theme_meta"].get("name", payload["event"]["theme_id"]),
                "macro_sentiment_quantile": payload.get("macro_sentiment_quantile"),
                "config": payload.get("config", {}),
                "sources": payload.get("sources", {}),
            },
        }
    if fixture_path is not None:
        fixture = load_fixture(fixture_path)
        snapshot = copy.deepcopy(fixture["auction_snapshot"])
        result = evaluate_snapshot(fixture["stage1_payload"], snapshot)
        payload = fixture["stage1_payload"]
        at1 = fixture["stage1"].get("frozen_at")
        at2 = snapshot.get("captured_at")
        return {
            "trade_date": trade_date,
            "mode": "builtin_replay",
            "status": {
                "schema_version": SCHEMA_VERSION,
                "trade_date": trade_date,
                "mode": "builtin_replay",
                "updated_at": now_iso(),
                "stages": {
                    "stage1": {
                        "state": "done",
                        "at": at1,
                        "label": f"{STAGE1_TIME[:5]} 冻结",
                        "detail": f"内置真实回放夹具：冻结 {len(payload['histories'])} 只成员 T-1 历史",
                    },
                    "stage2": {
                        "state": "done",
                        "at": at2,
                        "label": f"{STAGE2_TIME[:5]} 竞价",
                        "detail": "内置真实回放夹具：09:25 竞价截面",
                    },
                },
                "result_action": result["action"],
                "errors": {},
            },
            "result": result,
            "auction_snapshot": snapshot,
            "stage1_meta": {
                "frozen_at": at1,
                "payload_sha256": fixture["stage1"]["payload_sha256"],
                "event": payload["event"],
                "theme_name": payload["theme_meta"].get("name", payload["event"]["theme_id"]),
                "macro_sentiment_quantile": payload.get("macro_sentiment_quantile"),
                "config": payload.get("config", {}),
                "sources": payload.get("sources", {}),
            },
        }
    return None


def get_state(
    root: str | Path,
    *,
    trade_date: str | None = None,
    fixture_dir: str | Path | None = None,
) -> dict:
    fixtures = _fixture_paths(fixture_dir)
    runs_root = hub_root(root) / "runs"
    run_dates = (
        {path.name for path in runs_root.iterdir() if path.is_dir()}
        if runs_root.is_dir()
        else set()
    )
    legacy_dates: set[str] = set()
    try:
        legacy = _load_legacy_panel(root)
        if legacy is not None:
            legacy_dates.add(legacy["trade_date"])
    except (HubRuntimeError, ValueError, KeyError, TypeError, OSError):
        legacy_dates = set()
    available = sorted(run_dates | set(fixtures) | legacy_dates, reverse=True)
    selected = _normalize_date(trade_date) if trade_date else (available[0] if available else None)

    active = None
    errors: list[str] = []
    if selected:
        try:
            active = _state_from_files(
                root,
                selected,
                run_dir(root, selected),
                fixtures.get(selected),
            )
        except (
            HubRuntimeError,
            ValueError,
            KeyError,
            TypeError,
            OSError,
            json.JSONDecodeError,
        ) as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            # 运行目录损坏时要展示失败状态，不能悄悄回退到夹具。
            if (runs_root / selected).is_dir():
                status_path = runs_root / selected / "status.json"
                status = _read_json(status_path) if status_path.is_file() else None
                active = {
                    "trade_date": selected,
                    "mode": "invalid",
                    "status": status
                    or {
                        "schema_version": SCHEMA_VERSION,
                        "trade_date": selected,
                        "mode": "invalid",
                        "updated_at": now_iso(),
                        "stages": {},
                        "errors": {"integrity": errors[-1]},
                    },
                    "result": None,
                    "auction_snapshot": None,
                    "stage1_meta": None,
                }
        if active is None and (runs_root / selected).is_dir():
            status_path = runs_root / selected / "status.json"
            status = _read_json(status_path) if status_path.is_file() else None
            active = {
                "trade_date": selected,
                "mode": (status or {}).get("mode", "pending"),
                "status": status
                or {
                    "schema_version": SCHEMA_VERSION,
                    "trade_date": selected,
                    "mode": "pending",
                    "updated_at": now_iso(),
                    "stages": {},
                    "errors": {},
                },
                "result": None,
                "auction_snapshot": None,
                "stage1_meta": None,
            }
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "available_dates": available,
        "selected_date": selected,
        "active": active,
        "scheduler_defaults": {
            "timezone": "Asia/Shanghai",
            "stage1_time": STAGE1_TIME,
            "stage2_time": STAGE2_TIME,
            "weekdays_only": True,
            "missed_stage2_policy": "不迟到补跑",
        },
        "errors": errors,
    }


def get_state_with_dryrun(
    root: str | Path,
    *,
    trade_date: str | None = None,
    fixture_dir: str | Path | None = None,
    dryrun: bool = False,
) -> dict:
    """演练态优先读取隔离 stage_runtime；无演练产物时只读回退正式状态。"""
    formal = get_state(root, trade_date=trade_date, fixture_dir=fixture_dir)
    if not dryrun:
        formal["dry_run_stage"] = False
        return formal
    dry_root = dryrun_stage_root(root)
    runs_root = dry_root / "output" / "research-hub" / "runs"
    dry_dates = sorted(
        {
            path.name for path in runs_root.iterdir()
            if path.is_dir() and (
                (path / "status.json").is_file() or (path / "result.json").is_file()
            )
        },
        reverse=True,
    ) if runs_root.is_dir() else []
    selected = _normalize_date(trade_date) if trade_date else None
    if selected is None:
        formal_date = formal.get("selected_date")
        selected = formal_date if formal_date in dry_dates else (dry_dates[0] if dry_dates else None)
    if selected and selected in dry_dates:
        isolated = get_state(dry_root, trade_date=selected, fixture_dir=None)
        if isolated.get("active") is not None:
            isolated["active"]["dry_run_stage"] = True
            isolated["dry_run_stage"] = True
            isolated["selected_date"] = selected
            isolated["available_dates"] = sorted(
                set(formal.get("available_dates") or []) | set(dry_dates), reverse=True
            )
            return isolated
    formal["dry_run_stage"] = False
    return formal


def write_failure_status(
    root: str | Path,
    trade_date: str,
    stage: str,
    error: str,
    *,
    mode: str = "live",
) -> None:
    trade_date = _normalize_date(trade_date)
    directory = run_dir(root, trade_date)
    status_path = directory / "status.json"
    if status_path.is_file():
        try:
            status = _read_json(status_path)
        except (HubRuntimeError, OSError, ValueError, TypeError):
            status = {}
    else:
        status = {}
    status.setdefault("schema_version", SCHEMA_VERSION)
    status["trade_date"] = trade_date
    status["mode"] = status.get("mode") or mode
    status["updated_at"] = now_iso()
    stages = status.setdefault("stages", {})
    stages.setdefault(
        "stage1",
        {
            "state": "pending",
            "at": None,
            "label": f"{STAGE1_TIME[:5]} 冻结",
            "detail": "尚未产出",
        },
    )
    stages.setdefault(
        "stage2",
        {
            "state": "pending",
            "at": None,
            "label": f"{STAGE2_TIME[:5]} 竞价",
            "detail": "尚未产出",
        },
    )
    stages[stage] = {
        "state": "error",
        "at": now_iso(),
        "label": stages[stage].get("label", stage),
        "detail": error[:500],
    }
    status.setdefault("errors", {})[stage] = error[:800]
    atomic_write_json(status_path, status)
