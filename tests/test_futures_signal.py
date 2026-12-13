"""商品期货近/中/远期多空信号脚本（futures_signal.py）离线单元测试。"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "workspace-init"))
import futures_signal as fs


def _make_dates(n: int, end_date: dt.date | None = None) -> list[str]:
    """生成 n 个递增交易日字符串（跳过周末，末日贴近今日以通过新鲜度门禁）。"""
    end = end_date or dt.date.today()
    out: list[str] = []
    cur = end
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.strftime("%Y%m%d"))
        cur -= dt.timedelta(days=1)
    out.reverse()
    return out


def _make_series(
    n: int,
    daily_ret: float,
    carry_ann: float | None = 0.12,
    tail_override: list[float] | None = None,
    delist_offset_days: int = 90,
    recent_roll: bool = False,
) -> list[dict]:
    """构造带复权价与 Carry 的合成行情序列。"""
    dates = _make_dates(n)
    end_d = fs.parse_ymd(dates[-1])
    assert end_d is not None
    delist_str = (end_d + dt.timedelta(days=delist_offset_days)).strftime("%Y%m%d")

    # 带真实小幅回撤的趋势序列（避免 ER 恒等于 1 导致快慢 KAMA 重合）
    step = 0.004 if daily_ret >= 0 else -0.004
    rets = [daily_ret + (step if i % 3 != 0 else -1.5 * step) for i in range(n)]
    if tail_override:
        rets[-len(tail_override):] = tail_override

    series: list[dict] = []
    eq = 1.0
    raw = 3000.0
    for i, td in enumerate(dates):
        r = 0.0 if i == 0 else rets[i]
        eq *= (1.0 + r)
        raw *= (1.0 + r)
        # 给一点日内高低幅，确保 Donchian 通道正常
        series.append({
            "trade_date": td,
            "ret": r,
            "contract": "RB2705.SHF" if (not recent_roll or i >= n - 2) else "RB2701.SHF",
            "delist_date": delist_str,
            "roll": bool(recent_roll and i == n - 2),
            "price_adj": eq,
            "open_adj": eq * 0.9995,
            "high_adj": eq * 1.001,
            "low_adj": eq * 0.999,
            "raw_close": raw,
            "vol": 100000.0,
            "oi": 500000.0 * (1.0 + 0.001 * i),
            "carry_ann": carry_ann,
            "carry_near": "RB2705.SHF" if carry_ann is not None else None,
            "carry_far": "RB2710.SHF" if carry_ann is not None else None,
            "carry_near_close": raw if carry_ann is not None else None,
            "carry_far_close": (
                raw * math.exp(-carry_ann * (5.0 / 12.0)) if carry_ann is not None else None
            ),
            "carry_dt_months": 5 if carry_ann is not None else None,
        })
    return series


def test_normalize_code():
    assert fs.normalize_code("rb") == "RB.SHF"
    assert fs.normalize_code("CU.SHFE") == "CU.SHF"
    assert fs.normalize_code("ta.czce") == "TA.ZCE"
    assert fs.normalize_code("lc") == "LC.GFE"
    assert fs.normalize_code("SC.INE") == "SC.INE"
    assert fs.meta_of("MA.ZCE") == ("甲醇", "能化")


def test_build_series_roll_adjustment_and_carry_zero_lookahead():
    """验证换月日剔除价差跳空、绕开郑商所 pre_close==close 缺陷、Carry 方向正确且增量无缝衔接。"""
    # 模拟 4 天：前 2 天主力为 TA2605.ZCE，第 3 天切换为 TA2609.ZCE（存在 -10% 的跨期价差）
    dates = ["20260302", "20260303", "20260304", "20260305"]
    mapping = {
        "20260302": "TA2605.ZCE",
        "20260303": "TA2605.ZCE",
        "20260304": "TA2609.ZCE",
        "20260305": "TA2609.ZCE",
    }
    meta = {
        "TA2603.ZCE": {"ts_code": "TA2603.ZCE", "d_month": "202603", "delist_date": "20260315"},
        "TA2605.ZCE": {"ts_code": "TA2605.ZCE", "d_month": "202605", "delist_date": "20260515"},
        "TA2609.ZCE": {"ts_code": "TA2609.ZCE", "d_month": "202609", "delist_date": "20260915"},
        "TA2701.ZCE": {"ts_code": "TA2701.ZCE", "d_month": "202701", "delist_date": "20270115"},
    }
    # 故意设置 pre_close == close 模拟郑商所历史字段缺陷，验证算法不把收益算成 0
    daily = {
        # 交割月合约（202603）持仓再高也应被过滤
        "TA2603.ZCE": {
            td: {"close": 7000.0, "open": 7000.0, "high": 7050.0, "low": 6950.0, "oi": 999999.0}
            for td in dates
        },
        "TA2605.ZCE": {
            "20260302": {"close": 6000.0, "pre_close": 6000.0, "pre_settle": 5950.0, "oi": 500000.0},
            "20260303": {"close": 6060.0, "pre_close": 6060.0, "pre_settle": 6000.0, "oi": 480000.0},
            "20260304": {"close": 6120.0, "pre_close": 6120.0, "pre_settle": 6060.0, "oi": 300000.0},
            "20260305": {"close": 6150.0, "pre_close": 6150.0, "pre_settle": 6120.0, "oi": 200000.0},
        },
        # 远月贴水（Backwardation：6000 vs 5500），且换月日 0304 自身涨 +2%（5500 -> 5610）
        "TA2609.ZCE": {
            "20260302": {"close": 5450.0, "pre_close": 5450.0, "oi": 200000.0},
            "20260303": {"close": 5500.0, "pre_close": 5500.0, "oi": 250000.0},
            "20260304": {"close": 5610.0, "pre_close": 5610.0, "oi": 450000.0},
            "20260305": {"close": 5666.1, "pre_close": 5666.1, "oi": 480000.0},
        },
        # 更远月在 0304 仅 50 手（僵尸合约，应被 oi>=100 过滤，退而用 2605/2609 配对）
        "TA2701.ZCE": {
            "20260304": {"close": 5200.0, "oi": 50.0},
            "20260305": {"close": 5300.0, "oi": 5000.0},
        },
    }

    full = fs.build_series_with_carry(mapping, daily, meta)
    assert len(full) == 4
    # 第 2 天（0303）：TA2605 涨 +1.0%，没有被 pre_close==close 吞成 0
    assert math.isclose(full[1]["ret"], 0.01, rel_tol=1e-6)
    # 第 3 天（0304）换月日：取新主力 TA2609 自身日涨跌 5610/5500 - 1 = +2.0%，无 -10% 跳空
    assert full[2]["roll"] is True
    assert math.isclose(full[2]["ret"], 5610.0 / 5500.0 - 1.0, rel_tol=1e-6)
    # 0303 Carry：near=TA2605(6060), far=TA2609(5500), dt=4M -> 正值（现货升水）
    assert full[1]["carry_near"] == "TA2605.ZCE"
    assert full[1]["carry_far"] == "TA2609.ZCE"
    expected_c = math.log(6060.0 / 5500.0) / (4.0 / 12.0)
    assert math.isclose(full[1]["carry_ann"], expected_c, rel_tol=1e-4)
    # 0304：TA2701 oi=50 被过滤，主力 TA2609 无有效更远月，自动退取早于主力的 TA2605 为 near
    assert full[2]["carry_near"] == "TA2605.ZCE"
    assert full[2]["carry_far"] == "TA2609.ZCE"
    # 0305：TA2701 oi=5000 达标，配对为 TA2609 / TA2701
    assert full[3]["carry_near"] == "TA2609.ZCE"
    assert full[3]["carry_far"] == "TA2701.ZCE"

    # 验证增量衔接与全量拼接完全一致
    part1 = fs.build_series_with_carry(
        {k: mapping[k] for k in dates[:2]}, daily, meta
    )
    merged = fs.build_series_with_carry(
        {k: mapping[k] for k in dates[2:]}, daily, meta, prev_series=part1
    )
    assert len(merged) == len(full)
    for a, b in zip(full, merged):
        assert math.isclose(a["price_adj"], b["price_adj"], rel_tol=1e-9)
        assert math.isclose(a["ret"], b["ret"], rel_tol=1e-9)


def test_dominant_contract_must_pass_carry_active_filter():
    """主力自身进入交割月或低 OI 时，也必须退回其它合格活跃合约。"""
    mapping = {"20260304": "TA2603.ZCE"}
    meta = {
        code: {"ts_code": code, "d_month": month, "delist_date": month + "15"}
        for code, month in [
            ("TA2603.ZCE", "202603"), ("TA2605.ZCE", "202605"), ("TA2609.ZCE", "202609")
        ]
    }
    daily = {
        # 主力同时违反 d_month 与 OI 两项门禁，不得成为 Carry 配对端。
        "TA2603": {"20260304": {"close": 7700.0, "oi": 50.0}},
        "TA2605": {"20260304": {"close": 7000.0, "oi": 200000.0}},
        "TA2609": {"20260304": {"close": 6500.0, "oi": 300000.0}},
    }
    daily = {f"{key}.ZCE": value for key, value in daily.items()}
    bars = fs.build_series_with_carry(mapping, daily, meta)
    assert len(bars) == 1
    assert bars[0]["carry_near"] == "TA2605.ZCE"
    assert bars[0]["carry_far"] == "TA2609.ZCE"
    assert bars[0]["carry_ann"] is not None


def test_state_config_change_requires_position_reconcile():
    prev = {"params": {"universe_signature": "standard:RB.SHF", "profile": "core2_rp"}}
    assert fs.state_config_changed(None, "standard:RB.SHF", "core2_rp") is False
    assert fs.state_config_changed(prev, "standard:RB.SHF", "core2_rp") is False
    assert fs.state_config_changed(prev, "standard:RB.SHF", "core2_eq") is True
    assert fs.state_config_changed(prev, "core20:RB.SHF", "core2_rp") is True
    assert fs.state_config_changed({"items": []}, "standard:RB.SHF", "core2_rp") is True


def test_evaluate_three_horizons_buckets_and_alerts():
    """验证三期共振强多、强空、回调窗、背离标记、Carry缺失降级与换月预警。"""
    # 1) 强多 + 高正向 Carry + 临近交割
    ser_up = _make_series(320, daily_ret=0.002, carry_ann=0.15, delist_offset_days=20)
    res_up = fs.evaluate_instrument("MA.ZCE", ser_up)
    assert res_up["short_dir"] == "多"
    assert res_up["mid_dir"] == "多"
    assert res_up["long_dir"] == "多"
    assert res_up["bucket"] == "三期共振强多"
    assert res_up["composite"] >= 0.8
    assert "临近换月" in res_up["roll_alert"]

    # 2) 强空 + 深度 Contango + 刚换月
    ser_dn = _make_series(320, daily_ret=-0.002, carry_ann=-0.15, recent_roll=True)
    res_dn = fs.evaluate_instrument("P.DCE", ser_dn)
    assert res_dn["short_dir"] == "空"
    assert res_dn["mid_dir"] == "空"
    assert res_dn["long_dir"] == "空"
    assert res_dn["bucket"] == "三期共振强空"
    assert res_dn["composite"] <= -0.8
    assert "近5日已换月" in res_dn["roll_alert"]

    # 3) 远中偏多但近期回调 -> 顺大逆小·多头回调窗
    ser_pb = _make_series(
        320,
        daily_ret=0.002,
        carry_ann=0.12,
        tail_override=[-0.008] * 15,
    )
    res_pb = fs.evaluate_instrument("CU.SHF", ser_pb)
    assert res_pb["long_dir"] == "多"
    assert res_pb["mid_dir"] == "多"
    assert res_pb["short_dir"] != "多"
    assert res_pb["bucket"] == "顺大逆小·多头回调窗"

    # 4) 中期趋势多但 Carry 深度 Contango -> 触发背离标记
    ser_div = _make_series(320, daily_ret=0.002, carry_ann=-0.15)
    res_div = fs.evaluate_instrument("I.DCE", ser_div)
    assert res_div["mid_divergence"] is True

    # 5) Carry 全缺失时优雅降级重归一，仍可正常出信号
    ser_nc = _make_series(320, daily_ret=0.002, carry_ann=None)
    res_nc = fs.evaluate_instrument("AU.SHF", ser_nc)
    assert res_nc["carry_missing"] is True
    assert res_nc["carry_label"] == "缺口"
    assert res_nc["composite"] > 0.7


def test_cli_offline_fail_closed_dry_run_and_state_diff(tmp_path: Path, monkeypatch):
    """验证 CLI 的数据门禁 fail-closed、--dry-run、正式写 state 与二轮变动对比。"""
    cache_dir = tmp_path / "cache"
    out_dir = tmp_path / "out"
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)

    # 1) 无 token 且需要刷库 -> 退出码 2
    rc = fs.main(["--codes", "RB,CU", "--cache-dir", str(cache_dir), "--out-dir", str(out_dir)])
    assert rc == 2

    # 2) --no-fetch 但缓存缺失 -> fail-closed 退出码 2
    rc = fs.main([
        "--codes", "RB,CU", "--no-fetch",
        "--cache-dir", str(cache_dir), "--out-dir", str(out_dir),
    ])
    assert rc == 2

    # 3) 写入合成缓存，先 --plan，再 --dry-run（不写 state.json）
    fs.save_cache(str(cache_dir), "RB.SHF", _make_series(300, 0.002, 0.12))
    fs.save_cache(str(cache_dir), "CU.SHF", _make_series(300, -0.002, -0.12))

    assert fs.main(["--codes", "RB,CU", "--plan", "--cache-dir", str(cache_dir)]) == 0

    rc = fs.main([
        "--codes", "RB,CU", "--no-fetch", "--dry-run",
        "--cache-dir", str(cache_dir), "--out-dir", str(out_dir),
    ])
    assert rc == 0
    assert not (out_dir / "state.json").exists()
    reports = list(out_dir.glob("report_*.md"))
    assert len(reports) == 1
    assert "三期共振强多" in reports[0].read_text(encoding="utf-8")

    # 4) 正式运行写入 state.json
    json_out = tmp_path / "result.json"
    rc = fs.main([
        "--codes", "RB,CU", "--no-fetch",
        "--cache-dir", str(cache_dir), "--out-dir", str(out_dir),
        "--json", str(json_out),
    ])
    assert rc == 0
    assert (out_dir / "state.json").exists()
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert len(data["items"]) == 2

    # 5) 翻转 RB 方向后再次运行，确认状态对比捕捉到方向翻转
    fs.save_cache(str(cache_dir), "RB.SHF", _make_series(300, -0.002, -0.15))
    prev = fs.load_state(str(out_dir / "state.json"))
    new_rb = fs.evaluate_instrument("RB.SHF", fs.load_cache(str(cache_dir), "RB.SHF") or [])
    new_cu = fs.evaluate_instrument("CU.SHF", fs.load_cache(str(cache_dir), "CU.SHF") or [])
    changes = fs.diff_states(prev, [new_rb, new_cu])
    assert any("方向 多→空" in line for line in changes)


def test_cli_discloses_removed_codes_when_universe_changes(tmp_path: Path, capsys):
    cache_dir = tmp_path / "cache"
    out_dir = tmp_path / "out"
    fs.save_cache(str(cache_dir), "RB.SHF", _make_series(300, 0.002, 0.12))
    fs.save_cache(str(cache_dir), "CU.SHF", _make_series(300, 0.002, 0.12))
    base = ["--no-fetch", "--cache-dir", str(cache_dir), "--out-dir", str(out_dir)]
    assert fs.main(["--codes", "RB,CU", *base]) == 0
    assert fs.main(["--codes", "RB", "--dry-run", *base]) == 0
    output = capsys.readouterr().out
    assert "配置变更提醒" in output
    assert "旧池退出品种（需人工平仓核查）：CU.SHF" in output
    assert "首建 1" in output


def test_profiles_decoupling_and_rebalance_buffer():
    """验证四档 --profile 解耦三周期展示与仓位得分，以及 20% 换手缓冲带逻辑。"""
    # 构造「KAMA 偏多(+1) 但 Carry 深度负(-1)」的序列：不同 profile 应显著拉开 composite，
    # 但三周期方向 short_dir / mid_dir / long_dir 始终保持一致。
    ser = _make_series(320, daily_ret=0.002, carry_ann=-0.15)
    r_rp = fs.evaluate_instrument("I.DCE", ser, profile="core2_rp")
    r_eq = fs.evaluate_instrument("I.DCE", ser, profile="core2_eq")
    r_3 = fs.evaluate_instrument("I.DCE", ser, profile="core3")
    r_full = fs.evaluate_instrument("I.DCE", ser, profile="full")

    # 三周期视角完全解耦，四档一致
    for r in (r_eq, r_3, r_full):
        assert (r["short_dir"], r["mid_dir"], r["long_dir"]) == (
            r_rp["short_dir"], r_rp["mid_dir"], r_rp["long_dir"]
        )
    # core2_rp 给 Carry 65% 权重、KAMA 35%，故应比 core2_eq(50/50) 更偏空，且 core2_eq 接近 0
    assert r_rp["composite"] < -0.25
    assert abs(r_eq["composite"]) < 0.05
    assert r_full["composite"] > r_rp["composite"]

    # 验证 20% 换手缓冲带四类动作：免动 / 需调仓 / 转向 / 换月移仓
    prev_state = {
        "items": [
            {"code": "MA.ZCE", "contract": "MA2701.ZCE", "exec_weight_pct": 10.0},
            {"code": "RB.SHF", "contract": "RB2705.SHF", "exec_weight_pct": 10.0},
            {"code": "CU.SHF", "contract": "CU2701.SHF", "exec_weight_pct": 10.0},
            {"code": "SC.INE", "contract": "SC2701.INE", "exec_weight_pct": 10.0},
        ]
    }
    # 4 个品种下，weight_pct = (raw_lev / 4) * 100
    items = [
        {"code": "MA.ZCE", "contract": "MA2701.ZCE", "raw_lev": 0.44},  # tgt=11.0% (+10% < 20% -> 免动)
        {"code": "RB.SHF", "contract": "RB2705.SHF", "raw_lev": 0.56},  # tgt=14.0% (+40% >= 20% -> 需调仓)
        {"code": "CU.SHF", "contract": "CU2701.SHF", "raw_lev": -0.20},  # tgt=-5.0% (转向 -> 需调仓)
        {"code": "SC.INE", "contract": "SC2702.INE", "raw_lev": 0.41},  # 合约变更 -> 换月移仓
    ]
    counts = fs.apply_rebalance_buffer(items, prev_state, buffer_pct=0.20, vol_target=0.15)
    by_code = {x["code"]: x for x in items}
    assert by_code["MA.ZCE"]["rebalance_action"] == "缓冲带免动"
    assert math.isclose(by_code["MA.ZCE"]["exec_weight_pct"], 10.0)
    assert by_code["RB.SHF"]["rebalance_action"] == "需调仓"
    assert math.isclose(by_code["RB.SHF"]["exec_weight_pct"], 14.0)
    assert by_code["CU.SHF"]["rebalance_action"] == "需调仓(转向)"
    assert math.isclose(by_code["CU.SHF"]["exec_weight_pct"], -5.0)
    assert by_code["SC.INE"]["rebalance_action"] == "换月移仓"
    assert math.isclose(by_code["SC.INE"]["exec_weight_pct"], 10.25)
    assert counts == {"rebalance": 2, "roll": 1, "hold": 1, "init": 0}


def test_universe_presets_and_codes_priority():
    """四档池数量、无重复、七大板块分布及 codes 覆盖优先级均应固定。"""
    expected_sizes = {"standard": 38, "core20": 20, "emerging": 16, "all_active": 59}
    assert set(fs.UNIVERSE_PRESETS) == set(expected_sizes)
    for name, (_, codes) in fs.UNIVERSE_PRESETS.items():
        assert len(codes) == expected_sizes[name]
        assert len(codes) == len(set(codes))
    assert fs.DEFAULT_UNIVERSE_NAME == "standard"
    assert fs.DEFAULT_UNIVERSE == fs.UNIVERSE_PRESETS["standard"][1]
    sector_counts = Counter(fs.meta_of(c)[1] for c in fs.DEFAULT_UNIVERSE)
    assert sector_counts == {
        "黑色": 6, "有色": 5, "新能源": 4, "贵金属": 4,
        "能化": 11, "农产品": 7, "航运": 1,
    }
    expected_standard = [
        "RB.SHF", "I.DCE", "JM.DCE", "HC.SHF", "CU.SHF", "AL.SHF", "ZN.SHF", "NI.SHF",
        "TA.ZCE", "MA.ZCE", "PP.DCE", "SC.INE", "FG.ZCE", "M.DCE", "Y.DCE", "P.DCE",
        "SR.ZCE", "CF.ZCE", "AU.SHF", "AG.SHF", "SM.ZCE", "SF.ZCE", "SN.SHF",
        "LC.GFE", "SI.GFE", "PS.GFE", "AO.SHF", "PT.GFE", "PD.GFE", "SH.ZCE",
        "SA.ZCE", "EB.DCE", "RU.SHF", "PG.DCE", "UR.ZCE", "LH.DCE", "C.DCE", "EC.INE",
    ]
    expected_emerging = [
        "LC.GFE", "SI.GFE", "PS.GFE", "AO.SHF", "LI.GFE", "PT.GFE", "PD.GFE", "EC.INE",
        "SH.ZCE", "BR.SHF", "PX.ZCE", "PR.ZCE", "BZ.DCE", "PL.ZCE", "AD.SHF", "LH.DCE",
    ]
    assert fs.UNIVERSE_PRESETS["standard"][1] == expected_standard
    assert fs.UNIVERSE_PRESETS["emerging"][1] == expected_emerging
    assert "LI.GFE" in fs.UNIVERSE_PRESETS["emerging"][1]
    assert "AD.SHF" in fs.UNIVERSE_PRESETS["all_active"][1]

    key, _, codes = fs.resolve_universe("", "core20")
    assert key == "core20" and len(codes) == 20
    key, _, codes = fs.resolve_universe("RB,lc，RB", "emerging")
    assert key == "codes"
    assert codes == ["RB.SHF", "LC.GFE"]


def test_emerging_symbol_normalization_and_metadata():
    expected = {
        "LC": ("LC.GFE", "碳酸锂", "新能源"),
        "SI": ("SI.GFE", "工业硅", "新能源"),
        "PS": ("PS.GFE", "多晶硅", "新能源"),
        "AO": ("AO.SHF", "氧化铝", "新能源"),
        "LI": ("LI.GFE", "氢氧化锂", "新能源"),
        "PT": ("PT.GFE", "铂", "贵金属"),
        "PD": ("PD.GFE", "钯", "贵金属"),
        "EC": ("EC.INE", "集运指数(欧线)", "航运"),
        "SH": ("SH.ZCE", "烧碱", "能化"),
        "BR": ("BR.SHF", "丁二烯橡胶", "能化"),
        "BZ": ("BZ.DCE", "纯苯", "能化"),
        "PL": ("PL.ZCE", "丙烯", "能化"),
        "PR": ("PR.ZCE", "瓶片", "能化"),
        "AD": ("AD.SHF", "铸造铝合金", "新能源"),
        "LH": ("LH.DCE", "生猪", "农产品"),
        "SN": ("SN.SHF", "沪锡", "有色"),
    }
    for symbol, (code, name, sector) in expected.items():
        assert fs.normalize_code(symbol) == code
        assert fs.meta_of(code) == (name, sector)
    assert fs.normalize_code("LC.GFEX") == "LC.GFE"


def test_short_history_graceful_degradation_profiles():
    for bars in (120, 249):
        ser = _make_series(bars, daily_ret=0.002, carry_ann=0.12)
        rp = fs.evaluate_instrument("PT.GFE", ser, profile="core2_rp")
        assert rp["short_history"] is True
        assert rp["long_available"] is False
        assert rp["goulding"] is None and rp["baltas"] is None
        assert rp["long_score"] is None and rp["long_dir"] == "新上市"
        assert rp["mid_divergence"] is False
        assert rp["bucket"] == "新上市·短中偏多"
        assert not rp["bucket"].startswith("三期共振")
        assert math.isclose(rp["mid_score"], rp["carry_sig"])
        assert "上市以来短史" in rp["pos_zone"]
        expected_rp = 0.35 * rp["kama_dual"] + 0.65 * rp["carry_sig"]
        assert math.isclose(rp["composite"], expected_rp)

        core3 = fs.evaluate_instrument("PT.GFE", ser, profile="core3")
        expected_3 = 0.5 * core3["kama_dual"] + 0.5 * core3["carry_sig"]
        assert math.isclose(core3["composite"], expected_3)
        full = fs.evaluate_instrument("PT.GFE", ser, profile="full")
        expected_full = (
            0.15 * full["donchian"] + 0.20 * full["kama_dual"] + 0.25 * full["carry_sig"]
        ) / 0.60
        assert math.isclose(full["composite"], expected_full)

    full_history = fs.evaluate_instrument("AU.SHF", _make_series(320, 0.002, 0.12))
    assert full_history["short_history"] is False
    assert full_history["long_dir"] != "新上市"
    expected = 0.35 * full_history["kama_dual"] + 0.65 * full_history["carry_sig"]
    assert math.isclose(full_history["composite"], expected)
    down = fs.evaluate_instrument("PD.GFE", _make_series(120, -0.002, -0.12))
    assert down["bucket"] == "新上市·短中偏空"


def test_stale_carry_ema_is_not_used_on_missing_day():
    ser = _make_series(320, daily_ret=0.002, carry_ann=0.12)
    ser[-1]["carry_ann"] = None
    result = fs.evaluate_instrument("LC.GFE", ser, profile="core2_rp")
    # 前 319 根曾形成有效 EMA，当天原始 Carry 缺失仍必须退出加权。
    assert fs.calc_ema_nullable([s["carry_ann"] for s in ser])[-1] is not None
    assert result["carry_missing"] is True
    assert result["carry_label"] == "缺口"
    assert result["carry_ema20_pct"] is None
    assert result["carry_sig"] == 0.0
    assert math.isclose(result["composite"], result["kama_dual"])


def test_cli_skips_under_60_bars_and_discloses_gap(tmp_path: Path, capsys):
    cache_dir = tmp_path / "cache"
    out_dir = tmp_path / "out"
    fs.save_cache(str(cache_dir), "PT.GFE", _make_series(120, 0.002, 0.12))
    fs.save_cache(str(cache_dir), "LI.GFE", _make_series(7, 0.002, 0.12))
    json_out = tmp_path / "result.json"
    rc = fs.main([
        "--universe", "standard", "--codes", "PT,LI", "--no-fetch", "--dry-run",
        "--cache-dir", str(cache_dir), "--out-dir", str(out_dir), "--json", str(json_out),
    ])
    assert rc == 0
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert [x["code"] for x in data["items"]] == ["PT.GFE"]
    assert data["items"][0]["short_history"] is True
    report = next(out_dir.glob("report_*.md")).read_text(encoding="utf-8")
    assert "数据缺口与跳过品种" in report
    assert "LI.GFE" in report and "历史根数不足（7 < 60）" in report
    assert "codes · 自定义品种(2)" in report
    assert "LI.GFE" in capsys.readouterr().out


def test_plan_distinguishes_normal_and_short_history(tmp_path: Path, capsys):
    cache_dir = tmp_path / "cache"
    fs.save_cache(str(cache_dir), "RB.SHF", _make_series(300, 0.002, 0.12))
    fs.save_cache(str(cache_dir), "PT.GFE", _make_series(120, 0.002, 0.12))
    assert fs.main(["--codes", "RB,PT", "--plan", "--cache-dir", str(cache_dir)]) == 0
    lines = capsys.readouterr().out.splitlines()
    rb_line = next(line for line in lines if line.startswith("RB.SHF"))
    pt_line = next(line for line in lines if line.startswith("PT.GFE"))
    assert rb_line.endswith("正常")
    assert pt_line.endswith("正常(短史)")


def test_seasonal_no_carry_excludes_carry_weight_but_preserves_display(tmp_path: Path):
    """生鲜品种只剔除 Carry 入仓权重，客观展示完整；CLI 可恢复旧行为。"""
    for code in ("LH.DCE", "JD.DCE"):
        ser = _make_series(320, daily_ret=0.002, carry_ann=-0.15)
        filtered = fs.evaluate_instrument(code, ser, profile="core2_rp")
        old = fs.evaluate_instrument(code, ser, profile="core2_rp", seasonal_carry_filter=False)
        assert filtered["carry_seasonal_excluded"] is True
        assert filtered["carry_ema20_pct"] == old["carry_ema20_pct"]
        assert filtered["carry_raw_pct"] == old["carry_raw_pct"]
        assert filtered["carry_near"] == old["carry_near"]
        assert filtered["carry_far"] == old["carry_far"]
        assert math.isclose(filtered["composite"], filtered["kama_dual"])
        assert math.isclose(filtered["mid_score"], filtered["goulding"])
        assert filtered["mid_divergence"] is False
        assert filtered["carry_label"].endswith("(季节性禁入)")
        expected_old = 0.35 * old["kama_dual"] + 0.65 * old["carry_sig"]
        assert math.isclose(old["composite"], expected_old)
        assert old["composite"] != filtered["composite"]

    cache_dir = tmp_path / "cache"
    out_dir = tmp_path / "out"
    json_out = tmp_path / "result.json"
    fs.save_cache(str(cache_dir), "LH.DCE", _make_series(100, 0.002, -0.15))
    rc = fs.main([
        "--codes", "LH", "--no-fetch", "--dry-run", "--seasonal-carry-filter", "false",
        "--cache-dir", str(cache_dir), "--out-dir", str(out_dir), "--json", str(json_out),
    ])
    assert rc == 0
    item = json.loads(json_out.read_text(encoding="utf-8"))["items"][0]
    assert item["carry_seasonal_excluded"] is False
    assert not item["carry_label"].endswith("(季节性禁入)")
    assert math.isclose(item["composite"], 0.35 * item["kama_dual"] + 0.65 * item["carry_sig"])


def test_portfolio_vol_target_secondary_scaling_and_codes_guard(tmp_path: Path):
    """60 日基础轨迹可放大低波组合；关闭及少量自定义品种守卫均退回 1/N。"""
    codes = ["RB.SHF", "CU.SHF", "AU.SHF", "AG.SHF"]
    loaded = {
        code: _make_series(130, daily_ret=0.0002 + i * 0.00005, carry_ann=0.12)
        for i, code in enumerate(codes)
    }
    # 同步缩放收益与复权价格，构造低波但仍有趋势/Carry 分散的有效组合。
    for ser in loaded.values():
        eq, raw = 1.0, 3000.0
        for bar in ser:
            bar["ret"] *= 0.1
            eq *= 1.0 + bar["ret"]
            raw *= 1.0 + bar["ret"]
            bar["price_adj"] = eq
            bar["high_adj"] = eq * 1.001
            bar["low_adj"] = eq * 0.999
            bar["raw_close"] = raw
    items = [fs.evaluate_instrument(code, loaded[code]) for code in codes]
    multiplier, sigma_base, samples = fs.calc_portfolio_vol_multiplier(
        loaded, items, portfolio_vol_target=0.10, portfolio_vol_win=60,
    )
    assert samples >= 60
    assert sigma_base is not None and 0 < sigma_base < 0.10
    assert multiplier > 1.0
    assert math.isclose(multiplier, min(4.0, 0.10 / sigma_base))
    assert fs.calc_portfolio_vol_multiplier(loaded, items, portfolio_vol_target=0) == (1.0, None, 0)

    sample = [{"code": "RB.SHF", "contract": "RB2705.SHF", "raw_lev": 0.40}]
    fs.apply_rebalance_buffer(sample, None, port_vol_mult=2.0)
    assert sample[0]["base_weight_pct"] == 40.0
    assert sample[0]["target_weight_pct"] == 80.0
    assert sample[0]["exec_weight_pct"] == 80.0

    cache_dir = tmp_path / "cache"
    for code in codes[:2]:
        fs.save_cache(str(cache_dir), code, loaded[code])
    base_args = [
        "--codes", "RB,CU", "--no-fetch", "--dry-run",
        "--cache-dir", str(cache_dir),
    ]
    shut_json = tmp_path / "shut.json"
    rc = fs.main([
        *base_args, "--out-dir", str(tmp_path / "out_off"), "--json", str(shut_json),
        "--portfolio-vol-target", "0",
    ])
    assert rc == 0
    shut = json.loads(shut_json.read_text(encoding="utf-8"))
    assert shut["params"]["portfolio_vol_multiplier"] == 1.0
    for item in shut["items"]:
        assert math.isclose(item["target_weight_pct"], item["raw_lev"] / 2 * 100)
        assert math.isclose(item["base_weight_pct"], item["target_weight_pct"])

    guard_json = tmp_path / "guard.json"
    rc = fs.main([
        *base_args, "--out-dir", str(tmp_path / "out_guard"), "--json", str(guard_json),
    ])
    assert rc == 0
    guard = json.loads(guard_json.read_text(encoding="utf-8"))
    assert guard["params"]["portfolio_vol_target"] == 0.0
    assert guard["params"]["portfolio_vol_auto_disabled"] is True
    assert [x["target_weight_pct"] for x in guard["items"]] == [
        x["target_weight_pct"] for x in shut["items"]
    ]
    prev = {"params": {
        "universe_signature": "standard:RB.SHF", "profile": "core2_rp",
        "seasonal_carry_filter": True, "portfolio_vol_target": 0.10,
    }}
    assert fs.state_config_changed(
        prev, "standard:RB.SHF", "core2_rp", seasonal_carry_filter=False,
    ) is True
    assert fs.state_config_changed(
        prev, "standard:RB.SHF", "core2_rp", portfolio_vol_target=0.0,
    ) is True


def test_classify_bucket_no_sign_contradiction():
    """回调/反弹标签不得与实际综合仓位方向反挂，趋势对冲单独标识。"""
    bucket, advice = fs.classify_bucket(
        "多", "空", "空", 1.0, -1.0, -1.0, 0.30, -1.0,
    )
    assert bucket == "空头反弹·短多占优"
    assert "轻仓试多" in advice
    bucket, _ = fs.classify_bucket(
        "空", "空", "空", -1.0, -1.0, -1.0, 0.30, -1.0,
    )
    assert bucket == "趋势偏空·贴水对冲多"
    bucket, _ = fs.classify_bucket(
        "多", "多", "多", 1.0, 1.0, 1.0, -0.30, 1.0,
    )
    assert bucket == "趋势偏多·升水对冲空"
