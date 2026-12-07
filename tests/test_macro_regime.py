# -*- coding: utf-8 -*-
"""macro-regime 宏观风格与哑铃档位分析工具单元测试。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "src" / "workspace-init" / "macro_regime.py"

spec = importlib.util.spec_from_file_location("macro_regime", SCRIPT_PATH)
mr = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(mr)


def _make_offense_bundle() -> dict:
    """构造典型进攻顺风场景数据包"""
    us_tycr = [{"date": f"2026{i:04d}", "y10": 4.10 - 0.01 * i, "y2": 3.80} for i in range(70)]
    spx = [{"trade_date": f"2026{i:04d}", "close": 5000.0 + i * 3.0} for i in range(80)]
    shibor = [{"date": f"2026{i:04d}", "on": 1.25, "1w": 1.35, "3m": 1.60} for i in range(60)]
    cn_m = [
        {"month": "202607", "m1_yoy": 3.0, "m2_yoy": 7.0},
        {"month": "202608", "m1_yoy": 4.5, "m2_yoy": 7.2},
        {"month": "202609", "m1_yoy": 6.0, "m2_yoy": 7.4},
        {"month": "202610", "m1_yoy": 8.0, "m2_yoy": 7.5},
    ]
    # 5年估值序列：前期偏高，当前回落到极低估
    hs300_basic = [{"trade_date": f"2025{i:04d}", "pe_ttm": 16.0 - 0.05 * i, "pb": 1.6} for i in range(100)]
    hs300_basic.append({"trade_date": "20261204", "pe_ttm": 10.5, "pb": 1.1})
    cn_bond = [{"date": "20250000", "y10": 2.4}, {"date": "20261204", "y10": 1.6}]

    hs300_daily = [{"trade_date": f"2026{i:04d}", "close": 3500.0 + i * 6.0, "amount": 100.0} for i in range(130)]
    for r in hs300_daily[-20:]:
        r["amount"] = 160.0
    csi500_daily = [{"trade_date": f"2026{i:04d}", "close": 5000.0 + i * 8.0, "amount": 100.0} for i in range(130)]
    for r in csi500_daily[-20:]:
        r["amount"] = 160.0
    cyb_daily = [{"trade_date": f"2026{i:04d}", "close": 2000.0 + i * 5.0, "amount": 80.0} for i in range(130)]
    bond_etf = [{"trade_date": f"2026{i:04d}", "close": 100.0 + i * 0.02} for i in range(130)]
    gold_etf = [{"trade_date": f"2026{i:04d}", "close": 5.0 + i * 0.001} for i in range(130)]

    return {
        "as_of_query": "20261205",
        "gaps": [],
        "us_tycr": us_tycr,
        "global_idx": {"SPX": spx},
        "sina_global": {"dxy": 98.5, "dxy_date": "2026-12-05", "usdcnh": 6.80},
        "cn_bond": cn_bond,
        "shibor": shibor,
        "lpr": [{"date": "20261120", "1y": 3.0, "5y": 3.5}],
        "cn_m": cn_m,
        "sf_month": [{"month": "202610", "inc_month": 15000.0, "stk_endval": 420.0}],
        "cn_pmi": [{"month": "202611", "pmi010000": 51.2}],
        "cn_ppi": [{"month": "202610", "ppi_yoy": 1.5}],
        "cn_cpi": [{"month": "202610", "nt_yoy": 1.0}],
        "idx_basic": {"000300.SH": hs300_basic, "000905.SH": hs300_basic, "399006.SZ": hs300_basic},
        "idx_daily": {"000300.SH": hs300_daily, "000905.SH": csi500_daily, "399006.SZ": cyb_daily},
        "etf_daily": {"511010.SH": bond_etf, "518880.SH": gold_etf, "512890.SH": bond_etf},
    }


def _make_defense_bundle() -> dict:
    """构造典型估值回归 + 全球风险高企防御场景"""
    us_tycr = [{"date": f"2026{i:04d}", "y10": 4.30 + 0.012 * i, "y2": 5.40} for i in range(70)]
    # 标普高波动且大幅下跌破 MA60
    spx = []
    px = 6000.0
    for i in range(80):
        px *= 0.975 if i % 2 == 0 else 1.015
        spx.append({"trade_date": f"2026{i:04d}", "close": px})
    shibor = [{"date": f"2026{i:04d}", "on": 2.3, "1w": 2.45, "3m": 2.6} for i in range(60)]
    cn_m = [
        {"month": "202607", "m1_yoy": 4.0, "m2_yoy": 7.0},
        {"month": "202608", "m1_yoy": 3.0, "m2_yoy": 7.2},
        {"month": "202609", "m1_yoy": 2.0, "m2_yoy": 7.5},
        {"month": "202610", "m1_yoy": 1.0, "m2_yoy": 7.8},
    ]
    # 估值处于 5 年高位
    hs300_basic = [{"trade_date": f"2025{i:04d}", "pe_ttm": 11.0 + 0.05 * i, "pb": 1.2} for i in range(100)]
    hs300_basic.append({"trade_date": "20261204", "pe_ttm": 17.5, "pb": 1.9})
    cn_bond = [{"date": "20250000", "y10": 1.5}, {"date": "20261204", "y10": 2.8}]

    hs300_daily = [{"trade_date": f"2026{i:04d}", "close": 4500.0 - i * 8.0, "amount": 120.0} for i in range(130)]
    for r in hs300_daily[-20:]:
        r["amount"] = 60.0
    csi500_daily = [{"trade_date": f"2026{i:04d}", "close": 6500.0 - i * 10.0, "amount": 120.0} for i in range(130)]
    for r in csi500_daily[-20:]:
        r["amount"] = 60.0
    cyb_daily = [{"trade_date": f"2026{i:04d}", "close": 3000.0 - i * 8.0, "amount": 80.0} for i in range(130)]
    bond_etf = [{"trade_date": f"2026{i:04d}", "close": 100.0 + i * 0.15} for i in range(130)]
    gold_etf = [{"trade_date": f"2026{i:04d}", "close": 5.0 + i * 0.015} for i in range(130)]

    return {
        "as_of_query": "20261205",
        "gaps": ["示例缺口"],
        "us_tycr": us_tycr,
        "global_idx": {"SPX": spx},
        "sina_global": {"dxy": 107.5, "dxy_date": "2026-12-05", "usdcnh": 7.35, "vix": 29.0},
        "cn_bond": cn_bond,
        "shibor": shibor,
        "lpr": [{"date": "20261120", "1y": 3.0, "5y": 3.5}],
        "cn_m": cn_m,
        "sf_month": [{"month": "202610", "inc_month": 8000.0, "stk_endval": 400.0}],
        "cn_pmi": [{"month": "202611", "pmi010000": 48.8}],
        "cn_ppi": [{"month": "202610", "ppi_yoy": -2.8}],
        "cn_cpi": [{"month": "202610", "nt_yoy": -0.2}],
        "idx_basic": {"000300.SH": hs300_basic, "000905.SH": hs300_basic, "399006.SZ": hs300_basic},
        "idx_daily": {"000300.SH": hs300_daily, "000905.SH": csi500_daily, "399006.SZ": cyb_daily},
        "etf_daily": {"511010.SH": bond_etf, "518880.SH": gold_etf, "512890.SH": bond_etf},
    }


def test_evaluate_offense_regime():
    res = mr.evaluate_macro_regime(_make_offense_bundle())
    assert res["regime_key"] == "offense"
    assert res["total_score"] >= 0.45
    assert res["dimensions"]["global_risk"]["score"] > 0
    assert res["dimensions"]["china_liquidity"]["score"] > 0
    assert res["dimensions"]["valuation_erp"]["score"] > 0
    assert res["dimensions"]["cross_asset"]["score"] > 0


def test_evaluate_defense_regime_and_warnings():
    res = mr.evaluate_macro_regime(_make_defense_bundle())
    assert res["regime_key"] == "defense"
    assert res["total_score"] <= -0.45
    assert any("全球风险" in w for w in res["warnings"])
    assert any("估值水位偏贵" in w for w in res["warnings"])
    md = mr.render_markdown_report(res)
    assert "防御档（重价值防御）" in md
    assert "外生宏观事件人工复核清单" in md
    assert "示例缺口" in md


def test_low_val_downtrend_knife_warning():
    b = _make_offense_bundle()
    # 保留低估值，但把 A 股趋势改成下行 + 避险跑赢，检验“防左侧接飞刀”警示
    def_b = _make_defense_bundle()
    b["idx_daily"] = def_b["idx_daily"]
    b["etf_daily"] = def_b["etf_daily"]
    res = mr.evaluate_macro_regime(b)
    assert any("左侧接飞刀" in w for w in res["warnings"])


def test_missing_token_returns_exit_code_2(monkeypatch, tmp_path):
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)
    code = mr.main(["--dry-run"])
    assert code == 2


def test_lpr_cache_hit(tmp_path):
    cache = tmp_path / "lpr_cache.json"
    cache.write_text(
        json.dumps({"fetched_at": "2099-01-01T00:00:00", "rows": [{"date": "20261120", "1y": 3.0, "5y": 3.5}]}),
        encoding="utf-8",
    )
    rows, err = mr.fetch_lpr_with_cache("dummy_token", "20240101", "20261205", cache_dir=tmp_path)
    assert err is None
    assert len(rows) == 1
    assert rows[0]["1y"] == 3.0
