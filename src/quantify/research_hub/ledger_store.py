from __future__ import annotations

"""实盘账本：只读 portfolio-tracker 持仓底账 + 不可变策略成交流水。

本模块只依赖 Python 标准库。PyYAML 可用时优先读取 holdings.yaml；被禁用或缺失
时自动回退内置轻量解析器，兼容 manage_holdings.py 生成的中文键与列表结构。
"""

import csv
import hashlib
import json
import os
import re
import shutil
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from .common import atomic_write_json, now_shanghai, read_json, shanghai_iso, today_shanghai

STRATEGY_SOURCES = [
    "theme_catalyst",
    "stock_momentum",
    "etf_rotation",
    "futures_cta",
    "manual_value",
]
ASSET_CLASS_BY_SOURCE = {
    "theme_catalyst": "A_STOCK",
    "stock_momentum": "A_STOCK",
    "etf_rotation": "ETF",
    "futures_cta": "FUTURES",
    "manual_value": "A_STOCK",
}
REQUIRED_FILL_FIELDS = [
    "trade_date",
    "strategy_source",
    "symbol",
    "name",
    "direction",
    "action",
    "price",
    "quantity",
    "multiplier",
    "fee",
    "signal_ref",
    "note",
]
CADENCES = {"daily", "weekly", "monthly", "quarterly", "yearly"}


def _ledger_dir(root: Path, dry_run: bool = False) -> Path:
    if dry_run:
        return root / "output" / "research-hub" / "_dryrun" / "ledger"
    return root / "output" / "research-hub" / "ledger"


def _fills_path(root: Path, dry_run: bool = False) -> Path:
    return _ledger_dir(root, dry_run) / "fills.jsonl"


def _meta_path(root: Path, dry_run: bool = False) -> Path:
    return _ledger_dir(root, dry_run) / "ledger_meta.json"


def current_period(cadence: str, now: date) -> str:
    if cadence == "quarterly":
        return f"{now.year}-Q{(now.month - 1) // 3 + 1}"
    if cadence == "daily":
        return now.strftime("%Y-%m-%d")
    if cadence == "weekly":
        iso = now.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if cadence == "monthly":
        return now.strftime("%Y-%m")
    if cadence == "yearly":
        return str(now.year)
    raise ValueError(f"未知 cadence: {cadence}")


def _parse_scalar(raw: str) -> Any:
    text = raw.strip()
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text[1:-1]
    if " #" in text and not text.startswith("#"):
        text = text.split(" #", 1)[0].rstrip()
    if text in {"", "null", "Null", "NULL", "~"}:
        return None
    if text.lower() in {"true", "false"}:
        return text.lower() == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _parse_holdings_yaml(text: str) -> list[dict]:
    """解析 manage_holdings.py 生成的顶层 holdings 列表；仅需标量键值。"""
    holdings: list[dict] = []
    current: dict | None = None
    in_holdings = False
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        top = re.match(r"^holdings:\s*(.*?)\s*$", raw_line)
        if top:
            in_holdings = True
            current = None
            if top.group(1).replace(" ", "") == "[]":
                return []
            continue
        if not in_holdings:
            continue
        if not raw_line[:1].isspace():
            break
        start = re.match(r"^\s*-\s+([^:#][^:]*):\s*(.*)$", raw_line)
        if start:
            if current is not None:
                holdings.append(current)
            current = {}
            current[start.group(1).strip().strip("'\"")] = _parse_scalar(start.group(2))
            continue
        pair = re.match(r"^\s+([^:#][^:]*):\s*(.*)$", raw_line)
        if pair and current is not None:
            current[pair.group(1).strip().strip("'\"")] = _parse_scalar(pair.group(2))
    if current is not None:
        holdings.append(current)
    return holdings


def _load_yaml_holdings(path: Path) -> tuple[list[dict], str]:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
    except (ImportError, ModuleNotFoundError):
        yaml = None
    if yaml is not None and hasattr(yaml, "safe_load"):
        try:
            data = yaml.safe_load(text) or {}
            if isinstance(data, dict) and isinstance(data.get("holdings"), list):
                return data["holdings"], "pyyaml"
        except Exception:  # noqa: BLE001 - 第三方解析异常统一回退标准库解析
            return _parse_holdings_yaml(text), "stdlib"
    return _parse_holdings_yaml(text), "stdlib"


def _latest_quote(root: Path, code: str) -> dict | None:
    store = root / "output" / "quotes-store"
    if not store.is_dir():
        return None
    prefix = str(code).split(".")[0]
    candidates = [store / f"{code}.csv"]
    candidates.extend(sorted(store.glob(f"{prefix}.*.csv")))
    candidates.append(store / f"{prefix}.csv")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            with path.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
        except OSError:
            continue
        if not rows:
            continue
        rows.sort(key=lambda row: str(row.get("trade_date") or ""))
        close = rows[-1].get("close")
        try:
            price = float(close)
        except (TypeError, ValueError):
            continue
        return {
            "price": price,
            "trade_date": rows[-1].get("trade_date"),
            "rt": str(rows[-1].get("rt") or "").strip() == "1",
            "file": str(path.relative_to(root)),
        }
    return None


def _latest_futures_quote(root: Path, symbol: str) -> dict | None:
    cache = root / "output" / "futures-signal" / "cache"
    path = cache / f"{str(symbol).replace('.', '_')}.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        series = payload.get("series") or []
        last = series[-1]
        return {
            "price": float(last["raw_close"]),
            "trade_date": last.get("trade_date"),
            "rt": False,
            "file": str(path.relative_to(root)),
        }
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError, IndexError):
        return None


def _valuation_bounds(value: Any) -> tuple[float | None, float | None, float | None]:
    if value is None or value == "":
        return None, None, None
    if isinstance(value, (int, float)):
        return float(value), float(value), float(value)
    numbers = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", str(value).replace(",", ""))]
    if not numbers:
        return None, None, None
    return min(numbers), max(numbers), sum(numbers) / len(numbers)


def _to_number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_holdings_view(root: str | Path, today: date | None = None) -> dict:
    root = Path(root).resolve()
    today = today or today_shanghai()
    path = root / "output" / "portfolio" / "holdings.yaml"
    if not path.is_file():
        return {
            "status": "empty",
            "count": 0,
            "due_count": 0,
            "items": [],
            "parser": None,
            "missing_file": True,
            "guidance": "尚未初始化 portfolio-tracker 持仓底账；先由 manage_holdings.py 创建 holdings.yaml。",
        }
    raw_items, parser = _load_yaml_holdings(path)
    items: list[dict] = []
    due_count = 0
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        code = str(raw.get("code") or "").strip()
        cadence = str(raw.get("cadence") or "monthly").strip()
        if cadence not in CADENCES:
            raise ValueError(f"持仓 {code} cadence 非法：{cadence}")
        period = current_period(cadence, today)
        last_update = raw.get("last_update")
        due = last_update is None or str(last_update) != period
        if due:
            due_count += 1
        valuation_low, valuation_high, valuation_mid = _valuation_bounds(raw.get("估值价格"))
        quote = _latest_quote(root, code)
        quote_price = quote["price"] if quote else None
        sheet_price = _to_number(raw.get("现价"))
        price = quote_price if quote_price is not None else sheet_price
        quantity = _to_number(raw.get("数量"))
        cost_price = _to_number(raw.get("建仓价"))
        market_value = price * quantity if price is not None and quantity is not None else None
        unrealized_pnl = (
            (price - cost_price) * quantity
            if price is not None and cost_price is not None and quantity is not None
            else None
        )
        gap_pct = (
            (price / valuation_mid - 1.0) * 100.0
            if price is not None and valuation_mid and valuation_mid > 0
            else None
        )
        investment_type = raw.get("投资类型")
        warning = None
        if (
            investment_type == "投资"
            and price is not None
            and valuation_high
            and price > valuation_high * 1.10
        ):
            warning = "现价显著高于估值区间上限 10% 以上，复核是否滑向投机纪律"
        items.append({
            "code": code,
            "name": raw.get("name") or "",
            "investment_type": investment_type,
            "valuation_method": raw.get("估值方式"),
            "valuation_price": raw.get("估值价格"),
            "valuation_low": valuation_low,
            "valuation_high": valuation_high,
            "valuation_mid": valuation_mid,
            "sheet_price": sheet_price,
            "market_price": price,
            "price_source": "quotes-store" if quote else ("holdings.yaml" if sheet_price is not None else None),
            "quote_trade_date": quote.get("trade_date") if quote else None,
            "quote_is_rt": bool(quote and quote.get("rt")),
            "conclusion": raw.get("结论"),
            "updated_at": raw.get("更新时点"),
            "cadence": cadence,
            "last_update": last_update,
            "current_period": period,
            "due": due,
            "status": "DUE(该复核)" if due else "ok(周期内)",
            "cost_price": cost_price,
            "quantity": quantity,
            "market_value": market_value,
            "unrealized_pnl": unrealized_pnl,
            "valuation_gap_pct": gap_pct,
            "discipline_warning": warning,
            "note": raw.get("备注"),
        })
    items.sort(key=lambda item: (not item["due"], item["code"]))
    return {
        "status": "ok" if items else "empty",
        "count": len(items),
        "due_count": due_count,
        "items": items,
        "parser": parser,
        "missing_file": False,
        "as_of": today.isoformat(),
    }


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_audit_lines(root: Path, dry_run: bool = False) -> tuple[list[dict], list[str]]:
    path = _fills_path(root, dry_run)
    if not path.is_file():
        return [], []
    records: list[dict] = []
    raw_lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw_lines.append(line)
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"fills.jsonl 第 {len(raw_lines)} 行 JSON 损坏：{exc}") from exc
    return records, raw_lines


def _append_record(root: Path, record: dict, dry_run: bool = False) -> dict:
    path = _fills_path(root, dry_run)
    path.parent.mkdir(parents=True, exist_ok=True)
    records, raw_lines = _read_audit_lines(root, dry_run)
    _ = records
    prev_hash = hashlib.sha256(raw_lines[-1].encode("utf-8")).hexdigest() if raw_lines else ""
    record = dict(record)
    record["prev_hash"] = prev_hash
    record["record_hash"] = hashlib.sha256(_canonical(record).encode("utf-8")).hexdigest()
    line = _canonical(record) + "\n"
    fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    return record


def _validate_fill(payload: dict) -> dict:
    missing = [field for field in REQUIRED_FILL_FIELDS if field not in payload]
    if missing:
        raise ValueError("成交记录缺少必填字段：" + ", ".join(missing))
    source = str(payload["strategy_source"])
    if source not in STRATEGY_SOURCES:
        raise ValueError(f"strategy_source 不在枚举内：{source}")
    direction = str(payload["direction"]).upper()
    action = str(payload["action"]).upper()
    if direction not in {"LONG", "SHORT"}:
        raise ValueError("direction 仅支持 LONG/SHORT")
    if action not in {"OPEN", "ADD", "CLOSE", "REDUCE"}:
        raise ValueError("action 仅支持 OPEN/ADD/CLOSE/REDUCE")
    trade_date = str(payload["trade_date"])
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", trade_date):
        raise ValueError("trade_date 须为 YYYY-MM-DD")
    price = float(payload["price"])
    quantity = float(payload["quantity"])
    multiplier = float(payload["multiplier"])
    fee = float(payload["fee"])
    if price <= 0 or quantity <= 0 or multiplier <= 0 or fee < 0:
        raise ValueError("price/quantity/multiplier 须为正数，fee 须为非负数")
    if not str(payload["symbol"]).strip() or not str(payload["name"]).strip():
        raise ValueError("symbol/name 不能为空")
    if not str(payload["signal_ref"]).strip():
        raise ValueError("signal_ref 不能为空")
    signal_ref_price = payload.get("signal_ref_price")
    if signal_ref_price not in {None, ""}:
        signal_ref_price = float(signal_ref_price)
        if signal_ref_price <= 0:
            raise ValueError("signal_ref_price 须为正数")
    else:
        signal_ref_price = None
    asset_class = str(payload.get("asset_class") or ASSET_CLASS_BY_SOURCE[source]).upper()
    if asset_class not in {"A_STOCK", "ETF", "FUTURES"}:
        raise ValueError(f"asset_class 非法：{asset_class}")
    return {
        "trade_date": trade_date,
        "strategy_source": source,
        "asset_class": asset_class,
        "symbol": str(payload["symbol"]).strip(),
        "name": str(payload["name"]).strip(),
        "direction": direction,
        "action": action,
        "price": price,
        "quantity": quantity,
        "multiplier": multiplier,
        "fee": fee,
        "signal_ref": str(payload["signal_ref"]).strip(),
        "signal_ref_price": signal_ref_price,
        "note": str(payload.get("note") or ""),
        "void_of": None,
    }


def record_fill(root: str | Path, payload: dict, *, dry_run: bool = False) -> dict:
    root = Path(root).resolve()
    clean = _validate_fill(payload)
    now = now_shanghai()
    suffix = uuid.uuid4().hex[:6]
    record = {
        "fill_id": f"fill_{now.strftime('%Y%m%d_%H%M%S')}_{suffix}",
        "recorded_at": now.isoformat(timespec="seconds"),
        **clean,
    }
    return _append_record(root, record, dry_run)


def void_fill(root: str | Path, fill_id: str, reason: str, *, dry_run: bool = False) -> dict:
    root = Path(root).resolve()
    if not str(fill_id).strip():
        raise ValueError("void_fill 必须提供 fill_id")
    records, _ = _read_audit_lines(root, dry_run)
    target = next((row for row in records if row.get("fill_id") == fill_id), None)
    if target is None:
        raise ValueError(f"找不到待冲正流水：{fill_id}")
    if target.get("void_of"):
        raise ValueError("冲正记录本身不可再次冲正")
    if any(row.get("void_of") == fill_id for row in records):
        raise ValueError(f"流水 {fill_id} 已冲正")
    if not str(reason).strip():
        raise ValueError("void_fill 必须填写冲正原因")
    now = now_shanghai()
    record = {
        "fill_id": f"fill_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}",
        "recorded_at": now.isoformat(timespec="seconds"),
        "trade_date": now.date().isoformat(),
        "strategy_source": target.get("strategy_source"),
        "asset_class": target.get("asset_class"),
        "symbol": target.get("symbol"),
        "name": target.get("name"),
        "direction": target.get("direction"),
        "action": "VOID",
        "price": 0.0,
        "quantity": 0.0,
        "multiplier": 1.0,
        "fee": 0.0,
        "signal_ref": target.get("signal_ref"),
        "signal_ref_price": None,
        "note": str(reason).strip(),
        "void_of": fill_id,
    }
    return _append_record(root, record, dry_run)


def update_meta(root: str | Path, payload: dict, *, dry_run: bool = False) -> dict:
    root = Path(root).resolve()
    path = _meta_path(root, dry_run)
    meta = read_json(path, {}) or {}
    for key in ("equity_capital", "futures_capital"):
        if key in payload:
            value = float(payload[key])
            if value < 0:
                raise ValueError(f"{key} 须为非负数")
            meta[key] = value
    if "note" in payload:
        meta["note"] = str(payload["note"] or "")
    meta["updated_at"] = shanghai_iso()
    atomic_write_json(path, meta)
    return meta


def _trade_side_lots(direction: str, action: str, quantity: float) -> tuple[int, float]:
    """返回 (持仓符号, 有符号数量变动)。direction 表示持仓方向。"""
    if direction == "LONG":
        sign = 1
        delta = -quantity if action in {"CLOSE", "REDUCE"} else quantity
    else:
        sign = -1
        delta = quantity if action in {"CLOSE", "REDUCE"} else -quantity
    return sign, delta


def _slippage_bps(record: dict) -> float | None:
    ref = record.get("signal_ref_price")
    if ref is None:
        return None
    ref = float(ref)
    price = float(record["price"])
    direction = str(record["direction"])
    action = str(record["action"])
    # 买入侧：多头开/加、空头平/减；卖出侧反之。正数表示相对信号价的执行滑点成本。
    buy_side = (direction == "LONG" and action in {"OPEN", "ADD"}) or (
        direction == "SHORT" and action in {"CLOSE", "REDUCE"}
    )
    trade_sign = 1.0 if buy_side else -1.0
    return round(trade_sign * (price - ref) / ref * 10_000.0, 4)


def build_ledger(root: str | Path, today: date | None = None, *, dry_run: bool = False) -> dict:
    root = Path(root).resolve()
    today = today or today_shanghai()
    holdings = load_holdings_view(root, today)
    records, _ = _read_audit_lines(root, dry_run)
    voided_ids = {row.get("void_of") for row in records if row.get("void_of")}
    voided_by = {row.get("void_of"): row.get("fill_id") for row in records if row.get("void_of")}
    active = [
        row for row in records
        if not row.get("void_of") and row.get("fill_id") not in voided_ids
    ]

    positions: dict[tuple[str, str], dict] = {}
    attribution: dict[str, dict] = {
        source: {"realized_pnl": 0.0, "fees": 0.0, "unrealized_pnl": 0.0, "total_pnl": 0.0}
        for source in STRATEGY_SOURCES
    }
    for rec in active:
        source = rec.get("strategy_source")
        symbol = rec.get("symbol")
        key = (source, symbol)
        state = positions.setdefault(key, {
            "strategy_source": source,
            "asset_class": rec.get("asset_class"),
            "symbol": symbol,
            "name": rec.get("name"),
            "signed_qty": 0.0,
            "avg_cost": 0.0,
            "multiplier": float(rec.get("multiplier") or 1.0),
            "realized_pnl": 0.0,
            "fees": 0.0,
        })
        direction = str(rec["direction"]).upper()
        action = str(rec["action"]).upper()
        qty = float(rec["quantity"])
        price = float(rec["price"])
        mult = float(rec.get("multiplier") or 1.0)
        fee = float(rec.get("fee") or 0.0)
        _position_sign, delta = _trade_side_lots(direction, action, qty)
        old_qty = float(state["signed_qty"])
        old_avg = float(state["avg_cost"])
        state["fees"] += fee
        state["realized_pnl"] -= fee
        if abs(old_qty) < 1e-12:
            if action in {"CLOSE", "REDUCE"}:
                raise ValueError(f"{rec.get('fill_id')} 在无持仓时平仓")
            state["signed_qty"] = delta
            state["avg_cost"] = price
            state["multiplier"] = mult
        elif (old_qty > 0) == (delta > 0):
            new_qty = old_qty + delta
            state["avg_cost"] = (
                old_avg * abs(old_qty) + price * abs(delta)
            ) / abs(new_qty)
            state["signed_qty"] = new_qty
        else:
            close_qty = min(abs(old_qty), abs(delta))
            state["realized_pnl"] += (price - old_avg) * (close_qty if old_qty > 0 else -close_qty) * mult
            remaining = old_qty + delta
            if abs(remaining) < 1e-12:
                state["signed_qty"] = 0.0
                state["avg_cost"] = 0.0
            elif (remaining > 0) == (old_qty > 0):
                state["signed_qty"] = remaining
            else:
                state["signed_qty"] = remaining
                state["avg_cost"] = price
                state["multiplier"] = mult

    position_rows: list[dict] = []
    for state in positions.values():
        if abs(state["signed_qty"]) < 1e-12:
            continue
        quote = (
            _latest_futures_quote(root, state["symbol"])
            if state["asset_class"] == "FUTURES"
            else _latest_quote(root, state["symbol"])
        )
        mark = quote["price"] if quote else None
        signed_qty = state["signed_qty"]
        direction = "LONG" if signed_qty > 0 else "SHORT"
        quantity = abs(signed_qty)
        multiplier = float(state["multiplier"] or 1.0)
        unrealized = (
            (mark - state["avg_cost"]) * signed_qty * multiplier
            if mark is not None else None
        )
        row = {
            "strategy_source": state["strategy_source"],
            "asset_class": state["asset_class"],
            "symbol": state["symbol"],
            "name": state["name"],
            "direction": direction,
            "quantity": round(quantity, 8),
            "avg_cost": round(state["avg_cost"], 6),
            "multiplier": multiplier,
            "market_price": mark,
            "quote_trade_date": quote.get("trade_date") if quote else None,
            "market_value": round(quantity * mark * multiplier, 4) if mark is not None else None,
            "realized_pnl": round(state["realized_pnl"], 4),
            "unrealized_pnl": round(unrealized, 4) if unrealized is not None else None,
            "fees": round(state["fees"], 4),
        }
        row["total_pnl"] = round(
            row["realized_pnl"] + (row["unrealized_pnl"] or 0.0), 4
        )
        position_rows.append(row)
        attr = attribution[state["strategy_source"]]
        attr["realized_pnl"] += state["realized_pnl"]
        attr["fees"] += state["fees"]
        if unrealized is not None:
            attr["unrealized_pnl"] += unrealized

    # 已清仓策略的已实现盈亏也要归因。
    flat_realized = {
        source: {"realized_pnl": 0.0, "fees": 0.0}
        for source in STRATEGY_SOURCES
    }
    for state in positions.values():
        flat_realized[state["strategy_source"]]["realized_pnl"] += state["realized_pnl"]
        flat_realized[state["strategy_source"]]["fees"] += state["fees"]
    for source in STRATEGY_SOURCES:
        attribution[source]["realized_pnl"] = round(flat_realized[source]["realized_pnl"], 4)
        attribution[source]["fees"] = round(flat_realized[source]["fees"], 4)
        attribution[source]["unrealized_pnl"] = round(attribution[source]["unrealized_pnl"], 4)
        attribution[source]["total_pnl"] = round(
            attribution[source]["realized_pnl"]
            + attribution[source]["unrealized_pnl"],
            4,
        )

    audit: list[dict] = []
    for rec in records:
        item = dict(rec)
        item["voided"] = bool(
            rec.get("void_of") or rec.get("fill_id") in voided_ids
        )
        item["void_record"] = bool(rec.get("void_of"))
        item["voided_by"] = voided_by.get(rec.get("fill_id"))
        item["slippage_bps"] = (
            None if item["voided"] else _slippage_bps(rec)
        )
        audit.append(item)

    meta = read_json(_meta_path(root, dry_run), {}) or {}
    realized_total = sum(attr["realized_pnl"] for attr in attribution.values())
    unreal_total = sum(attr["unrealized_pnl"] for attr in attribution.values())
    fees_total = sum(attr["fees"] for attr in attribution.values())
    market_value_total = sum(
        row["market_value"] for row in position_rows if row["market_value"] is not None
    )
    missing_quotes = [
        row["symbol"] for row in position_rows if row["market_price"] is None
    ]
    gaps: list[str] = []
    if holdings.get("missing_file"):
        gaps.append("未找到 output/portfolio/holdings.yaml")
    if missing_quotes:
        gaps.append("持仓缺本地最新标记价：" + ", ".join(missing_quotes))
    status = "ok" if position_rows or audit or holdings.get("count") else "empty"
    return {
        "schema_version": 1,
        "status": status,
        "as_of": today.isoformat(),
        "generated_at": shanghai_iso(),
        "source_mode": "dryrun_ledger" if dry_run else "local_ledger",
        "replay_available": True,
        "holdings": holdings,
        "positions": position_rows,
        "attribution": attribution,
        "totals": {
            "positions_count": len(position_rows),
            "holdings_count": holdings.get("count", 0),
            "due_count": holdings.get("due_count", 0),
            "realized_pnl": round(realized_total, 4),
            "unrealized_pnl": round(unreal_total, 4),
            "fees": round(fees_total, 4),
            "total_pnl": round(realized_total + unreal_total, 4),
            "market_value": round(market_value_total, 4),
        },
        "meta": meta,
        "audit": audit,
        "gaps": gaps,
        "guidance": None if status == "ok" else "尚无持仓底账与成交流水；可由 portfolio-tracker 维护底账，或人工确认录入真实成交。",
    }


def ledger_action(
    root: str | Path, action: str, payload: dict | None = None, *, dry_run: bool = False
) -> dict:
    payload = payload or {}
    if action == "record_fill":
        fill = record_fill(root, payload, dry_run=dry_run)
        return {"ok": True, "action": action, "fill": fill, "ledger": build_ledger(root, dry_run=dry_run)}
    if action == "void_fill":
        fill = void_fill(root, str(payload.get("fill_id") or ""), str(payload.get("note") or payload.get("reason") or ""), dry_run=dry_run)
        return {"ok": True, "action": action, "fill": fill, "ledger": build_ledger(root, dry_run=dry_run)}
    if action == "update_meta":
        meta = update_meta(root, payload, dry_run=dry_run)
        return {"ok": True, "action": action, "meta": meta, "ledger": build_ledger(root, dry_run=dry_run)}
    if action == "clear_dryrun":
        target = _ledger_dir(Path(root).resolve(), True)
        if target.exists():
            shutil.rmtree(target)
        return {"ok": True, "action": action, "ledger": build_ledger(root, dry_run=True)}
    raise ValueError("ledger action 仅支持 record_fill / void_fill / update_meta / clear_dryrun")
