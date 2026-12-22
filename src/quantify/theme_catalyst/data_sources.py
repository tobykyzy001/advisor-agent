from __future__ import annotations

"""题材催化两阶段运行所需的纯标准库数据适配。

数据口径：
- Tushare `daily`：T-1 收盘、最高价、前收、成交额；不复权字段只用于同一窗口内的
  涨停记忆与回撤统计，不跨除权事件拼接。
- Tushare `daily_basic`：T-1 及以前的换手率，用于累计换手消化判断。
- 腾讯 `qt.gtimg.cn` 盘口：09:25:02 实时快照的开盘价、成交量、成交额与买一封单。
- 东方财富 `trends2/get`：历史回放抓当日分时首条 09:30 行；东财把 09:25 竞价成交
  并入该行，09:31 起的 1 分钟 K 线成交量与“首条 + 当前分钟”一致，因此首条只作
  竞价截面，不混入连续竞价成交。

所有函数失败时显式抛错，由上层把阶段状态标为 failed，绝不补造缺失值。
"""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

TUSHARE_API = "https://api.tushare.pro"
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) research-hub/1.0",
    "Accept": "application/json,text/plain,*/*",
}


class DataSourceError(RuntimeError):
    """数据源不可达、权限缺失或截面不完整。"""


def shanghai_now() -> datetime:
    return datetime.now(SHANGHAI_TZ)


def compact_date(value: str | date) -> str:
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    text = str(value).strip()
    if re.fullmatch(r"\d{8}", text):
        return text
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text.replace("-", "")
    raise ValueError(f"交易日期格式应为 YYYY-MM-DD 或 YYYYMMDD：{value}")


def dashed_date(value: str | date) -> str:
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    raise ValueError(f"交易日期格式应为 YYYY-MM-DD 或 YYYYMMDD：{value}")


def read_token(token: str | None = None, root: str | Path = ".") -> str:
    if token and str(token).strip():
        return str(token).strip()
    env_token = os.getenv("TUSHARE_TOKEN", "").strip()
    if env_token:
        return env_token
    env_path = Path(root) / ".env"
    if env_path.is_file():
        match = re.search(
            r"^(?:export\s+)?TUSHARE_TOKEN\s*=\s*(.*)$",
            env_path.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if match:
            value = match.group(1).strip().strip("\"'")
            if value:
                return value
    raise DataSourceError("未找到 TUSHARE_TOKEN（参数、环境变量与工作区 .env 均为空）")


def _open_url(url: str, *, headers: dict[str, str] | None = None, timeout: float = 20.0):
    request = urllib.request.Request(url, headers={**DEFAULT_HEADERS, **(headers or {})})
    return urllib.request.urlopen(request, timeout=timeout)


def _request_bytes(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    retries: int = 2,
) -> bytes:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            request = urllib.request.Request(
                url, data=data, headers={**DEFAULT_HEADERS, **(headers or {})}
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
            # urllib 的断连/超时/SSL 异常统一重试后显式失败。
            last_error = exc
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
    raise DataSourceError(
        f"请求失败 {url.split('?', 1)[0]}：{type(last_error).__name__}: {last_error}"
    )


class TushareClient:
    """Tushare Pro JSON 协议的最小客户端。"""

    def __init__(self, token: str, timeout: float = 25.0):
        if not token:
            raise DataSourceError("Tushare token 为空")
        self.token = token
        self.timeout = timeout

    def call(self, api_name: str, params: dict[str, Any], fields: str) -> list[dict]:
        body = json.dumps(
            {"api_name": api_name, "token": self.token, "params": params, "fields": fields}
        ).encode("utf-8")
        raw = _request_bytes(
            TUSHARE_API,
            data=body,
            headers={"Content-Type": "application/json"},
            timeout=self.timeout,
        )
        payload = json.loads(raw.decode("utf-8"))
        if payload.get("code") != 0:
            raise DataSourceError(
                f"Tushare {api_name} 返回 code={payload.get('code')}：{payload.get('msg')}"
            )
        data = payload.get("data") or {}
        names = data.get("fields") or []
        items = data.get("items") or []
        return [dict(zip(names, row)) for row in items]

    def trade_calendar(self, start_date: str | date, end_date: str | date) -> list[str]:
        rows = self.call(
            "trade_cal",
            {
                "exchange": "SSE",
                "start_date": compact_date(start_date),
                "end_date": compact_date(end_date),
            },
            "cal_date,is_open,pretrade_date",
        )
        return sorted(str(row["cal_date"]) for row in rows if int(row.get("is_open", 0)) == 1)

    def daily(self, ts_code: str, start_date: str | date, end_date: str | date) -> list[dict]:
        rows = self.call(
            "daily",
            {
                "ts_code": ts_code,
                "start_date": compact_date(start_date),
                "end_date": compact_date(end_date),
            },
            "ts_code,trade_date,open,high,low,close,pre_close,pct_chg,vol,amount",
        )
        return sorted(rows, key=lambda row: str(row["trade_date"]))

    def daily_basic(
        self, ts_code: str, start_date: str | date, end_date: str | date
    ) -> list[dict]:
        rows = self.call(
            "daily_basic",
            {
                "ts_code": ts_code,
                "start_date": compact_date(start_date),
                "end_date": compact_date(end_date),
            },
            "ts_code,trade_date,turnover_rate,circ_mv,total_mv",
        )
        return sorted(rows, key=lambda row: str(row["trade_date"]))


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def build_memory_input(
    ts_code: str,
    daily_rows: list[dict],
    basic_rows: list[dict],
    trade_dates: list[str],
    trade_date: str,
    board_limit: float,
) -> dict:
    """只用 T-1 及以前的日线构造 HistoricalMemoryInput 与市场上下文。"""
    target = compact_date(trade_date)
    window = [d for d in sorted(trade_dates) if d < target][-250:]
    if len(window) < 20:
        raise DataSourceError(f"{ts_code} 截止 {trade_date} 的交易日历不足 20 日")
    daily_by_date = {
        str(row["trade_date"]): row
        for row in daily_rows
        if str(row.get("trade_date", "")) < target
    }
    basic_by_date = {
        str(row["trade_date"]): row
        for row in basic_rows
        if str(row.get("trade_date", "")) < target
    }
    last_date = window[-1]
    if last_date not in daily_by_date:
        raise DataSourceError(f"{ts_code} 缺少 T-1 {last_date} 日线，无法冻结历史记忆")

    limit_threshold = float(board_limit) - 0.5
    limit_up_days_ago: list[int] = []
    streak = 0
    max_streak = 0
    for offset, day in enumerate(window):
        row = daily_by_date.get(day)
        pct_chg = _to_float(row.get("pct_chg")) if row else None
        is_limit_up = pct_chg is not None and pct_chg >= limit_threshold
        if is_limit_up:
            streak += 1
            max_streak = max(max_streak, streak)
            limit_up_days_ago.append(len(window) - offset)
        else:
            streak = 0
    limit_up_days_ago.reverse()

    # 阶段顶口径：近 60 个交易日内有涨停时，从“最近一轮涨停波段”的起点
    # 开始找最高价；波段内相邻涨停间隔 <=10 个交易日。只有近 60 日无涨停才回退
    # 250 日窗口最高价，避免把刚连板见顶的股票错误锚定到年初高点。
    recent_limit_days = [d for d in limit_up_days_ago if d <= 60]
    if recent_limit_days:
        wave_start_days_ago = recent_limit_days[0]
        for days_ago in recent_limit_days[1:]:
            if days_ago - wave_start_days_ago <= 10:
                wave_start_days_ago = days_ago
            else:
                break
        search_start_index = len(window) - wave_start_days_ago
        peak_scope = "recent_60d_limit_up_wave"
    else:
        wave_start_days_ago = None
        search_start_index = 0
        peak_scope = "250d_fallback"

    peak_index = search_start_index
    peak_price = -1.0
    for index in range(search_start_index, len(window)):
        day = window[index]
        row = daily_by_date.get(day)
        if not row:
            continue
        high = _to_float(row.get("high"))
        close = _to_float(row.get("close"))
        price = high if high is not None else (close if close is not None else -1.0)
        if price >= peak_price:
            peak_price = price
            peak_index = index
    trough_price = peak_price
    for day in window[peak_index:]:
        row = daily_by_date.get(day)
        if not row:
            continue
        low = _to_float(row.get("low"))
        close = _to_float(row.get("close"))
        candidate = low if low is not None else close
        if candidate is not None and candidate > 0:
            trough_price = min(trough_price, candidate)
    max_drawdown_since_peak = max(0.0, 1.0 - trough_price / peak_price) if peak_price > 0 else 0.0

    last_row = daily_by_date[last_date]
    last_close = _to_float(last_row.get("close"))
    if last_close is None or peak_price <= 0:
        raise DataSourceError(f"{ts_code} 日线收盘价或窗口峰值无效")
    drawdown_from_peak = max(0.0, 1.0 - last_close / peak_price)

    cum_turnover_pct = 0.0
    missing_turnover_days = 0
    for day in window[peak_index:]:
        basic = basic_by_date.get(day)
        turnover = _to_float(basic.get("turnover_rate")) if basic else None
        if turnover is None:
            missing_turnover_days += 1
        else:
            cum_turnover_pct += turnover
    if missing_turnover_days > 0:
        raise DataSourceError(
            f"{ts_code} 峰值以来有 {missing_turnover_days} 个交易日缺换手率，拒绝用默认值冒充真实数据"
        )

    prev_day_amt_wan = _to_float(last_row.get("amount"))
    if prev_day_amt_wan is None:
        raise DataSourceError(f"{ts_code} T-1 成交额缺失")
    # Tushare daily.amount 单位为千元；引擎竞价额单位为万元。
    prev_day_amt_wan = prev_day_amt_wan / 10.0
    recent_days = window[-20:]
    recent_amounts: list[float] = []
    for day in recent_days:
        row = daily_by_date.get(day)
        amount = _to_float(row.get("amount")) if row else None
        if amount is not None and amount > 0:
            recent_amounts.append(amount / 10.0)
    median_amt_20d = (
        float(median(recent_amounts))
        if len(recent_days) == 20 and len(recent_amounts) == 20
        else prev_day_amt_wan
    )
    ref_day_amt = min(
        max(prev_day_amt_wan, 0.5 * median_amt_20d),
        1.8 * median_amt_20d,
    )
    return {
        "memory_input": {
            "ts_code": ts_code,
            "limit_up_days_ago": limit_up_days_ago,
            "max_streak_250d": max_streak,
            "days_since_spike_peak": len(window) - 1 - peak_index,
            "drawdown_from_peak": round(drawdown_from_peak, 4),
            "cum_turnover_since_peak": round(cum_turnover_pct / 100.0, 4),
            "max_drawdown_since_peak": round(max_drawdown_since_peak, 4),
            "peak_price": round(peak_price, 4),
            "prev_close": round(last_close, 4),
        },
        "market_context": {
            "ts_code": ts_code,
            "trade_date": last_date,
            "prev_close": last_close,
            "prev_day_amt": round(prev_day_amt_wan, 4),
            "median_amt_20d": round(median_amt_20d, 4),
            "ref_day_amt": round(ref_day_amt, 4),
            "window_start": window[0],
            "window_end": window[-1],
            "window_trading_days": len(window),
            "peak_date": window[peak_index],
            "peak_price": peak_price,
            "turnover_window_days": len(window) - peak_index,
            "peak_scope": peak_scope,
            "wave_start_days_ago": wave_start_days_ago,
            "sources": ["tushare.daily", "tushare.daily_basic"],
        },
    }


def fetch_history_bundle(
    client: TushareClient,
    trade_date: str,
    members: list[dict],
) -> tuple[dict[str, dict], dict[str, dict], dict]:
    """抓取全部成员 T-1 及以前历史；返回 histories / market_context / 来源摘要。"""
    target_dashed = dashed_date(trade_date)
    target = date.fromisoformat(target_dashed)
    start = target - timedelta(days=540)
    calendar = client.trade_calendar(start, target)
    histories: dict[str, dict] = {}
    market_context: dict[str, dict] = {}
    for member in members:
        code = member["ts_code"]
        board_limit = float(member.get("board_limit", 20.0 if member.get("tier") == "elastic_20cm" else 10.0))
        daily_rows = client.daily(code, start, target)
        basic_rows = client.daily_basic(code, start, target)
        bundle = build_memory_input(
            code, daily_rows, basic_rows, calendar, trade_date, board_limit
        )
        histories[code] = bundle["memory_input"]
        market_context[code] = bundle["market_context"]
    source = {
        "provider": "tushare",
        "apis": ["trade_cal", "daily", "daily_basic"],
        "window_start": start.isoformat(),
        "window_end": target_dashed,
        "point_in_time": f"仅使用 {target_dashed} 之前已收盘的数据；T-1 为窗口内最后交易日",
        "units": {
            "prev_day_amt": "万元（daily.amount 千元 / 10）",
            "cum_turnover_since_peak": "倍（daily_basic.turnover_rate 百分数累加 / 100）",
        },
        "lot_rule": "pct_chg >= board_limit - 0.5 判涨停（主板 9.5%，科创/创业 19.5%）",
    }
    return histories, market_context, source


def _market_prefix(ts_code: str) -> tuple[str, str]:
    _code, _, suffix = ts_code.partition(".")
    if suffix == "SH":
        return "sh", "1"
    if suffix == "SZ":
        return "sz", "0"
    if suffix == "BJ":
        return "bj", "0"
    raise DataSourceError(f"无法识别的交易所后缀：{ts_code}")


def _parse_tencent_quote(text: str) -> list[str]:
    if '="' not in text:
        raise DataSourceError("腾讯盘口响应格式异常")
    payload = text.split('="', 1)[1].rsplit('"', 1)[0]
    parts = payload.split("~")
    if len(parts) < 50:
        raise DataSourceError(f"腾讯盘口字段不足：{len(parts)}")
    return parts


def fetch_tencent_live_auction(
    ts_code: str,
    trade_date: str,
    *,
    wait_seconds: float = 8.0,
    retry_interval: float = 0.8,
    timeout: float = 8.0,
) -> dict:
    """09:25:02 后读取腾讯实时盘口；只在报价时间进入当日 09:25 后返回。"""
    prefix, _ = _market_prefix(ts_code)
    symbol = f"{prefix}{ts_code.split('.')[0]}"
    target = compact_date(trade_date)
    deadline = time.monotonic() + max(0.0, wait_seconds)
    last_error = ""
    while True:
        try:
            raw = _request_bytes(
                f"https://qt.gtimg.cn/q={symbol}",
                headers={"Referer": "https://gu.qq.com/"},
                timeout=timeout,
                retries=0,
            ).decode("gbk", errors="replace")
            parts = _parse_tencent_quote(raw)
            quote_time = parts[30].strip()
            if not re.fullmatch(r"\d{14}", quote_time):
                raise DataSourceError(f"腾讯盘口时间戳无效：{quote_time!r}")
            if quote_time[:8] != target or quote_time[8:12] < "0925":
                raise DataSourceError(
                    f"腾讯报价时间 {quote_time} 尚未进入 {target} 09:25 竞价截面"
                )
            open_price = _to_float(parts[5])
            prev_close = _to_float(parts[4])
            volume_lots = _to_float(parts[6])
            amount_wan = _to_float(parts[37])
            if not open_price or not prev_close or volume_lots is None or amount_wan is None:
                raise DataSourceError("腾讯盘口竞价价量额字段为空")
            bid_price = _to_float(parts[9])
            bid_volume_lots = _to_float(parts[10])
            float_mcap_yi = _to_float(parts[44])
            bid_lock_ratio = 0.0
            if bid_price and bid_volume_lots and float_mcap_yi:
                bid_amount_yuan = bid_price * bid_volume_lots * 100.0
                bid_lock_ratio = round(
                    bid_amount_yuan / (float_mcap_yi * 100_000_000.0) * 100.0, 4
                )
            return {
                "ts_code": ts_code,
                "open_price": open_price,
                "prev_close": prev_close,
                "volume_lots": volume_lots,
                "auction_amt": amount_wan,
                "bid_lock_ratio": bid_lock_ratio,
                "quote_time": quote_time,
                "raw_fields": {
                    "name": parts[1],
                    "code": parts[2],
                    "open": parts[5],
                    "prev_close": parts[4],
                    "volume_lots": parts[6],
                    "amount_wan": parts[37],
                    "bid1_price": parts[9],
                    "bid1_volume_lots": parts[10],
                    "float_mcap_yi": parts[44],
                    "timestamp": parts[30],
                },
            }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if time.monotonic() >= deadline:
                raise DataSourceError(f"{ts_code} 实时竞价读取失败：{last_error}") from exc
            time.sleep(retry_interval)


def parse_eastmoney_first_sample(
    payload: dict,
    ts_code: str,
    trade_date: str,
) -> dict:
    """解析东财分时首条；仅接受目标交易日 09:30 行（承载 09:25 竞价）。"""
    data = payload.get("data") or {}
    trends = data.get("trends") or []
    if not trends:
        raise DataSourceError(f"{ts_code} 东财分时无数据")
    first = str(trends[0]).split(",")
    if len(first) < 7:
        raise DataSourceError(f"{ts_code} 东财首条分时字段不足")
    date_part, time_part = first[0].split(" ")
    target = dashed_date(trade_date)
    if date_part != target or time_part not in ("09:25", "09:30"):
        raise DataSourceError(
            f"{ts_code} 东财首条为 {first[0]}，不是目标日 {target} 的竞价承载行"
        )
    open_price = _to_float(first[1])
    volume_lots = _to_float(first[5])
    amount_yuan = _to_float(first[6])
    if open_price is None or volume_lots is None or amount_yuan is None:
        raise DataSourceError(f"{ts_code} 东财首条价量额为空")
    return {
        "ts_code": ts_code,
        "open_price": open_price,
        "volume_lots": volume_lots,
        "auction_amt": round(amount_yuan / 10_000.0, 4),
        "sample_time": first[0],
        "first_kline": str(first),
        "next_kline": str(trends[1]) if len(trends) > 1 else None,
    }


def fetch_eastmoney_history_first_sample(ts_code: str, trade_date: str) -> dict:
    """抓取东财当日分时首条，用于收盘后固化真实历史回放夹具。"""
    _, secid_prefix = _market_prefix(ts_code)
    code = ts_code.split(".")[0]
    query = urllib.parse.urlencode(
        {
            "secid": f"{secid_prefix}.{code}",
            "fields1": "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
            "ndays": 1,
            "iscr": 0,
        }
    )
    raw = _request_bytes(
        f"https://push2.eastmoney.com/api/qt/stock/trends2/get?{query}",
        headers={"Referer": "https://quote.eastmoney.com/"},
        timeout=20.0,
    )
    payload = json.loads(raw.decode("utf-8"))
    return parse_eastmoney_first_sample(payload, ts_code, trade_date)


def fetch_eastmoney_historical_auction(ts_code: str, trade_date: str) -> dict:
    """兼容命名：历史回放实际只读取东财当日分时首条，跨日历史须用已固化快照。"""
    return fetch_eastmoney_history_first_sample(ts_code, trade_date)
