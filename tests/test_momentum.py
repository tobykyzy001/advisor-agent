"""中期动量轮动策略的单元测试。

测试对象是自包含脚本 src/workspace-init/momentum_strategy.py 里的纯函数与主流程
（不依赖 quantify 包、不联网）。通过 importlib 把脚本当作模块导入，
保证测试的正是「分发出去的同一份算法真源」。

行情数据一律先写入临时目录里的本地 CSV 行情库（与 fetch_quotes.py 刷库后的
落盘结构一致），再由策略脚本直接读库计算——全程离线、不碰真实 output/ 目录。
"""
from __future__ import annotations

import csv
import importlib.util
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

# 把自包含脚本作为模块导入（脚本路径固定，纯标准库、可脱离 quantify 运行）
SCRIPT = Path(__file__).resolve().parents[1] / "src" / "workspace-init" / "momentum_strategy.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("momentum_strategy", SCRIPT)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["momentum_strategy"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


m = _load_module()
StrategyParams = m.StrategyParams
Decision = m.Decision
mom = m.mom
ma = m.ma
compute_metrics = m.compute_metrics
_filter = m._filter
market_regime = m.market_regime
rank_fast_slow = m.rank_fast_slow
build_target = m.build_target
rows_to_series = m.rows_to_series
apply_forward_adjust = m.apply_forward_adjust
Series = m.Series


@pytest.fixture
def params() -> StrategyParams:
    return StrategyParams()


# ─────────────────────────────────────────────────────────────────────────
# 基础区间动量 / 均线
# ─────────────────────────────────────────────────────────────────────────


def test_mom_basic():
    # close[-1]=220, close[-1-20]=200 → 10%
    closes = [100.0] * 10 + [200.0] + [210.0] * 19 + [220.0]
    assert mom(closes, 20) == pytest.approx(0.10, rel=1e-6)


def test_mom_insufficient_data():
    assert mom([1.0, 2.0, 3.0], 20) is None


def test_mom_zero_base():
    closes = [0.0] * 21
    assert mom(closes, 20) is None


def test_ma_basic():
    closes = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert ma(closes, 3) == pytest.approx(4.0)  # (3+4+5)/3


def test_ma_insufficient():
    assert ma([1.0, 2.0], 3) is None


# ─────────────────────────────────────────────────────────────────────────
# 构造确定性日线序列的辅助
# ─────────────────────────────────────────────────────────────────────────


def _bar(d: date, c: float, vol: float = 5000.0, pct_chg: float | None = None) -> dict:
    # 默认 vol=5000 手 × 100 股 × 100 元 = 5000 万元，高于 3000 万流动性门槛
    return {"trade_date": d.strftime("%Y%m%d"), "open": c, "high": c, "low": c,
            "close": c, "vol": vol, "pct_chg": pct_chg}


def _fill_pct(rows: list[dict]) -> list[dict]:
    """就地补齐与收盘价自洽的 pct_chg（%）：首行 0.0，其后 (close/prev-1)*100。

    填完后前复权序列与原收盘序列等比（锚定末根），适合构造「复权前后应无差异」的用例。
    """
    prev = None
    for r in rows:
        c = float(r["close"])
        if r.get("pct_chg") in (None, ""):
            r["pct_chg"] = 0.0 if not prev else (c / prev - 1) * 100
        prev = c
    return rows


def _series(symbol: str, rows: list[dict]) -> Series:
    """rows → Series，并应用前复权（断言链路完好——本文件默认喂自洽数据）。"""
    s = rows_to_series(symbol, rows)
    assert apply_forward_adjust(s) is True
    return s


def _make_series(symbol: str, n: int, start: float = 100.0, step: float = 1.0,
                 start_date: date = date(2024, 1, 1), day_step: int = 1) -> Series:
    """生成 n 根逐日 +step 的确定性序列（day_step 可拉开自然日跨度以通过次新门槛）。"""
    rows = []
    d = start_date
    for i in range(n):
        c = start + i * step
        rows.append(_bar(d, c))
        d = d + timedelta(days=day_step)
    return _series(symbol, _fill_pct(rows))


# ─────────────────────────────────────────────────────────────────────────
# 指标计算 / 历史门槛
# ─────────────────────────────────────────────────────────────────────────


def test_history_threshold():
    """历史不足 121 交易日 → has_history=False。"""
    s = _make_series("A.SH", 120)  # 只有 120 根
    d = compute_metrics(s, StrategyParams())
    assert d.has_history is False
    assert "不足" in "；".join(d.filter_reasons)


def test_compute_metrics_uptrend():
    """单调上涨序列：mom 全为正，现价高于 MA120，偏离 MA20、近5日均为正。"""
    s = _make_series("B.SH", 130, start=100.0, step=1.0)  # 最后收盘=229
    d = compute_metrics(s, StrategyParams())
    assert d.has_history is True
    assert d.mom20 > 0
    assert d.mom120 > 0
    assert d.mom60 > 0
    assert d.close == pytest.approx(229.0)
    assert d.dev_ma20 > 0
    assert d.rush5 > 0


# ─────────────────────────────────────────────────────────────────────────
# 三道过滤关
# ─────────────────────────────────────────────────────────────────────────


def test_filter_trend_below_ma120():
    """趋势关：收盘跌破 MA120 → 不合格。"""
    # 先涨后暴跌，使现价跌破 MA120
    rows = []
    d0 = date(2024, 1, 1)
    for i in range(125):
        rows.append(_bar(d0 + timedelta(days=i), 100.0 + i))       # 一路涨到 224
    for i in range(5):
        rows.append(_bar(d0 + timedelta(days=125 + i), 1.0))       # 暴跌到底
    s = _series("C.SH", _fill_pct(rows))
    dec = compute_metrics(s, StrategyParams())
    m._filter(dec, StrategyParams())
    assert dec.qualified is False
    assert any("MA120" in r for r in dec.filter_reasons)


def test_filter_rush_too_fast():
    """反追高关：近5日涨幅 > 24% → 不合格。"""
    rows = []
    d0 = date(2024, 1, 1)
    for i in range(125):
        rows.append(_bar(d0 + timedelta(days=i), 100.0))           # 长期 100 平稳
    for i in range(5):
        rows.append(_bar(d0 + timedelta(days=125 + i), 100.0 + (i + 1) * 10.0))  # 5日从100涨到150
    s = _series("D.SH", _fill_pct(rows))
    dec = compute_metrics(s, StrategyParams())
    m._filter(dec, StrategyParams())
    assert dec.qualified is False
    assert any("涨幅" in r or "24" in r for r in dec.filter_reasons)


def test_filter_dev_ma20_too_much():
    """反追高关：现价偏离 MA20 > 28% → 否决（近5日不涨但一次性跳高）。"""
    rows = []
    d0 = date(2024, 1, 1)
    for i in range(125):
        rows.append(_bar(d0 + timedelta(days=i), 100.0))  # 长期 100 平稳
    rows[-1] = _bar(d0 + timedelta(days=124), 150.0)  # 最后一天跳到 150
    s = _series("E.SH", _fill_pct(rows))
    dec = compute_metrics(s, StrategyParams())
    m._filter(dec, StrategyParams())
    assert dec.qualified is False
    assert any("MA20" in r for r in dec.filter_reasons)


def test_filter_pass():
    """平稳微升序列（满一年上市且成交额达标）：清洗关与三道过滤关全过。"""
    s = _make_series("F.SH", 130, start=100.0, step=0.2, day_step=3)  # 温和上涨，跨度 387 自然日
    dec = compute_metrics(s, StrategyParams())
    m._filter(dec, StrategyParams())
    assert dec.qualified is True
    assert dec.filter_reasons == []


# ─────────────────────────────────────────────────────────────────────────
# 大盘状态（mom60 中位数）
# ─────────────────────────────────────────────────────────────────────────


def test_market_regime_up():
    p = StrategyParams()
    decs = []
    for sym, step in [("A", 2.0), ("B", 1.5), ("C", 1.0)]:
        d = compute_metrics(_make_series(f"{sym}.SH", 130, step=step), p)
        d.mom60 = 0.15 if sym == "A" else 0.12 if sym == "B" else 0.05
        d.has_history = True
        decs.append(d)
    # 中位数 = 0.12 ≥ +5% → up
    assert market_regime(decs, p) == "up"


def test_market_regime_down():
    p = StrategyParams()
    decs = []
    for i in range(3):
        d = compute_metrics(_make_series(f"{chr(65+i)}.SH", 130, step=0.0), p)
        d.mom60 = -0.10 * (i + 1)  # -0.10, -0.20, -0.30
        d.has_history = True
        decs.append(d)
    assert market_regime(decs, p) == "down"


def test_market_regime_range():
    p = StrategyParams()
    decs = []
    for i in range(3):
        d = compute_metrics(_make_series(f"{chr(65+i)}.SH", 130, step=0.0), p)
        d.mom60 = 0.01 * (i + 1)  # 0.01, 0.02, 0.03 → 中位数 0.02
        d.has_history = True
        decs.append(d)
    assert market_regime(decs, p) == "range"


def test_market_regime_no_history():
    p = StrategyParams()
    d = compute_metrics(_make_series("X.SH", 10, step=0.0), p)
    assert market_regime([d], p) == "unknown"


# ─────────────────────────────────────────────────────────────────────────
# 双轨排名 + buffer24 + 快8慢8 补仓（宽度默认 8→16，2026-11-02 起）
# ─────────────────────────────────────────────────────────────────────────


def _mk_decision(ts, mom20, mom120, qualified=True) -> Decision:
    d = Decision(ts_code=ts, mom20=mom20, mom120=mom120, qualified=qualified,
                 has_history=True)
    return d


def test_rank_ties_by_ticker():
    """同分按 ts_code 字典序。"""
    d1 = _mk_decision("B.SH", 0.10, 0.05)
    d2 = _mk_decision("A.SH", 0.10, 0.05)
    d3 = _mk_decision("C.SH", 0.05, 0.10)
    rf, rs = rank_fast_slow([d1, d2, d3])
    # 快榜 mom20：A=B=0.10 同分 → A 在前；C=0.05 在后
    assert rf["A.SH"] == 1
    assert rf["B.SH"] == 2
    assert rf["C.SH"] == 3
    # 慢榜 mom120：C 最大
    assert rs["C.SH"] == 1
    assert rs["A.SH"] == 2
    assert rs["B.SH"] == 3


def test_build_target_fast8_slow8():
    """16 只合格：应按快8 + 慢8 补满（无老仓）。"""
    decs = [
        # 快榜强者（mom20 大）：F1~F8
        _mk_decision("F1.SH", 0.50, 0.02),
        _mk_decision("F2.SH", 0.45, 0.03),
        _mk_decision("F3.SH", 0.40, 0.01),
        _mk_decision("F4.SH", 0.35, 0.04),
        _mk_decision("F5.SH", 0.30, 0.05),
        _mk_decision("F6.SH", 0.25, 0.06),
        _mk_decision("F7.SH", 0.20, 0.07),
        _mk_decision("F8.SH", 0.15, 0.08),
        # 慢榜强者（mom120 大）：S1..S8
        _mk_decision("S1.SH", 0.08, 0.90),
        _mk_decision("S2.SH", 0.07, 0.85),
        _mk_decision("S3.SH", 0.06, 0.80),
        _mk_decision("S4.SH", 0.05, 0.75),
        _mk_decision("S5.SH", 0.04, 0.70),
        _mk_decision("S6.SH", 0.03, 0.65),
        _mk_decision("S7.SH", 0.02, 0.60),
        _mk_decision("S8.SH", 0.01, 0.55),
    ]
    target = build_target(decs, set(), StrategyParams())
    # 16 只全选
    assert len(target) == 16
    # 前8 = 快榜 F1..F8；后8 = 慢榜 S1..S8
    assert target[:8] == [f"F{i}.SH" for i in range(1, 9)]
    assert target[8:] == [f"S{i}.SH" for i in range(1, 9)]


def test_build_target_buffer_keeps_old():
    """老仓排名第 14（≤24）应被保留，即便不在前 16。"""
    decs = [_mk_decision(f"T{i:02d}.SH", 0.9 - i * 0.01, 0.9 - i * 0.01) for i in range(20)]
    # T00（0.90）最强，T13（0.77）第 14 名，仍在 buffer 24 内
    current = {"T13.SH"}
    target = build_target(decs, current, StrategyParams())
    assert "T13.SH" in target
    assert len(target) == 16


def test_build_target_buffer_drops_deep_old():
    """老仓落到第 28 名（>24）不入前两榜缓冲 → 被换掉。"""
    decs = [_mk_decision(f"T{i:02d}.SH", 0.9 - i * 0.01, 0.9 - i * 0.01) for i in range(30)]
    current = {"T27.SH"}  # 第 28 名，超 buffer24
    target = build_target(decs, current, StrategyParams())
    assert "T27.SH" not in target


def test_build_target_empty_pool():
    assert build_target([], set(), StrategyParams()) == []


# ─────────────────────────────────────────────────────────────────────────
# tushare 行 → Series 适配
# ─────────────────────────────────────────────────────────────────────────


def test_rows_to_series_dirty_and_sort():
    rows = [
        {"trade_date": "20250110", "close": 10.5, "open": 10, "high": 11, "low": 9,
         "vol": 100, "pct_chg": 1.0},
        {"trade_date": "20250109", "close": 10.0, "open": 10, "high": 11, "low": 9,
         "vol": 120, "pct_chg": 0.5},
        {"trade_date": "20250108", "close": None, "open": 10, "high": 11, "low": 9,
         "vol": 100, "pct_chg": 0.0},
    ]
    s = rows_to_series("G.SH", rows)
    assert len(s.bars) == 2  # 脏行被跳过
    assert s.bars[0].date.isoformat() == "2025-01-09"  # 升序


def test_rows_to_series_close_required():
    """缺 close 的行（即使其它 OHLC 全）也应被跳过——收盘价是策略硬依赖。"""
    s = rows_to_series("H.SH", [{"trade_date": "20250101", "open": 10, "high": 11, "low": 9, "vol": 100}])
    assert len(s.bars) == 0


# ─────────────────────────────────────────────────────────────────────────
# 共享行情库写入辅助（模拟 fetch_quotes.py 刷库后的落盘状态）
# ─────────────────────────────────────────────────────────────────────────


def _write_watchlist(tmp_path, codes) -> Path:
    wl = tmp_path / "watchlist.yaml"
    wl.write_text("\n".join(f"- ts_code: {c}\n  name: 测试" for c in codes) + "\n",
                  encoding="utf-8")
    return wl


def _write_store(store: Path, feeds: dict[str, list[dict]]) -> None:
    """按共享库格式把行情行合并写入 store/<ts_code>.csv（同日覆盖、升序、幂等）。"""
    for code, rows in feeds.items():
        fp = store / f"{code}.csv"
        by_date: dict[str, dict] = {}
        if fp.exists():
            with fp.open("r", encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    td = (r.get("trade_date") or "").strip()
                    if td:
                        by_date[td] = r
        for r in rows:
            by_date[str(r["trade_date"])] = r
        fp.parent.mkdir(parents=True, exist_ok=True)
        with fp.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(m.CSV_FIELDS)
            for td in sorted(by_date):
                r = by_date[td]
                w.writerow([r.get(k, "") for k in m.CSV_FIELDS])


# ─────────────────────────────────────────────────────────────────────────
# 大盘状态关开关（--market-guard）：下行默认冻结，可关闭照常选股（端到端）
# ─────────────────────────────────────────────────────────────────────────


def _decline_rebound_rows(n: int = 130, end: date | None = None) -> list[dict]:
    """构造「大盘下行但个股仍合格」的确定性行情：先平缓 → 中段尖峰 → 深跌 → 尾盘温和反弹。

    收盘曲线：60 根 100 → 10 根 108（尖峰）→ 50 根 88 → 10 根 86→95 温和反弹。
    验证口径（n=130 时）：mom60 = 95/108-1 ≈ -12%（< -5%，大盘判 down）；
    MA120 ≈ 94.875 < 收盘价 95（趋势关过）；偏离 MA20 ≈ 6.4%、近 5 日涨幅 ≈ 5.6%（反追高关过）。
    默认末根 = 今天（通过 10 自然日新鲜度门禁）；end 可整段平移窗口。
    """
    if end is None:
        end = date.today()
    closes = [100.0] * 60 + [108.0] * 10 + [88.0] * 50 + [86.0 + i for i in range(10)]
    assert len(closes) == n, "本用例固定 130 根窗口"
    # 每根间隔 3 自然日（共跨 387 自然日 ≥ 365 次新门槛），末根严格落在 end
    d0 = end - timedelta(days=(n - 1) * 3)
    return _fill_pct([_bar(d0 + timedelta(days=i * 3), c) for i, c in enumerate(closes)])


def _run_strategy(tmp_path, extra_args: list[str]):
    """以「3 只同形态合格股 + 老仓 OLD.SH」跑一轮完整策略，返回 (rc, 回写后的 state)。

    行情先写入临时行情库（末根=今天，模拟 fetch_quotes.py 刷库后的状态），
    策略脚本直接读库计算，全程不联网、不碰真实 output/ 目录。
    """
    codes = ["N1.SH", "N2.SH", "OLD.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    _write_store(store, {c: _decline_rebound_rows() for c in codes})
    state = tmp_path / "state.json"
    state.write_text(json.dumps({
        "as_of": "2024-06-01", "cash_pct": 0.875, "signal": "signal", "regime": "up",
        "target": ["OLD.SH"], "positions": [{"ts_code": "OLD.SH", "weight": 0.125}],
    }), encoding="utf-8")
    rc = m.main(["--watchlist", str(watchlist), "--state", str(state),
                 "--store", str(store), "--out-dir", str(tmp_path / "out"),
                 *extra_args])
    return rc, json.loads(state.read_text(encoding="utf-8"))


def test_market_guard_default_runs_on_down(tmp_path):
    """默认关闭（2026-11 起）：大盘仍判 down 并照常展示，但照常选股出新组合。"""
    rc, state = _run_strategy(tmp_path, [])
    assert rc == 0
    assert state["regime"] == "down"          # 状态照常计算展示
    assert state["signal"] == "signal"
    assert set(state["target"]) == {"N1.SH", "N2.SH", "OLD.SH"}


def test_market_guard_on_freezes_on_down(tmp_path, capsys):
    """--market-guard true：大盘下行 → signal=frozen，目标持仓只剩老仓，不新增。"""
    rc, state = _run_strategy(tmp_path, ["--market-guard", "true"])
    assert rc == 0
    assert state["regime"] == "down"          # 前提：行情确属下行
    assert state["signal"] == "frozen"
    assert state["target"] == ["OLD.SH"]      # 冻结新增，老仓原样保留
    out = capsys.readouterr().out
    assert "与上期目标持仓一致" in out        # 冻结无变动：摘要明示本次无调仓


# ─────────────────────────────────────────────────────────────────────────
# 本地 CSV 行情库只读：store_status / read_store
# ─────────────────────────────────────────────────────────────────────────


def test_store_status_missing(tmp_path):
    """库内无此标的 → (0, None)。"""
    assert m.store_status(tmp_path, "A.SH") == (0, None)


def test_store_status_and_read_after_write(tmp_path):
    """写入两根 → (2, 最后交易日)；read_store 按日期升序回读。"""
    _write_store(tmp_path, {"A.SH": _fill_pct([
        _bar(date(2025, 1, 2), 1.5),
        _bar(date(2025, 1, 3), 1.6)])})
    assert m.store_status(tmp_path, "A.SH") == (2, "20250103")
    rows = m.read_store(tmp_path, "A.SH")
    assert [r["trade_date"] for r in rows] == ["20250102", "20250103"]
    assert (tmp_path / "A.SH.csv").read_text(encoding="utf-8").splitlines()[0] \
        == "trade_date,open,high,low,close,vol,pct_chg"


# ─────────────────────────────────────────────────────────────────────────
# 数据门禁：库内缺数 / 数据过期 → fail-closed 不出信号
# ─────────────────────────────────────────────────────────────────────────


def test_run_fail_closed_on_missing_symbol(tmp_path, capsys):
    """池内某只库内无数据 → rc=1 fail-closed，列出缺口并提示先跑 fetch_quotes.py。"""
    watchlist = _write_watchlist(tmp_path, ["N1.SH", "MISS.SH"])
    store = tmp_path / "store"
    _write_store(store, {"N1.SH": _decline_rebound_rows()})
    rc = m.main(["--watchlist", str(watchlist), "--state", str(tmp_path / "state.json"),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 1
    out = capsys.readouterr().out
    assert "MISS.SH" in out and "库内无数据" in out
    assert "fetch_quotes.py" in out


def test_run_fail_closed_on_stale_data(tmp_path, capsys):
    """库内最后交易日距今超过 10 自然日 → 视为过期，fail-closed 不出信号。"""
    watchlist = _write_watchlist(tmp_path, ["N1.SH"])
    store = tmp_path / "store"
    end = date.today() - timedelta(days=m.MAX_STALE_DAYS + 20)
    _write_store(store, {"N1.SH": _decline_rebound_rows(end=end)})
    rc = m.main(["--watchlist", str(watchlist), "--state", str(tmp_path / "state.json"),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 1
    out = capsys.readouterr().out
    assert "超过 10 自然日" in out
    assert "fetch_quotes.py" in out


# ─────────────────────────────────────────────────────────────────────────
# --plan 诊断（只看库内状态，不取数）
# ─────────────────────────────────────────────────────────────────────────


def test_plan_incremental_full_and_fresh(tmp_path, capsys):
    """--plan 按库内状态把标的分为：待增量（带显式区间）/ 待全量 / 免取，并给出刷库命令。"""
    codes = ["OLD.SH", "NEW.SH", "FRESH.SH"]
    wl = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    # OLD.SH：121 根老数据 → 待增量，start = 最后日期(2024-04-30) + 1
    _write_store(store, {"OLD.SH": _fill_pct(
        [_bar(date(2024, 1, 1) + timedelta(days=i), 100.0) for i in range(121)])})
    # FRESH.SH：121 根且末根是今天 → 免取
    today = date.today()
    _write_store(store, {"FRESH.SH": _fill_pct(
        [_bar(today - timedelta(days=(120 - i)), 100.0) for i in range(121)])})
    rc = m.main(["--watchlist", str(wl), "--plan", "--store", str(store)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "OLD.SH  待增量 20240501" in out
    assert "NEW.SH  待全量（库内无数据）" in out
    assert "FRESH.SH  免取" in out
    assert "fetch_quotes.py --watchlist" in out and "--min-bars 121" in out


def test_plan_all_fresh(tmp_path, capsys):
    """全部免取：--plan 仍 rc=0，无待增量标的。"""
    wl = _write_watchlist(tmp_path, ["F1.SH"])
    store = tmp_path / "store"
    today = date.today()
    _write_store(store, {"F1.SH": [_bar(today - timedelta(days=(120 - i)), 100.0)
                                   for i in range(121)]})
    rc = m.main(["--watchlist", str(wl), "--plan", "--store", str(store)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "免取" in out
    assert "待增量" not in out


# ─────────────────────────────────────────────────────────────────────────
# 端到端：直接读库出信号（两步式：fetch_quotes.py 刷库 → 本脚本读库计算）
# ─────────────────────────────────────────────────────────────────────────


def test_e2e_read_store_roundtrip(tmp_path):
    """端到端：库内 130 根（末根=今天）→ 读库出信号并回写 state；
    模拟 fetch_quotes 增量刷库追加一根新 K 线后重跑 → 信号日滚动到新日期。"""
    codes = ["N1.SH", "N2.SH", "N3.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    state = tmp_path / "state.json"
    _write_store(store, {c: _decline_rebound_rows() for c in codes})
    args = ["--watchlist", str(watchlist), "--state", str(state),
            "--store", str(store), "--out-dir", str(tmp_path / "out")]
    rc = m.main(args)
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["as_of"] == date.today().isoformat()
    assert list((tmp_path / "out").glob("plan_*.md"))    # 信号报告落盘

    # 模拟增量刷库追加一根新 K 线（日期在末根之后）→ 信号日随之滚动
    nxt = date.today() + timedelta(days=1)
    _write_store(store, {c: [_bar(nxt, 96.0, pct_chg=-1.0)] for c in codes})
    rc = m.main(args)
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["as_of"] == nxt.isoformat()


def test_e2e_all_pool_codes_participate(tmp_path):
    """池内全部标的库内就绪（末根=今天）→ 全部参与选股，不静默缺席。"""
    codes = ["F1.SH", "F2.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    today = date.today()
    # 温和上涨全合格：130 根（跨度 387 自然日）、末根=今天
    rows = _fill_pct([
        _bar(today - timedelta(days=(129 - i) * 3), 100.0 + i * 0.2) for i in range(130)
    ])
    _write_store(store, {c: rows for c in codes})
    state = tmp_path / "state.json"
    rc = m.main(["--watchlist", str(watchlist), "--state", str(state),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["as_of"] == today.isoformat()   # 库内末根即今天
    assert set(st["target"]) == set(codes)    # 两只都参与选股（温和上涨全合格）
def test_e2e_stdout_summary_detail_only_in_file(tmp_path, capsys):
    """标准输出只打印摘要：「逐只动量与过滤」全池明细仅写入 md 报告、不进 stdout。

    与 SKILL.md / 面板指引同一转达口径：stdout 给决策摘要 + 明细的文件位置提示，
    逐只长表不进会话上下文（观察池大时是纯 token 损耗），完整明细落盘供人工查阅。
    """
    codes = ["F1.SH", "F2.SH", "F3.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    today = date.today()
    # 温和上涨全合格：130 根、末根=今天
    rows = _fill_pct([_bar(today - timedelta(days=(129 - i)), 100.0 + i * 0.2) for i in range(130)])
    _write_store(store, {c: rows for c in codes})
    rc = m.main(["--watchlist", str(watchlist), "--state", str(tmp_path / "state.json"),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    out = capsys.readouterr().out
    # stdout：摘要决策信息 + 「逐只动量与过滤」的文件位置提示
    assert "目标持仓" in out
    assert "逐只动量与过滤" in out and "未打印到标准输出" in out
    # stdout：明细表不出现（偏离MA20 / 过滤原因是明细表特有列，摘要的目标持仓表没有）
    assert "偏离MA20" not in out
    assert "过滤原因" not in out
    # md 报告：完整保留「逐只动量与过滤」章节，全池逐只在列
    plans = list((tmp_path / "out").glob("plan_*.md"))
    assert plans
    text = plans[0].read_text(encoding="utf-8")
    assert "## 逐只动量与过滤" in text
    assert "偏离MA20" in text and "过滤原因" in text
    for c in codes:
        assert c in text


def test_e2e_removed_positions_reported(tmp_path, capsys):
    """调仓变动说明：老仓被剔除时，摘要必须显式列出该标的及原因（stdout + md 均含）。

    构造：N1/N2 温和上涨全合格（大盘 mom60 中位数为正，正常选股），
    老仓 HOLD.SH 末段暴跌跌破 MA120 → 过滤不合格 → 移出目标组合（zero_out）。
    """
    codes = ["N1.SH", "N2.SH", "HOLD.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    today = date.today()
    up_rows = _fill_pct([
        _bar(today - timedelta(days=(129 - i) * 3), 100.0 + i * 0.2) for i in range(130)
    ])
    # HOLD.SH：125 根 100 平稳 + 末 5 根暴跌到 50 → close 50 < MA120(≈97.5)，趋势关不过
    crash_rows = _fill_pct(
        [_bar(today - timedelta(days=(129 - i) * 3), 100.0) for i in range(125)]
        + [_bar(today - timedelta(days=(4 - i) * 3), 50.0) for i in range(5)]
    )
    _write_store(store, {"N1.SH": up_rows, "N2.SH": up_rows, "HOLD.SH": crash_rows})
    state = tmp_path / "state.json"
    state.write_text(json.dumps({
        "as_of": "2024-06-01", "cash_pct": 0.875, "signal": "signal", "regime": "up",
        "target": ["HOLD.SH"], "positions": [{"ts_code": "HOLD.SH", "weight": 0.125}],
    }), encoding="utf-8")
    rc = m.main(["--watchlist", str(watchlist), "--state", str(state),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert "HOLD.SH" not in st["target"]               # 老仓确被剔除
    assert set(st["target"]) == {"N1.SH", "N2.SH"}
    out = capsys.readouterr().out
    # 摘要（stdout）：调仓变动节 + 被剔除标的 + 原因 + 新增汇总
    assert "本次调仓变动" in out
    assert "剔除" in out and "HOLD.SH" in out
    assert "过滤不合格" in out and "MA120" in out
    assert "新增（开仓）" in out and "N1.SH" in out
    # md 报告同样保留调仓变动节
    plans = list((tmp_path / "out").glob("plan_*.md"))
    assert plans
    text = plans[0].read_text(encoding="utf-8")
    assert "本次调仓变动" in text and "HOLD.SH" in text


# ─────────────────────────────────────────────────────────────────────────
# 前复权链路（pct_chg 复利连乘 → adj_close；断链 fail-closed）
# ─────────────────────────────────────────────────────────────────────────


def test_forward_adjust_basic_chain():
    """复利连乘：adj[i] = adj[i+1] / (1 + pct_chg[i+1]/100)，锚定最新真实收盘价。"""
    rows = [
        _bar(date(2025, 1, 1), 100.0, pct_chg=0.0),
        _bar(date(2025, 1, 2), 110.0, pct_chg=10.0),   # +10%
        _bar(date(2025, 1, 3), 121.0, pct_chg=10.0),   # +10%
    ]
    s = _series("ADJ.SH", rows)
    assert s.adj_ok is True
    assert s.bars[-1].adj_close == pytest.approx(121.0)     # 锚定最新真实价
    assert s.bars[1].adj_close == pytest.approx(110.0)
    assert s.bars[0].adj_close == pytest.approx(100.0)      # 前复权后与真实序列一致（自洽）


def test_forward_adjust_reverses_exdiv_jump():
    """核心回归：除权日价格跳空被还原——mom 不再被除权扭曲。

    场景：股价 100 → 除息日跌到 90（pct_chg=0，持股者实际没亏），后涨到 99。
    不复权 mom(2) = 99/100 - 1 = -1%；前复权 mom(2) = 99/90 - 1 = +10%。
    """
    rows = [
        _bar(date(2025, 1, 1), 100.0, pct_chg=0.0),
        _bar(date(2025, 1, 2), 90.0, pct_chg=0.0),    # 除息日：价跌 10% 但涨跌幅为 0
        _bar(date(2025, 1, 3), 99.0, pct_chg=10.0),   # 真涨 10%
    ]
    s = _series("DIV.SH", rows)
    raw_mom = s.closes[-1] / s.closes[0] - 1.0
    adj_mom = mom(s.adj_closes, 2)
    assert raw_mom == pytest.approx(-0.01)        # 不复权口径：被除权扭曲为 -1%
    assert adj_mom == pytest.approx(0.10)         # 前复权口径：还原真实持股收益 +10%


def test_forward_adjust_broken_chain_fail_closed():
    """pct_chg 任何一行缺失 → adj_ok=False，compute_metrics 判不合格（双保险）。"""
    rows = [
        _bar(date(2025, 1, 1), 100.0, pct_chg=0.0),
        _bar(date(2025, 1, 2), 110.0),            # 缺 pct_chg（旧版六列库行）
        _bar(date(2025, 1, 3), 121.0, pct_chg=10.0),
    ]
    s = rows_to_series("BRK.SH", rows)
    assert s.adj_ok is False
    dec = compute_metrics(s, StrategyParams())
    assert dec.has_history is False
    assert any("前复权" in r for r in dec.filter_reasons)


def test_forward_adjust_flat_day_is_valid():
    """平盘日 pct_chg=0.0 是有效值（与缺失严格区分），不判断链。"""
    rows = [_bar(date(2025, 1, 1) + timedelta(days=i), 100.0, pct_chg=0.0) for i in range(130)]
    s = _series("FLAT.SH", rows)
    assert s.adj_ok is True
    assert s.adj_closes == pytest.approx([100.0] * 130)


def test_forward_adjust_dirty_pct_fail_closed():
    """pct_chg ≤ -100（脏数据）→ 链路不可信，fail-closed。"""
    rows = [
        _bar(date(2025, 1, 1), 100.0, pct_chg=0.0),
        _bar(date(2025, 1, 2), 110.0, pct_chg=-100.0),   # 收益率 ≤ -100% 非法
    ]
    s = rows_to_series("DIRTY.SH", rows)
    assert s.adj_ok is False


def test_run_fail_closed_on_pct_gap(tmp_path, capsys):
    """库内 pct_chg 缺列（旧版六列库）→ 主流程 fail-closed rc=1，提示先刷库回补。"""
    watchlist = _write_watchlist(tmp_path, ["N1.SH"])
    store = tmp_path / "store"
    # 手写六列旧版库（无 pct_chg 列）
    fp = store / "N1.SH.csv"
    fp.parent.mkdir(parents=True, exist_ok=True)
    with fp.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trade_date", "open", "high", "low", "close", "vol"])
        for i in range(130):
            w.writerow([(date.today() - timedelta(days=129 - i)).strftime("%Y%m%d"),
                        100, 100, 100, 100 + i * 0.2, 100])
    rc = m.main(["--watchlist", str(watchlist), "--state", str(tmp_path / "state.json"),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 1
    out = capsys.readouterr().out
    assert "pct_chg" in out and "fail-closed" in out
    assert "fetch_quotes.py" in out


def test_e2e_exdiv_stock_not_killed_by_trend_gate(tmp_path):
    """端到端核心回归：高送转/大额除息导致的破位假象不再误杀（趋势关）。

    场景：长期温和上涨途中 10 转 10（价格对半），不复权口径下现价远低于 MA120
    会被趋势关错杀；前复权口径还原后趋势完好、正常入选。
    """
    codes = ["SPLIT.SH", "N1.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    today = date.today()
    # SPLIT.SH：124 根 100→149 温和上涨，第 125 天 10转10 对半到 75（pct_chg=0），
    # 再 5 根 75→76 温和走势。不复权：close=76 < MA120(≈130) 趋势关杀；前复权：完好。
    rows = []
    for i in range(124):
        rows.append(_bar(today - timedelta(days=(129 - i) * 3), 100.0 + i * 0.4))
    rows.append(_bar(today - timedelta(days=5 * 3), 75.0, pct_chg=0.0))   # 拆股日：真实涨跌幅 0
    for i in range(5):
        rows.append(_bar(today - timedelta(days=(4 - i) * 3), 75.0 + (i + 1) * 0.2,
                         pct_chg=0.266))  # 拆股后温和续涨
    _write_store(store, {"SPLIT.SH": _fill_pct(rows)})
    # N1.SH：普通温和上涨对照股
    _write_store(store, {"N1.SH": _fill_pct(
        [_bar(today - timedelta(days=(129 - i) * 3), 100.0 + i * 0.2) for i in range(130)])})
    state = tmp_path / "state.json"
    rc = m.main(["--watchlist", str(watchlist), "--state", str(state),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert "SPLIT.SH" in st["target"]    # 拆股股不再被趋势关错杀
    assert "N1.SH" in st["target"]


# ─────────────────────────────────────────────────────────────────────────
# 盘中临时K线感知（fetch_quotes --realtime 写入的 rt=1 末根）
# ─────────────────────────────────────────────────────────────────────────

def test_store_last_bar_rt_detection(tmp_path):
    """末根带 rt=1 → True；正式K线 / 旧版七列库 / 无文件 → False。"""
    def _write_csv(code: str, rows: list[list]) -> None:
        fp = tmp_path / f"{code}.csv"
        fp.parent.mkdir(parents=True, exist_ok=True)
        with fp.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            for row in rows:
                w.writerow(row)

    header8 = ["trade_date", "open", "high", "low", "close", "vol", "pct_chg", "rt"]
    _write_csv("RT.SH", [header8,
                         ["20260101", 10, 10, 10, 10, 100, 0.1, ""],
                         ["20260102", 10, 10, 10, 10.2, 100, 2.0, "1"]])
    assert m.store_last_bar_rt(tmp_path, "RT.SH") is True
    _write_csv("OFF.SH", [header8,
                          ["20260101", 10, 10, 10, 10, 100, 0.1, "1"],
                          ["20260102", 10, 10, 10, 10.2, 100, 2.0, ""]])
    assert m.store_last_bar_rt(tmp_path, "OFF.SH") is False     # 末根已升级为正式K线
    _write_csv("OLD.SH", [["trade_date", "open", "high", "low", "close", "vol", "pct_chg"],
                          ["20260102", 10, 10, 10, 10.2, 100, 2.0]])
    assert m.store_last_bar_rt(tmp_path, "OLD.SH") is False     # 旧版七列库无 rt 列
    assert m.store_last_bar_rt(tmp_path, "NOPE.SH") is False


def test_e2e_rt_bar_annotated_in_stdout_and_report(tmp_path, capsys):
    """库内末根为 rt=1 盘中临时K线 → stdout 与信号报告均标注「近收盘价时点」。"""
    codes = ["R1.SH", "R2.SH"]
    watchlist = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    _write_store(store, {c: _fill_pct([
        _bar(date.today() - timedelta(days=(129 - i)), 100.0 + i * 0.2)
        for i in range(130)]) for c in codes})
    # 把末根改写成 rt=1 盘中临时K线（_write_store 只写七列，这里直接补第 8 列）
    for c in codes:
        fp = store / f"{c}.csv"
        lines = fp.read_text(encoding="utf-8").splitlines()
        lines[0] = lines[0] + ",rt"
        lines[-1] = lines[-1] + ",1"
        fp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rc = m.main(["--watchlist", str(watchlist), "--state", str(tmp_path / "state.json"),
                 "--store", str(store), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "盘中临时K线（rt=1" in out          # [notice] 标注
    assert "近收盘价时点" in out
    report = next((tmp_path / "out").glob("plan_*.md"))
    text = report.read_text(encoding="utf-8")
    assert "盘中临时K线（rt=1" in text        # 报告「数据口径」行
    assert "建议复核" in text


# ─────────────────────────────────────────────────────────────────────────
# 票池硬清洗（北交所 / ST / 停牌 / 次新 <365 日 / 20 日均成交额 <3000 万）
# ─────────────────────────────────────────────────────────────────────────


def _clean_rows(end: date | None = None, n: int = 130, day_step: int = 3,
                vol: float = 5000.0, last_vol: float | None = None) -> list[dict]:
    """构造温和上涨且跨度/流动性可控的日线序列，供硬清洗单测复用。"""
    end = end or date.today()
    rows = []
    for i in range(n):
        d = end - timedelta(days=(n - 1 - i) * day_step)
        v = last_vol if (i == n - 1 and last_vol is not None) else vol
        rows.append(_bar(d, 100.0 + i * 0.2, vol=v))
    return _fill_pct(rows)


def test_clean_filters_bj_st_paused_subnew_and_illiquid(tmp_path):
    """默认硬清洗同时拦下北交所、ST、停牌、次新(<365日)、低成交额(<3000万)，仅放行合规标的。"""
    today = date.today()
    wl = tmp_path / "watchlist.yaml"
    wl.write_text(
        "- ts_code: 600001.SH\n  name: 正常标的\n"
        "- ts_code: 920045.BJ\n  name: 北交所标的\n"
        "- ts_code: 600002.SH\n  name: '*ST测试'\n"
        "- ts_code: 600003.SH\n  name: 停牌零量\n"
        "- ts_code: 600004.SH\n  name: 停牌滞后\n"
        "- ts_code: 600005.SH\n  name: 次新标的\n"
        "- ts_code: 600006.SH\n  name: 低流动标的\n",
        encoding="utf-8",
    )
    store = tmp_path / "store"
    _write_store(store, {
        "600001.SH": _clean_rows(end=today, day_step=3, vol=5000.0),
        "920045.BJ": _clean_rows(end=today, day_step=3, vol=5000.0),
        "600002.SH": _clean_rows(end=today, day_step=3, vol=5000.0),
        "600003.SH": _clean_rows(end=today, day_step=3, vol=5000.0, last_vol=0.0),
        "600004.SH": _clean_rows(end=today - timedelta(days=2), day_step=3, vol=5000.0),
        "600005.SH": _clean_rows(end=today, day_step=1, vol=5000.0),   # 跨度 129 自然日 < 365
        "600006.SH": _clean_rows(end=today, day_step=3, vol=1000.0),   # 均成交额 ≈ 1250万 < 3000万
    })
    state = tmp_path / "state.json"
    rc = m.main([
        "--watchlist", str(wl), "--state", str(state),
        "--store", str(store), "--out-dir", str(tmp_path / "out"),
    ])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["target"] == ["600001.SH"]

    report = next((tmp_path / "out").glob("plan_*.md")).read_text(encoding="utf-8")
    assert "北交所标的（默认剔除）" in report
    assert "ST/*ST 标的（默认剔除）" in report
    assert "停牌或最新交易日无成交" in report
    assert "不足次新门槛 365 日" in report
    assert "低于 3000 万" in report

    # CLI 开关可显式关闭清洗门槛（验证可覆盖性）
    state2 = tmp_path / "state2.json"
    rc2 = m.main([
        "--watchlist", str(wl), "--state", str(state2),
        "--store", str(store), "--out-dir", str(tmp_path / "out2"),
        "--exclude-bj", "false", "--exclude-st", "false", "--exclude-paused", "false",
        "--min-list-days", "0", "--min-avg-amount", "0",
    ])
    assert rc2 == 0
    st2 = json.loads(state2.read_text(encoding="utf-8"))
    assert len(st2["target"]) == 7


# ─────────────────────────────────────────────────────────────────────────
# 21 日组合波动率目标（纯股票腿默认目标 25%≈70/30 总仓 18%，只降不加杠杆）
# ─────────────────────────────────────────────────────────────────────────


def test_vol_target_scales_down_on_high_vol_and_toggle_off(tmp_path):
    """高波动组合（日频 ±3% 交替，年化≈47%）→ 敞口按 25%/σ 连续缩放；关闭后恢复 100%。"""
    today = date.today()
    codes = ["V1.SH", "V2.SH"]
    wl = _write_watchlist(tmp_path, codes)
    # 前 109 根平稳 100，后 21 根在 103 / 100 之间剧烈拉锯（年化波动远超 18%，且仍在 MA120 上方）
    rows = []
    for i in range(109):
        rows.append(_bar(today - timedelta(days=(129 - i) * 3), 100.0, vol=5000.0))
    for j in range(21):
        c = 104.0 if j % 2 == 0 else 101.0
        rows.append(_bar(today - timedelta(days=(20 - j) * 3), c, vol=5000.0))
    rows = _fill_pct(rows)
    store = tmp_path / "store"
    _write_store(store, {c: rows for c in codes})

    state = tmp_path / "state.json"
    rc = m.main([
        "--watchlist", str(wl), "--state", str(state),
        "--store", str(store), "--out-dir", str(tmp_path / "out"),
    ])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["vol_target_enabled"] is True
    assert st["realized_vol"] is not None and st["realized_vol"] > 0.30
    assert 0.1 < st["vol_scale"] < 0.7
    # 实际单票权重 = (1/16) * vol_scale
    expected_w = (1.0 / 16.0) * st["vol_scale"]
    assert st["positions"][0]["weight"] == pytest.approx(expected_w, rel=1e-2)

    # 关闭波动率目标 → vol_scale 恢复 1.0，单票权重回到基准 6.25%
    state_off = tmp_path / "state_off.json"
    rc2 = m.main([
        "--watchlist", str(wl), "--state", str(state_off),
        "--store", str(store), "--out-dir", str(tmp_path / "out_off"),
        "--use-vol-target", "false",
    ])
    assert rc2 == 0
    st_off = json.loads(state_off.read_text(encoding="utf-8"))
    assert st_off["vol_target_enabled"] is False
    assert st_off["vol_scale"] == pytest.approx(1.0)
    assert st_off["positions"][0]["weight"] == pytest.approx(1.0 / 16.0)


# ─────────────────────────────────────────────────────────────────────────
# 周频防误调提醒 + --dry-run 只读快照
# ─────────────────────────────────────────────────────────────────────────


def test_weekly_guard_warning_and_dry_run(tmp_path, capsys):
    """距上次调仓不足 5 自然日时打印周频提醒；传 --dry-run 时不回写 state.json。"""
    today = date.today()
    codes = ["W1.SH", "W2.SH"]
    wl = _write_watchlist(tmp_path, codes)
    store = tmp_path / "store"
    _write_store(store, {c: _clean_rows(end=today) for c in codes})

    state = tmp_path / "state.json"
    orig_state = {
        "as_of": (today - timedelta(days=2)).isoformat(),
        "cash_pct": 0.9375,
        "signal": "signal",
        "regime": "up",
        "target": ["W1.SH"],
        "positions": [{"ts_code": "W1.SH", "weight": 0.0625}],
    }
    state.write_text(json.dumps(orig_state), encoding="utf-8")

    rc = m.main([
        "--watchlist", str(wl), "--state", str(state),
        "--store", str(store), "--out-dir", str(tmp_path / "out"),
        "--dry-run",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "周频提醒" in out
    assert "不足 5 日" in out
    assert "未回写持仓状态" in out
    # state.json 必须保持原样未被改写
    assert json.loads(state.read_text(encoding="utf-8")) == orig_state


def test_vol_target_prefers_new_target_basket_over_old_holdings(tmp_path):
    """低波老仓被清洗后切换高波新目标，波控须当周立即按新篮子缩放。"""
    today = date.today()
    wl = tmp_path / "watchlist.yaml"
    wl.write_text(
        "- ts_code: NEW1.SH\n  name: 新目标一\n"
        "- ts_code: NEW2.SH\n  name: 新目标二\n"
        "- ts_code: OLD.SH\n  name: ST老仓\n",
        encoding="utf-8",
    )
    high_rows: list[dict] = []
    for i in range(109):
        high_rows.append(_bar(today - timedelta(days=(129 - i) * 3), 100.0, vol=5000.0))
    for j in range(21):
        close = 104.0 if j % 2 == 0 else 101.0
        high_rows.append(_bar(today - timedelta(days=(20 - j) * 3), close, vol=5000.0))
    high_rows = _fill_pct(high_rows)
    old_rows = _clean_rows(end=today, day_step=3)
    store = tmp_path / "store"
    _write_store(store, {"NEW1.SH": high_rows, "NEW2.SH": high_rows, "OLD.SH": old_rows})
    state = tmp_path / "state.json"
    state.write_text(json.dumps({
        "as_of": "2024-06-01", "cash_pct": 0.9375, "signal": "signal", "regime": "up",
        "target": ["OLD.SH"], "positions": [{"ts_code": "OLD.SH", "weight": 0.0625}],
    }), encoding="utf-8")
    rc = m.main([
        "--watchlist", str(wl), "--state", str(state),
        "--store", str(store), "--out-dir", str(tmp_path / "out"),
    ])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert set(st["target"]) == {"NEW1.SH", "NEW2.SH"}
    assert st["vol_source"] == "本期目标组合（2 只）"
    assert set(st["vol_basket"]) == {"NEW1.SH", "NEW2.SH"}
    assert st["realized_vol"] > 0.30
    assert 0.1 < st["vol_scale"] < 0.7
    p = StrategyParams()
    old_series = m.rows_to_series("OLD.SH", old_rows)
    _, old_vol, _ = m.compute_vol_target({"OLD.SH": old_series}, ["OLD.SH"], p)
    assert old_vol is not None and old_vol < st["realized_vol"]
    assert st["vol_scale"] == pytest.approx(p.vol_target / st["realized_vol"], abs=0.001)


def test_true_list_date_overrides_short_csv_span(tmp_path):
    """真实上市已满五年的老股，不因 420 天窗口内仅有 130 根日 K 被误杀。"""
    today = date.today()
    code = "600519.SH"
    wl = _write_watchlist(tmp_path, [code])
    store = tmp_path / "store"
    rows = _clean_rows(end=today, n=130, day_step=1)
    assert (m._to_date(rows[-1]["trade_date"]) - m._to_date(rows[0]["trade_date"])).days == 129
    _write_store(store, {code: rows})
    list_date = today - timedelta(days=5 * 365)
    fp = store / "_stock_basic.csv"
    fp.write_text(
        "ts_code,name,list_date\n"
        f"{code},贵州茅台,{list_date.strftime('%Y%m%d')}\n",
        encoding="utf-8",
    )
    dates = m.load_list_dates(store)
    assert dates[code] == list_date
    state = tmp_path / "state.json"
    rc = m.main([
        "--watchlist", str(wl), "--state", str(state),
        "--store", str(store), "--out-dir", str(tmp_path / "out"),
    ])
    assert rc == 0
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["target"] == [code]
    report = next((tmp_path / "out").glob("plan_*.md")).read_text(encoding="utf-8")
    assert "不足次新门槛" not in report


def test_early_rt_rebalance_warning_boundaries():
    """09:30–14:40 的正式 rt 调仓提醒，dry-run 与正常尾盘窗口不提醒。"""
    early = datetime(2026, 12, 11, 10, 0)
    text = m.early_rt_rebalance_warning(True, ["600519.SH"], early)
    assert "盘中过早调仓提醒" in text
    assert "14:45–14:50" in text
    assert m.early_rt_rebalance_warning(False, ["600519.SH"], early) == ""
    assert m.early_rt_rebalance_warning(True, [], early) == ""
    assert m.early_rt_rebalance_warning(
        True, ["600519.SH"], datetime(2026, 12, 11, 9, 29)
    ) == ""
    assert m.early_rt_rebalance_warning(
        True, ["600519.SH"], datetime(2026, 12, 11, 14, 41)
    ) == ""
    assert "盘中过早调仓提醒" in m.early_rt_rebalance_warning(
        True, ["600519.SH"], datetime(2026, 12, 11, 14, 40)
    )

