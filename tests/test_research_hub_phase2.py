import csv
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.quantify.research_hub import futures_adapter, ledger_store, momentum_adapter
from src.quantify.research_hub.common import today_shanghai
from src.quantify.theme_catalyst import data_sources, hub_cli, hub_runtime

_spec = importlib.util.spec_from_file_location(
    "futures_signal_phase2_test", ROOT / "src/workspace-init/futures_signal.py"
)
_futures_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_futures_module)
UNIVERSE_META = _futures_module.UNIVERSE_META


def _business_dates(count: int, end: date | None = None) -> list[date]:
    end = end or today_shanghai()
    days: list[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(days))


def _write_quotes(root: Path, code: str, closes: list[float], *, rt: bool = False, dates=None) -> None:
    days = dates or _business_dates(len(closes))
    store = root / "output" / "quotes-store"
    store.mkdir(parents=True, exist_ok=True)
    path = store / f"{code}.csv"
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["trade_date", "open", "high", "low", "close", "vol", "pct_chg", "rt"])
        prev = None
        for idx, (day, close) in enumerate(zip(days, closes)):
            pct = 0.0 if prev is None else (close / prev - 1.0) * 100.0
            writer.writerow([
                day.strftime("%Y%m%d"), f"{close:.4f}", f"{close * 1.01:.4f}",
                f"{close * 0.99:.4f}", f"{close:.4f}", "1200000", f"{pct:.6f}",
                "1" if rt and idx == len(closes) - 1 else "",
            ])
            prev = close


def _run_hub(root: Path, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "quantify.theme_catalyst.hub_cli", *args],
        cwd=str(root), env=env, capture_output=True, text=True, timeout=timeout, check=False,
    )


def _stat_snapshot(path: Path) -> tuple[bytes, int]:
    return path.read_bytes(), path.stat().st_mtime_ns


def _make_futures_cache(root: Path, count: int = 300) -> None:
    cache = root / "output" / "futures-signal" / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    days = _business_dates(count)
    for idx, code in enumerate(UNIVERSE_META):
        drift = 0.0012 * math.sin(idx * 1.31)
        amp = 0.006 * math.cos(idx * 0.37)
        carry = 0.04 + 0.025 * math.sin(idx * 0.67)
        price = 100.0
        series = []
        for j, day in enumerate(days):
            ret = drift + amp * math.sin((j + idx * 5) / 17.0)
            price *= (1.0 + ret)
            series.append({
                "trade_date": day.strftime("%Y%m%d"),
                "price_adj": round(price, 6),
                "high_adj": round(price * 1.012, 6),
                "low_adj": round(price * 0.988, 6),
                "ret": round(ret, 8),
                "carry_ann": carry + 0.004 * math.sin(j / 30.0),
                "carry_near": f"{code.split('.')[0]}2610",
                "carry_far": f"{code.split('.')[0]}2701",
                "carry_near_close": round(price, 4),
                "carry_far_close": round(price * 0.98, 4),
                "carry_dt_months": 4,
                "oi": 120000 + j * 100,
                "contract": f"{code.split('.')[0]}2609.{code.split('.')[1]}",
                "raw_close": round(price, 4),
                "delist_date": None,
                "roll": bool(idx == 2 and j == count - 2),
            })
        path = cache / f"{code.replace('.', '_')}.json"
        path.write_text(json.dumps({"code": code, "series": series}, ensure_ascii=False), encoding="utf-8")


def test_momentum_stock_snapshot_preserves_old_state_and_buffer24(tmp_path: Path) -> None:
    state = tmp_path / "output" / "momentum" / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state_payload = {
        "as_of": (today_shanghai() - timedelta(days=3)).isoformat(),
        "positions": [{"ts_code": "600000.SH", "weight": 0.06}, {"ts_code": "600027.SH", "weight": 0.06}],
        "cash_pct": 0.88,
    }
    state.write_text(json.dumps(state_payload, ensure_ascii=False), encoding="utf-8")
    before = _stat_snapshot(state)
    watch = tmp_path / "output" / "watchlist" / "watchlist.yaml"
    watch.parent.mkdir(parents=True, exist_ok=True)
    lines = ["holdings:"]
    count = 28
    closes_all = []
    for idx in range(count):
        code = f"{600000 + idx}.SH"
        closes = [10.0 * (1.0 + (0.0004 + idx * 0.00008) * j) for j in range(300)]
        closes_all.append(closes)
        _write_quotes(tmp_path, code, closes)
        lines.extend([
            f"  - ts_code: {code}",
            f"    name: 动量样本{idx:02d}",
            "    market: A",
            f"    note: 测试观察仓{idx}",
            "    added_at: 2026-10-18",
            "    source: prosperity-picking",
            "    PS: ai-compute",
            "    BS: B",
        ])
    watch.write_text("\n".join(lines) + "\n", encoding="utf-8")
    proc = _run_hub(tmp_path, "momentum-sync", "--root", str(tmp_path), "--mode", "preview")
    assert proc.returncode == 0, proc.stderr
    snapshot = json.loads((tmp_path / "output/research-hub/momentum/latest.json").read_text(encoding="utf-8"))
    stock = snapshot["stock_momentum"]
    assert stock["status"] == "ok", stock
    assert len(stock["decisions"]) == count
    assert stock["pool_size"] == count
    assert stock["rt_bar_count"] == 0
    assert stock["weekly_guard_triggered"] is True
    assert stock["vol_target"]["vol_scale"] > 0
    assert "buffer24" in stock
    assert "buffer_rank" in stock["params"] and stock["params"]["buffer_rank"] == 24
    by_code = {item["ts_code"]: item for item in stock["decisions"]}
    assert by_code["600000.SH"]["watch_meta"]["PS"] == "ai-compute"
    assert by_code["600000.SH"]["watch_meta"]["added_at"] == "2026-10-18"
    assert by_code["600000.SH"]["action_tag"] == "zero_out"
    assert "24" in by_code["600000.SH"]["remove_reason"]
    assert by_code["600027.SH"]["action_tag"] == "KEEP"
    assert by_code["600027.SH"]["slot_source"] == "老仓Buffer24"
    assert by_code["600027.SH"]["in_current_holding"] is True
    assert _stat_snapshot(state) == before


def _make_etf_workspace(tmp_path: Path) -> tuple[Path, Path, list[str], list[date]]:
    days = _business_dates(70)
    codes = ["510001.XSHG", "510002.XSHG", "510003.XSHG", "510004.XSHG", "510005.XSHG", "510006.XSHG"]
    slopes = [0.0035, 0.0025, -0.001, -0.002, -0.003, -0.004]
    for jq, slope in zip(codes, slopes):
        ts_code = jq.replace(".XSHG", ".SH")
        closes = [1.0 * math.exp(slope * i) for i in range(len(days))]
        _write_quotes(tmp_path, ts_code, closes, dates=days)
    pool = tmp_path / "output" / "etf-rotation" / "pool.yaml"
    pool.parent.mkdir(parents=True, exist_ok=True)
    text = ["# 测试 ETF 池"]
    for idx, code in enumerate(codes):
        text.extend([
            f"- ts_code: {code}",
            f"  name: 轮动样本{idx}",
            f"  note: {'QDII 测试标的' if idx == 0 else '宽基测试标的'}",
        ])
    pool.write_text("\n".join(text) + "\n", encoding="utf-8")
    state = tmp_path / "output" / "etf-rotation" / "state.json"
    state.write_text(json.dumps({"as_of": "2026-11-10", "positions": [{"ts_code": "510002.SH", "weight": 0.25}]}, ensure_ascii=False), encoding="utf-8")
    raw_json = tmp_path / "direct_etf.json"
    proc = subprocess.run(
        [
            sys.executable, str(ROOT / "src/workspace-init/etf_rotation_strategy.py"),
            "--pool", str(pool), "--state", str(state),
            "--store-dir", str(tmp_path / "output/quotes-store"),
            "--out-dir", str(tmp_path / "etf_reports"), "--dry-run", "--json", str(raw_json),
        ],
        cwd=str(tmp_path), capture_output=True, text=True, timeout=120, check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return pool, state, [code.replace(".XSHG", ".SH") for code in codes], days


def test_etf_dry_run_json_defensive_slot_and_qdii_warning(tmp_path: Path) -> None:
    _pool, state, _codes, _days = _make_etf_workspace(tmp_path)
    before = _stat_snapshot(state)
    raw = json.loads((tmp_path / "direct_etf.json").read_text(encoding="utf-8"))
    assert [d["ts_code"] for d in raw["decisions"]][:2] == ["510001.SH", "510002.SH"]
    assert all("score" in d and "r2" in d and "slope_ann" in d for d in raw["decisions"])
    assert len(raw["decisions"]) == 6
    assert raw["defensive"]["ts_code"] == "511880.SH"
    assert raw["defensive"]["slots"] == 2
    assert raw["defensive"]["weight"] == pytest.approx(0.5)
    assert set(raw["target_holdings"]) == {"510001.SH", "510002.SH"}
    assert raw["held_qdii_warnings"] and "510001.SH" in raw["held_qdii_warnings"][0]
    assert "2%" in raw["held_qdii_warnings"][0]
    assert _stat_snapshot(state) == before
    snapshot = momentum_adapter.sync_momentum(tmp_path, mode="preview", fetch_remote=False)
    assert snapshot["etf_rotation"]["status"] == "ok"
    assert snapshot["etf_rotation"]["defensive"]["slots"] == 2


def test_futures_38_market_snapshot_and_sandbox_switches(tmp_path: Path) -> None:
    _make_futures_cache(tmp_path)
    state = tmp_path / "output" / "futures-signal" / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text('{"positions":[]}', encoding="utf-8")
    proc = _run_hub(tmp_path, "futures-sync", "--root", str(tmp_path))
    assert proc.returncode == 0, proc.stderr
    baseline = json.loads((tmp_path / "output/research-hub/futures/latest.json").read_text(encoding="utf-8"))
    assert baseline["status"] == "ok"
    assert len(baseline["items"]) == 38
    assert len(baseline["sector_summary"]) == 7
    assert {"skipped", "changes", "sector_summary"} <= set(baseline)
    assert baseline["profile"] == "core2_rp"
    by_code = {item["code"]: item for item in baseline["items"]}
    for code in ("LH.DCE", "C.DCE"):
        assert by_code[code]["carry_seasonal_excluded"] is True
        assert by_code[code]["carry_ema20_pct"] is not None
    assert any(item["rebalance_action"] == "首建" for item in baseline["items"])

    # 构造一份兼容的上期正式老仓：其中一个品种权重略高，落进 20% 缓冲带。
    raw = json.loads((tmp_path / "output/research-hub/futures/raw/latest.json").read_text(encoding="utf-8"))
    target_item = next(item for item in raw["items"] if abs(float(item["exec_weight_pct"])) > 1e-6)
    perturbed = json.loads(json.dumps(raw))
    for item in perturbed["items"]:
        if item["code"] == target_item["code"]:
            item["exec_weight_pct"] = float(item["exec_weight_pct"]) * 1.1
            item["weight_pct"] = item["exec_weight_pct"]
    state.write_text(json.dumps(perturbed, ensure_ascii=False), encoding="utf-8")
    state_hash = hashlib.sha256(state.read_bytes()).hexdigest()

    second = _run_hub(tmp_path, "futures-sync", "--root", str(tmp_path))
    assert second.returncode == 0, second.stderr
    buffered = json.loads((tmp_path / "output/research-hub/futures/latest.json").read_text(encoding="utf-8"))
    assert {i["code"]: i for i in buffered["items"]}[target_item["code"]]["rebalance_action"] == "缓冲带免动"
    baseline_latest_hash = hashlib.sha256((tmp_path / "output/research-hub/futures/latest.json").read_bytes()).hexdigest()

    sb_buffer = futures_adapter.sandbox_futures(tmp_path, {"rebalance_buffer": 0})
    sb_item = {i["code"]: i for i in sb_buffer["items"]}[target_item["code"]]
    assert sb_item["rebalance_action"] == "需调仓"
    assert sb_item["exec_weight_pct"] == pytest.approx(sb_item["target_weight_pct"])

    sb_full = futures_adapter.sandbox_futures(tmp_path, {"profile": "full"})
    assert sb_full["profile"] == "full"
    assert any(
        abs(float(i["composite"]) - float(by_code[i["code"]]["composite"])) > 1e-6
        for i in sb_full["items"]
    )

    sb_seasonal = futures_adapter.sandbox_futures(tmp_path, {"seasonal_carry_filter": False})
    seasonal_map = {i["code"]: i for i in sb_seasonal["items"]}
    for code in ("LH.DCE", "C.DCE"):
        assert seasonal_map[code]["carry_seasonal_excluded"] is False
        assert abs(float(seasonal_map[code]["composite"]) - float(by_code[code]["composite"])) > 1e-6

    assert hashlib.sha256(state.read_bytes()).hexdigest() == state_hash
    assert hashlib.sha256((tmp_path / "output/research-hub/futures/latest.json").read_bytes()).hexdigest() == baseline_latest_hash


def test_ledger_yaml_without_pyyaml_due_and_void_audit(tmp_path: Path, monkeypatch) -> None:
    holdings_path = tmp_path / "output/portfolio/holdings.yaml"
    holdings_path.parent.mkdir(parents=True, exist_ok=True)
    today = today_shanghai()
    holdings_path.write_text(
        "holdings:\n"
        "  - code: 600001.SH\n"
        "    name: 测试投资\n"
        "    投资类型: 投资\n"
        "    估值方式: DCF+股息率\n"
        "    估值价格: 10~12\n"
        "    现价: 11\n"
        "    结论: 高估\n"
        "    更新时点: '2026-09-01'\n"
        "    cadence: quarterly\n"
        "    last_update: 2025-Q4\n"
        "    建仓价: 9\n"
        "    数量: 100\n"
        "    备注: 测试底账\n"
        "  - code: 600002.SH\n"
        "    name: 测试投机\n"
        "    投资类型: 投机\n"
        "    估值方式: 趋势\n"
        "    估值价格:\n"
        "    现价: 20\n"
        "    结论: 观察\n"
        "    更新时点: '2026-12-01'\n"
        "    cadence: monthly\n"
        f"    last_update: {today.strftime('%Y-%m')}\n"
        "    建仓价: 18\n"
        "    数量: 200\n"
        "    备注: 周期内\n",
        encoding="utf-8",
    )
    days = _business_dates(3)
    _write_quotes(tmp_path, "600001.SH", [12.0, 13.0, 14.0], dates=days)
    _write_quotes(tmp_path, "600002.SH", [19.0, 19.5, 20.0], dates=days)
    old_yaml = sys.modules.get("yaml", None)
    had_yaml = "yaml" in sys.modules
    monkeypatch.setitem(sys.modules, "yaml", None)
    view = ledger_store.load_holdings_view(tmp_path, today=today)
    monkeypatch.delitem(sys.modules, "yaml", raising=False)
    if had_yaml:
        sys.modules["yaml"] = old_yaml
    assert view["parser"] == "stdlib"
    assert view["count"] == 2
    assert view["due_count"] == 1
    by_code = {item["code"]: item for item in view["items"]}
    assert by_code["600001.SH"]["status"] == "DUE(该复核)"
    assert by_code["600001.SH"]["market_price"] == 14.0
    assert by_code["600001.SH"]["market_value"] == 1400.0
    assert by_code["600001.SH"]["discipline_warning"]
    assert by_code["600002.SH"]["status"] == "ok(周期内)"

    f1 = ledger_store.record_fill(tmp_path, {
        "trade_date": today.isoformat(), "strategy_source": "theme_catalyst", "symbol": "600003.SH",
        "name": "股票多头样本", "direction": "LONG", "action": "OPEN", "price": 10.0, "quantity": 100,
        "multiplier": 1, "fee": 5, "signal_ref_price": 9.9, "signal_ref": "sig:theme", "note": "开多",
    })
    ledger_store.record_fill(tmp_path, {
        "trade_date": today.isoformat(), "strategy_source": "theme_catalyst", "symbol": "600003.SH",
        "name": "股票多头样本", "direction": "LONG", "action": "CLOSE", "price": 12.0, "quantity": 100,
        "multiplier": 1, "fee": 5, "signal_ref_price": 11.8, "signal_ref": "sig:theme", "note": "平多",
    })
    f_short = ledger_store.record_fill(tmp_path, {
        "trade_date": today.isoformat(), "strategy_source": "futures_cta", "symbol": "RB.SHF",
        "name": "期货空头样本", "direction": "SHORT", "action": "OPEN", "price": 100.0, "quantity": 2,
        "multiplier": 10, "fee": 2, "signal_ref_price": 102.0, "signal_ref": "sig:cta", "note": "开空",
    })
    ledger_store.record_fill(tmp_path, {
        "trade_date": today.isoformat(), "strategy_source": "futures_cta", "symbol": "RB.SHF",
        "name": "期货空头样本", "direction": "SHORT", "action": "CLOSE", "price": 90.0, "quantity": 2,
        "multiplier": 10, "fee": 2, "signal_ref_price": 88.0, "signal_ref": "sig:cta", "note": "平空",
    })
    view2 = ledger_store.build_ledger(tmp_path, today=today)
    assert view2["attribution"]["theme_catalyst"]["realized_pnl"] == pytest.approx(190.0)
    assert view2["attribution"]["futures_cta"]["realized_pnl"] == pytest.approx(196.0)
    assert all(p["symbol"] != "600003.SH" and p["symbol"] != "RB.SHF" for p in view2["positions"])
    audit = view2["audit"]
    stock_open = next(a for a in audit if a.get("fill_id") == f1["fill_id"])
    short_open = next(a for a in audit if a.get("fill_id") == f_short["fill_id"])
    assert stock_open["slippage_bps"] == pytest.approx((10.0 / 9.9 - 1) * 10000, abs=0.01)
    assert short_open["slippage_bps"] == pytest.approx((102.0 - 100.0) / 102.0 * 10000, abs=0.01)

    f_void = ledger_store.record_fill(tmp_path, {
        "trade_date": today.isoformat(), "strategy_source": "manual_value", "symbol": "600009.SH",
        "name": "冲正样本", "direction": "LONG", "action": "OPEN", "price": 10.0, "quantity": 100,
        "multiplier": 1, "fee": 0, "signal_ref_price": None, "signal_ref": "manual", "note": "错录",
    })
    void_rec = ledger_store.void_fill(tmp_path, f_void["fill_id"], "重复录入")
    view3 = ledger_store.build_ledger(tmp_path, today=today)
    assert all(p["symbol"] != "600009.SH" for p in view3["positions"])
    assert any(a["fill_id"] == f_void["fill_id"] and a["voided"] for a in view3["audit"])
    assert any(a.get("void_of") == f_void["fill_id"] for a in view3["audit"])
    raw_lines = (tmp_path / "output/research-hub/ledger/fills.jsonl").read_text(encoding="utf-8").splitlines()
    assert any(f_void["fill_id"] in line for line in raw_lines)
    assert any(void_rec["fill_id"] in line for line in raw_lines)


def test_node_loopback_routes_and_scheduler_timezone(tmp_path: Path) -> None:
    # 先准备可被 /sandbox 使用的三套本地数据：Phase 1 回放、ETF 动量、期货缓存。
    replay = _run_hub(tmp_path, "replay", "--root", str(tmp_path), "--fixture", str(ROOT / "src/research-hub/replays/2026-12-21.json"))
    assert replay.returncode == 0, replay.stderr
    _make_etf_workspace(tmp_path)
    _make_futures_cache(tmp_path)
    (tmp_path / "output/futures-signal/state.json").write_text("{}", encoding="utf-8")
    script = r"""
import { Readable } from 'node:stream'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
const rootArg = process.argv[1]
const rootRepo = process.argv[2]
const mod = await import(pathToFileURL(`${rootRepo}/src/index.js`).href)
const sched = await import(pathToFileURL(`${rootRepo}/src/research-hub/scheduler.js`).href)
const settings = { get: () => ({ enabled: true, enabledSkills: [], defaultTarget: 'new', tushareToken: '', researchHubWorkspace: rootArg }), watch: () => () => {}, update: async () => {} }
function req(method, url, body) {
  const r = method === 'POST' ? Readable.from([Buffer.from(JSON.stringify(body || {}))]) : Readable.from([])
  r.method = method; r.url = url; r.socket = { remoteAddress: '127.0.0.1' }; r.headers = { host: '127.0.0.1:50142' }; return r
}
function invoke(handler, r) { return new Promise((resolve, reject) => { const res = { writeHead(s){this.status=s}, end(chunk){ resolve({status:this.status,json:JSON.parse(chunk)}) } }; Promise.resolve(handler(r,res)).catch(reject) }) }
const state = await invoke(mod.createResearchHubStateHandler(settings, null), req('GET', `/plugins/advisor-agent/research-hub/state?workspaceRoot=${encodeURIComponent(rootArg)}&replay=1`))
assert.equal(state.status, 200); assert.equal(state.json.builtin_replay, true); assert.equal(state.json.momentum.stock_momentum.decisions.length, 4)
const refresh = await invoke(mod.createResearchHubRefreshHandler(settings), req('POST','/plugins/advisor-agent/research-hub/refresh',{workspaceRoot:rootArg,target:'momentum',fetchRemote:false}))
assert.equal(refresh.status, 200); assert.equal(refresh.json.data.etf_rotation.status,'ok')
const sbM = await invoke(mod.createResearchHubSandboxHandler(settings), req('POST','/plugins/advisor-agent/research-hub/sandbox',{workspaceRoot:rootArg,date:'2026-12-21',tab:'momentum',config:{track:'etf',k:3,r2_min:0.2}}))
assert.equal(sbM.status, 200); assert.equal(sbM.json.tab,'momentum'); assert.equal(sbM.json.result.k,3)
const sbT = await invoke(mod.createResearchHubSandboxHandler(settings), req('POST','/plugins/advisor-agent/research-hub/sandbox',{workspaceRoot:rootArg,date:'2026-12-21',tab:'theme',config:{anchor_high_open_min:4.0}}))
assert.equal(sbT.status, 200); assert.equal(sbT.json.tab,'theme')
const sbF = await invoke(mod.createResearchHubSandboxHandler(settings), req('POST','/plugins/advisor-agent/research-hub/sandbox',{workspaceRoot:rootArg,date:'2026-12-21',tab:'futures',config:{profile:'full'}}))
assert.equal(sbF.status, 200); assert.equal(sbF.json.tab,'futures'); assert.equal(sbF.json.result.profile,'full'); assert.equal(sbF.json.result.items.length,38)
const ledgerHandler = mod.createResearchHubLedgerHandler()
const fillBody = {workspaceRoot:rootArg,action:'record_fill',payload:{trade_date:'2026-12-21',strategy_source:'manual_value',symbol:'600519.SH',name:'接口样本',direction:'LONG',action:'OPEN',price:10,quantity:100,multiplier:1,fee:1,signal_ref:'manual',note:'测试'}}
const fill = await invoke(ledgerHandler, req('POST','/plugins/advisor-agent/research-hub/ledger',fillBody))
assert.equal(fill.status, 200); assert.equal(fill.json.ledger.positions.length,1)
const fillId = fill.json.fill.fill_id
const voided = await invoke(ledgerHandler, req('POST','/plugins/advisor-agent/research-hub/ledger',{workspaceRoot:rootArg,action:'void_fill',fill_id:fillId,note:'接口冲正'}))
assert.equal(voided.status, 200); assert.equal(voided.json.ledger.positions.length,0)
const meta = await invoke(ledgerHandler, req('POST','/plugins/advisor-agent/research-hub/ledger',{workspaceRoot:rootArg,action:'update_meta',equity_capital:1000000,futures_capital:300000}))
assert.equal(meta.status, 200); assert.equal(meta.json.meta.equity_capital,1000000)
const now = new Date('2026-12-21T06:10:00Z')
assert.equal(sched.nextStageTrigger('momentum_intraday', now).toISOString(), '2026-12-21T06:45:00.000Z')
assert.equal(sched.nextStageTrigger('daily_close_sync', new Date('2026-12-21T08:00:00Z')).toISOString(), '2026-12-21T09:35:00.000Z')
assert.equal(sched.nextStageTrigger('daily_close_sync', new Date('2026-12-18T10:00:00Z')).toISOString(), '2026-12-21T09:35:00.000Z')
assert.equal(sched.nextStageTrigger('stage2', now).toISOString(), '2026-12-22T01:25:02.000Z')
console.log('phase2 host routes + scheduler ok')
"""
    env = os.environ.copy()
    env["RESEARCH_HUB_PYTHON"] = sys.executable
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(tmp_path), str(ROOT)],
        capture_output=True, text=True, timeout=240, env=env, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "phase2 host routes + scheduler ok" in proc.stdout


def test_dryrun_isolates_all_writes_and_clears_ledger(tmp_path: Path) -> None:
    _make_etf_workspace(tmp_path)
    _make_futures_cache(tmp_path)
    # 三份正式 state、观察仓与持仓底账是永远只读的历史真源。
    momentum_state = tmp_path / "output/momentum/state.json"
    momentum_state.parent.mkdir(parents=True, exist_ok=True)
    momentum_state.write_text('{"positions":[]}', encoding="utf-8")
    watchlist = tmp_path / "output/watchlist/watchlist.yaml"
    watchlist.parent.mkdir(parents=True, exist_ok=True)
    watchlist.write_text("holdings: []\n", encoding="utf-8")
    futures_state = tmp_path / "output/futures-signal/state.json"
    futures_state.write_text('{"positions":[]}', encoding="utf-8")
    holdings = tmp_path / "output/portfolio/holdings.yaml"
    holdings.parent.mkdir(parents=True, exist_ok=True)
    holdings.write_text("holdings: []\n", encoding="utf-8")
    etf_state = tmp_path / "output/etf-rotation/state.json"
    sources = [momentum_state, etf_state, futures_state, holdings, watchlist]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
    quote_before = hashlib.sha256((tmp_path / "output/quotes-store/510001.SH.csv").read_bytes()).hexdigest()

    momentum = momentum_adapter.sync_momentum(tmp_path, mode="preview", fetch_remote=True, dry_run=True)
    assert momentum["source_mode"] == "dryrun_snapshot"
    assert (tmp_path / "output/research-hub/_dryrun/momentum/latest.json").is_file()
    assert not (tmp_path / "output/research-hub/momentum/latest.json").exists()
    futures = futures_adapter.sync_futures(tmp_path, fetch_remote=True, dry_run=True)
    assert futures["source_mode"] == "dryrun_snapshot"
    assert (tmp_path / "output/research-hub/_dryrun/futures/latest.json").is_file()
    assert not (tmp_path / "output/research-hub/futures/latest.json").exists()

    record = ledger_store.record_fill(tmp_path, {
        "trade_date": today_shanghai().isoformat(), "strategy_source": "theme_catalyst",
        "symbol": "688489.SH", "name": "演练样本", "direction": "LONG", "action": "OPEN",
        "price": 41.2, "quantity": 500, "multiplier": 1, "fee": 5,
        "signal_ref_price": 40.98, "signal_ref": "dryrun", "note": "演练录单",
    }, dry_run=True)
    dry_fills = tmp_path / "output/research-hub/_dryrun/ledger/fills.jsonl"
    assert dry_fills.is_file() and record["fill_id"] in dry_fills.read_text(encoding="utf-8")
    assert not (tmp_path / "output/research-hub/ledger/fills.jsonl").exists()
    assert ledger_store.build_ledger(tmp_path, dry_run=True)["positions"][0]["symbol"] == "688489.SH"
    cleared = ledger_store.ledger_action(tmp_path, "clear_dryrun", {}, dry_run=True)
    assert cleared["ledger"]["positions"] == []
    assert not dry_fills.exists()

    for path, digest in before.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, path
    assert hashlib.sha256((tmp_path / "output/quotes-store/510001.SH.csv").read_bytes()).hexdigest() == quote_before


def test_spike_peak_uses_recent_limit_up_wave_then_250d_fallback() -> None:
    days = _business_dates(80)
    dates = [day.strftime("%Y%m%d") for day in days]
    rows, basics = [], []
    for idx, day in enumerate(dates):
        # 年初存在 100 元旧高点；最近 4 连板阶段最高价只有 24 元。
        recent_board = 68 <= idx <= 71
        close = 18.0 if idx >= 72 else (20.0 + (idx - 68) * 0.8 if recent_board else 30.0)
        high = 100.0 if idx < 20 else (22.0 + (idx - 68) * 0.6 if recent_board else close * 1.01)
        rows.append({
            "trade_date": day, "open": close, "high": high, "low": close, "close": close,
            "pre_close": close, "pct_chg": 19.98 if recent_board else 1.0,
            "vol": 100000, "amount": 100000,
        })
        basics.append({"trade_date": day, "turnover_rate": 50.0 if idx >= 71 else 1.0})
    result = data_sources.build_memory_input("603232.SH", rows, basics, dates, today_shanghai().isoformat(), 20.0)
    ctx, mem = result["market_context"], result["memory_input"]
    assert ctx["peak_scope"] == "recent_60d_limit_up_wave"
    assert ctx["median_amt_20d"] == 10000.0
    assert ctx["ref_day_amt"] == 10000.0
    assert ctx["peak_price"] < 30.0
    assert mem["days_since_spike_peak"] < 60
    assert mem["cum_turnover_since_peak"] < 10.0
    assert mem["drawdown_from_peak"] == pytest.approx((ctx["peak_price"] - 18.0) / ctx["peak_price"], abs=1e-4)

    calm_rows = [dict(row, pct_chg=1.0) for row in rows]
    calm = data_sources.build_memory_input("603232.SH", calm_rows, basics, dates, today_shanghai().isoformat(), 20.0)
    assert calm["market_context"]["peak_scope"] == "250d_fallback"
    assert calm["market_context"]["peak_price"] == 100.0


def test_legacy_panel_readonly_import_backfill_and_fixture_alignment(tmp_path: Path, monkeypatch) -> None:
    fixture = json.loads((ROOT / "src/research-hub/replays/2026-12-21.json").read_text(encoding="utf-8"))
    members = fixture["stage1"]["payload"]["theme_meta"]["members"]
    assert [(m["ts_code"], m["tier"]) for m in members] == [
        ("003029.SZ", "leader_10cm"), ("603232.SH", "leader_10cm"),
        ("688489.SH", "elastic_20cm"), ("002268.SZ", "capacity_core"),
    ]
    payload = fixture["stage1"]["payload"]
    panel = {
        "macro_sentiment_quantile": payload["macro_sentiment_quantile"],
        "event": payload["event"],
        "histories": payload["histories"],
        "auctions": {code: {k: v for k, v in sample.items() if k != "raw"} for code, sample in fixture["auction_snapshot"]["samples"].items()},
    }
    legacy_dir = tmp_path / "output/theme-catalyst"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    (legacy_dir / "panel_payload.json").write_text(json.dumps(panel, ensure_ascii=False), encoding="utf-8")
    overlay = {"version": "workspace-dynamic", "themes": {payload["event"]["theme_id"]: payload["theme_meta"]}}
    (legacy_dir / "themes_registry.overlay.json").write_text(json.dumps(overlay, ensure_ascii=False), encoding="utf-8")
    state = hub_runtime.get_state(tmp_path, fixture_dir=ROOT / "src/research-hub/replays")
    assert state["active"]["mode"] == "legacy_panel"
    assert state["active"]["importable"] is True
    assert state["active"]["result"]["action"] == "ANCHOR_OK_NO_COMFORT_TARGET"
    assert len(state["active"]["result"]["candidate_diagnostics"]) == 4
    imported = hub_runtime.import_legacy_panel(tmp_path, "2026-12-21")
    assert imported["action"] == "ANCHOR_OK_NO_COMFORT_TARGET"
    assert json.loads((tmp_path / "output/research-hub/runs/2026-12-21/status.json").read_text(encoding="utf-8"))["mode"] == "legacy_import"

    backfill_root = tmp_path / "backfill_workspace"
    hub_runtime.import_replay_fixture(backfill_root, ROOT / "src/research-hub/replays/2026-12-21.json")
    fake_samples = {
        code: {
            "open_price": 10.0,
            "auction_amt": sample["auction_amt"], "volume_lots": 1000,
        }
        for code, sample in fixture["auction_snapshot"]["samples"].items()
    }
    # 用真实昨收换算回与夹具一致的 open_pct，验证回补路径而非重新解释行情。
    for code, sample in fake_samples.items():
        prev_close = payload["market_context"][code]["prev_close"]
        sample["open_price"] = prev_close * (1 + fixture["auction_snapshot"]["samples"][code]["open_pct"] / 100.0)
    monkeypatch.setattr(hub_runtime, "fetch_eastmoney_history_first_sample", lambda code, day: fake_samples[code])
    backfilled = hub_runtime.backfill_stage2(backfill_root, "2026-12-21")
    assert backfilled["action"] == "ANCHOR_OK_NO_COMFORT_TARGET"
    status = json.loads((backfill_root / "output/research-hub/runs/2026-12-21/status.json").read_text(encoding="utf-8"))
    assert status["mode"] == "post_open_backfill"
    snap = json.loads((backfill_root / "output/research-hub/runs/2026-12-21/auction_snapshot.json").read_text(encoding="utf-8"))
    assert snap["mode"] == "post_open_backfill"
    assert all(sample["bid_lock_ratio"] == 0.0 for sample in snap["samples"].values())

    # 实时窗口放宽至 09:25:00–09:29:59。
    monkeypatch.setattr(
        hub_cli, "shanghai_now",
        lambda: datetime.combine(today_shanghai(), time(9, 29, 59), ZoneInfo("Asia/Shanghai")),
    )
    hub_cli._stage2_time_guard(today_shanghai().isoformat())


def test_stage_dryrun_failure_and_preview_state_never_touch_formal_runs(tmp_path: Path, monkeypatch) -> None:
    # 失败路径：缺 plan / 缺演练 stage1 时，错误状态只落 _dryrun/stage_runtime。
    error_root = tmp_path / "error_workspace"
    error_root.mkdir()
    rc1 = hub_cli.main([
        "stage1", "--root", str(error_root), "--date", "2026-12-21",
        "--dryrun", "--plan", str(error_root / "missing_plan.json"),
    ])
    rc2 = hub_cli.main([
        "stage2", "--root", str(error_root), "--date", "2026-12-21",
        "--dryrun", "--ignore-time-guard",
    ])
    assert rc1 == 2 and rc2 == 2
    formal_runs = error_root / "output" / "research-hub" / "runs"
    assert not formal_runs.exists()
    dry_status_path = (
        error_root / "output" / "research-hub" / "_dryrun" / "stage_runtime"
        / "output" / "research-hub" / "runs" / "2026-12-21" / "status.json"
    )
    assert dry_status_path.is_file()
    stages = json.loads(dry_status_path.read_text(encoding="utf-8"))["stages"]
    assert stages["stage1"]["state"] == "error" and stages["stage2"]["state"] == "error"

    # 成功路径：用真实夹具模拟两个阶段在隔离目录产出，CLI state --dryrun 可读回演练结果。
    ok_root = tmp_path / "ok_workspace"
    ok_root.mkdir()
    fixture = ROOT / "src/research-hub/replays/2026-12-21.json"
    dry_stage_root = hub_cli._stage_run_root(ok_root, True)
    fixture_payload = json.loads(fixture.read_text(encoding="utf-8"))["stage1"]["payload"]
    dry_plan = ok_root / "output/research-hub/_dryrun/plans/2026-12-21.json"
    dry_plan.parent.mkdir(parents=True, exist_ok=True)
    dry_plan.write_text(json.dumps({
        "trade_date": "2026-12-21", "event": fixture_payload["event"],
        "theme_meta": fixture_payload["theme_meta"],
        "macro_sentiment_quantile": fixture_payload["macro_sentiment_quantile"],
        "config": fixture_payload.get("config") or {},
    }, ensure_ascii=False), encoding="utf-8")

    def fake_freeze(root, trade_date, plan_file=None, plan=None, plan_source=None, token=None, token_root=None):
        assert Path(root) == dry_stage_root
        payload = json.loads(fixture.read_text(encoding="utf-8"))["stage1"]["payload"]
        envelope = hub_runtime._make_stage1_envelope(payload, "2026-12-21T08:00:00+08:00", trade_date)
        hub_runtime.atomic_write_json(hub_runtime.run_dir(root, trade_date) / "stage1.json", envelope)
        return envelope

    def fake_run_stage2(root, trade_date, wait_seconds=8.0):
        assert Path(root) == dry_stage_root
        return hub_runtime.import_replay_fixture(root, fixture)

    monkeypatch.setattr(hub_cli, "freeze_stage1", fake_freeze)
    monkeypatch.setattr(hub_cli, "run_stage2", fake_run_stage2)
    assert hub_cli.main(["stage1", "--root", str(ok_root), "--date", "2026-12-21", "--dryrun"]) == 0
    assert hub_cli.main(["stage2", "--root", str(ok_root), "--date", "2026-12-21", "--dryrun", "--ignore-time-guard"]) == 0
    assert not (ok_root / "output/research-hub/runs").exists()
    assert (hub_runtime.run_dir(dry_stage_root, "2026-12-21") / "result.json").is_file()

    dry_state = _run_hub(ok_root, "state", "--root", str(ok_root), "--date", "2026-12-21", "--dryrun")
    assert dry_state.returncode == 0, dry_state.stderr
    parsed = json.loads(dry_state.stdout)
    assert parsed["active"]["dry_run_stage"] is True
    assert parsed["active"]["result"]["action"] == "ANCHOR_OK_NO_COMFORT_TARGET"
    formal_state = _run_hub(ok_root, "state", "--root", str(ok_root), "--date", "2026-12-21")
    parsed_formal = json.loads(formal_state.stdout)
    assert parsed_formal["active"]["mode"] != "replay"
    assert parsed_formal.get("dry_run_stage") is False
    assert parsed_formal["active"].get("dry_run_stage") is not True


def test_static_regressions_for_workspace_binding_and_dryrun_ui() -> None:
    ui = (ROOT / "lib/research-hub-ui.js").read_text(encoding="utf-8")
    boot_start = ui.index("const boot = async () =>")
    boot_end = ui.index("void boot()", boot_start)
    boot_block = ui[boot_start:boot_end]
    assert "setWorkspaceRoot(root)" in boot_block
    assert boot_block.index("setWorkspaceRoot(root)") < boot_block.index("await loadState('', root, false, dryRun)")
    plan_start = ui.index("async function generateTodayPlan()")
    plan_block = ui[plan_start:ui.index("async function importLegacy()", plan_start)]
    assert "submitInstruction(instruction, 'new', { id: 'theme-catalyst' }, { date }, { workspaceRoot })" in plan_block
    assert "if (!dryRun) await loadState(date, workspaceRoot, false, dryRun)" not in ui
    assert "tab, config: sandboxDraft, dryRun" in ui
    client = (ROOT / "lib/client.js").read_text(encoding="utf-8")
    assert "function resolveNewSessionWorkspaceId(preferredWorkspaceRoot)" in client
    assert "resolveNewSessionWorkspaceId(options && options.workspaceRoot)" in client
    assert "async function submitInstruction(instruction, target, skill, values, options)" in client
    host = (ROOT / "src/index.js").read_text(encoding="utf-8")
    assert "body.dryRun === true ? ['--dryrun']" in host


def test_momentum_dryrun_reads_confirmed_state_and_watchlist_with_missing_quotes(tmp_path: Path) -> None:
    momentum_state = tmp_path / "output/momentum/state.json"
    momentum_state.parent.mkdir(parents=True, exist_ok=True)
    momentum_state.write_text(json.dumps({
        "as_of": "2026-12-18", "positions": [{"ts_code": "600001.SH", "weight": 0.0562}],
        "target": ["600001.SH"], "equity_pct": 0.8993, "cash_pct": 0.1007,
        "vol_scale": 0.8993, "realized_vol": 0.278, "regime": "range",
    }, ensure_ascii=False), encoding="utf-8")
    etf_state = tmp_path / "output/etf-rotation/state.json"
    etf_state.parent.mkdir(parents=True, exist_ok=True)
    etf_state.write_text(json.dumps({
        "as_of": "2026-11-10", "positions": [{"ts_code": "511090.SH", "weight": 0.25}],
        "target": ["511090.SH"], "equity_pct": 0.25, "cash_pct": 0.75,
        "defensive": {"ts_code": "511880.XSHG", "slots": 3, "weight": 0.75},
    }, ensure_ascii=False), encoding="utf-8")
    watch = tmp_path / "output/watchlist/watchlist.yaml"
    watch.parent.mkdir(parents=True, exist_ok=True)
    watch.write_text(
        "holdings:\n"
        "  - ts_code: 600001.SH\n"
        "    name: 景气龙头\n"
        "    market: A\n"
        "    note: 订单兑现跟踪逻辑\n"
        "    added_at: 2026-10-18\n"
        "    source: prosperity-picking\n"
        "    PS: ai-compute\n"
        "    PS_DATE: 2026-10-18\n"
        "    BS: B\n"
        "  - ts_code: 600002.SH\n"
        "    name: 缺行情观察票\n"
        "    note: 只读观察，不因缺行情整页失败\n"
        "    PS: robot\n",
        encoding="utf-8",
    )
    pool = tmp_path / "output/etf-rotation/pool.yaml"
    pool.parent.mkdir(parents=True, exist_ok=True)
    pool.write_text(
        "- ts_code: 511090.XSHG\n  name: 30年国债ETF\n  note: 债券高久期\n"
        "- ts_code: 513100.XSHG\n  name: 纳指ETF\n  note: QDII 核溢价\n",
        encoding="utf-8",
    )
    closes = [1.0 + i * 0.01 for i in range(25)]
    _write_quotes(tmp_path, "600001.SH", closes)
    data = momentum_adapter.read_momentum(tmp_path, dry_run=True)
    assert data["status"] == "baseline_only"
    assert not (tmp_path / "output/research-hub/momentum/latest.json").exists()
    stock = data["confirmed"]["stock"]
    assert stock["as_of"] == "2026-12-18" and stock["vol_scale"] == 0.8993
    pos = stock["positions"][0]
    assert pos["ts_code"] == "600001.SH" and pos["ps"] == "ai-compute"
    assert pos["note"] == "订单兑现跟踪逻辑" and pos["quote_status"] == "ok"
    etf = data["confirmed"]["etf"]
    assert etf["positions"][0]["ts_code"] == "511090.SH"
    assert etf["defensive"]["ts_code"] == "511880.SH" and etf["defensive"]["slots"] == 3
    watch_pool = data["watchlist_pool"]
    assert watch_pool["count"] == 2
    assert watch_pool["ps_groups"]["ai-compute"] == 1
    by_code = {item["ts_code"]: item for item in watch_pool["items"]}
    assert by_code["600001.SH"]["ps"] == "ai-compute" and by_code["600001.SH"]["in_confirmed_stock"] is True
    assert by_code["600001.SH"]["note"] == "订单兑现跟踪逻辑"
    assert by_code["600001.SH"]["mom20"] is not None
    assert by_code["600002.SH"]["quote_status"] == "missing"
    synced = momentum_adapter.sync_momentum(tmp_path, dry_run=True)
    assert synced["status"] == "baseline_only"
    assert synced["confirmed"]["stock"]["positions"][0]["ts_code"] == "600001.SH"
    assert synced["watchlist_pool"]["count"] == 2
    assert synced["watchlist_pool"]["ps_groups"]["ai-compute"] == 1
    # 观察仓元数据透传到策略 JSON。
    spec = importlib.util.spec_from_file_location(
        "momentum_strategy_meta_test", ROOT / "src/workspace-init/momentum_strategy.py"
    )
    momentum_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(momentum_mod)
    meta = momentum_mod.WatchItem(
        ts_code="600001.SH", name="景气龙头", market="A", note="跟踪逻辑",
        added_at="2026-10-18", source="prosperity-picking",
        extras={"PS": "ai-compute", "PS_DATE": "2026-10-18", "BS": "B"},
    ).watch_meta()
    assert meta == {
        "note": "跟踪逻辑", "market": "A", "name": "景气龙头",
        "added_at": "2026-10-18", "source": "prosperity-picking",
        "PS": "ai-compute", "PS_DATE": "2026-10-18", "BS": "B",
    }


def test_futures_aligned_vs_true_buffer_and_adapter_normalization() -> None:
    # 脚本层：目标与现仓完全一致 -> 持仓一致；真漂移落在 20% 带内 -> 缓冲带免动。
    items = [
        {"code": "A.SHF", "contract": "A2609", "raw_lev": 0.10},
        {"code": "B.SHF", "contract": "B2609", "raw_lev": 0.104},
    ]
    prev = {"items": [
        {"code": "A.SHF", "contract": "A2609", "exec_weight_pct": 5.0, "weight_pct": 5.0},
        {"code": "B.SHF", "contract": "B2609", "exec_weight_pct": 5.0, "weight_pct": 5.0},
    ]}
    counts = _futures_module.apply_rebalance_buffer(items, prev, buffer_pct=0.20, vol_target=0.15, port_vol_mult=1.0)
    assert set(counts) == {"rebalance", "roll", "hold", "init"}
    assert items[0]["rebalance_action"] == "持仓一致"
    assert items[1]["rebalance_action"] == "缓冲带免动"
    assert counts["hold"] == 2

    # 存量 state.json 由 adapter 只读归一，并返回六类细分计数。
    raw = {"as_of": "2026-12-21", "params": {"profile": "core2_rp"}, "items": [
        {"code": "A.SHF", "name": "A", "sector": "有色", "target_weight_pct": 5.0, "exec_weight_pct": 5.0, "rebalance_action": "缓冲带免动"},
        {"code": "B.SHF", "name": "B", "sector": "有色", "target_weight_pct": 5.2, "exec_weight_pct": 5.0, "rebalance_action": "缓冲带免动"},
        {"code": "C.SHF", "name": "C", "sector": "黑色", "target_weight_pct": 0.0, "exec_weight_pct": 0.0, "rebalance_action": "首建"},
        {"code": "D.SHF", "name": "D", "sector": "黑色", "target_weight_pct": 4.0, "exec_weight_pct": 2.0, "rebalance_action": "需调仓(转向)"},
        {"code": "E.SHF", "name": "E", "sector": "航运", "target_weight_pct": 4.0, "exec_weight_pct": 4.0, "rebalance_action": "换月移仓"},
    ]}
    normalized = futures_adapter.decorate_futures_payload(raw)
    by_code = {item["code"]: item for item in normalized["items"]}
    assert by_code["A.SHF"]["rebalance_action"] == "持仓一致"
    assert by_code["B.SHF"]["rebalance_action"] == "缓冲带免动"
    assert by_code["C.SHF"]["rebalance_action"] == "空仓观望"
    assert normalized["summary"]["action_counts"] == {
        "rebalance": 1, "roll": 1, "buffered": 1, "aligned": 1, "flat": 1, "init": 0,
    }


def test_ui_header_decoupled_and_futures_core_columns() -> None:
    ui = (ROOT / "lib/research-hub-ui.js").read_text(encoding="utf-8")
    header_start = ui.index("h('header', { style: { display: 'flex'")
    header_end = ui.index("dryRun ? h('div', { 'data-testid': 'research-hub-dryrun-banner'", header_start)
    header = ui[header_start:header_end]
    for forbidden in ("research-hub-stage1-button", "research-hub-stage2-button", "搜热点生成今日计划", "载入回放", "StageLight", "沙盒调参"):
        assert forbidden not in header
    toolbar_start = ui.index("const themeToolbar = h('div'")
    toolbar_end = ui.index("return h('div', { style: rootStyle", toolbar_start)
    toolbar = ui[toolbar_start:toolbar_end]
    for required in ("research-hub-stage1-button", "research-hub-stage2-button", "搜热点生成计划", "载入回放", "StageLight", "沙盒调参"):
        assert required in toolbar
    assert "tab === 'theme' ? themeToolbar : null" in ui
    assert "useState('confirmed')" in ui
    assert "当前已定组合" in ui and "观察仓池 (watchlist)" in ui
    assert "['品种', '板块', '共振结论', '综合分', '三周期 (近 / 中 / 远)'" in ui


def test_stage1_resolves_plan_from_existing_stage1_and_legacy_without_plan_file(tmp_path: Path, monkeypatch) -> None:
    # 已有正式 stage1.json、但 plans/<date>.json 缺失。
    fixture = json.loads((ROOT / "src/research-hub/replays/2026-12-21.json").read_text(encoding="utf-8"))
    payload = fixture["stage1"]["payload"]
    run = tmp_path / "output/research-hub/runs/2026-12-21"
    run.mkdir(parents=True, exist_ok=True)
    (run / "stage1.json").write_text(json.dumps(fixture["stage1"], ensure_ascii=False), encoding="utf-8")
    plan = hub_runtime.resolve_or_synthesize_plan(tmp_path, "2026-12-21")
    assert plan["event"]["theme_id"] == payload["event"]["theme_id"]
    assert plan["theme_meta"]["members"] == payload["theme_meta"]["members"]
    captured = {}

    def fake_freeze(root, trade_date, plan_file=None, plan=None, plan_source=None, token=None, token_root=None):
        captured["plan"] = plan
        return {"trade_date": trade_date, "frozen_at": "2026-12-21T08:00:00+08:00", "payload_sha256": "test"}

    monkeypatch.setattr(hub_cli, "freeze_stage1", fake_freeze)
    rc = hub_cli.main(["stage1", "--root", str(tmp_path), "--date", "2026-12-21"])
    assert rc == 0
    assert captured["plan"]["trade_date"] == "2026-12-21"
    assert captured["plan"]["event"]["decision_time"] == "2026-12-21T09:25:00"
    assert not (tmp_path / "output/research-hub/plans").exists()

    # 旧面板 payload + overlay 也可以作为计划源。
    legacy_root = tmp_path / "legacy"
    legacy_dir = legacy_root / "output/theme-catalyst"
    legacy_dir.mkdir(parents=True)
    panel = {
        "macro_sentiment_quantile": payload["macro_sentiment_quantile"],
        "event": payload["event"], "histories": payload["histories"],
        "auctions": {code: {k: v for k, v in sample.items() if k != "raw"} for code, sample in fixture["auction_snapshot"]["samples"].items()},
    }
    (legacy_dir / "panel_payload.json").write_text(json.dumps(panel, ensure_ascii=False), encoding="utf-8")
    (legacy_dir / "themes_registry.overlay.json").write_text(json.dumps({
        "version": "workspace-dynamic", "themes": {payload["event"]["theme_id"]: payload["theme_meta"]},
    }, ensure_ascii=False), encoding="utf-8")
    legacy_plan = hub_runtime.resolve_or_synthesize_plan(legacy_root, "2026-12-21", dryrun=True)
    assert legacy_plan["event"]["theme_id"] == payload["event"]["theme_id"]
    assert len(legacy_plan["theme_meta"]["members"]) == 4
    with pytest.raises(hub_runtime.HubRuntimeError, match="尚未生成 2026-12-21 的盘前题材计划"):
        hub_runtime.resolve_or_synthesize_plan(tmp_path / "nothing", "2026-12-21")


def test_provision_assets_include_portfolio_tracker_management() -> None:
    host = (ROOT / "src/index.js").read_text(encoding="utf-8")
    client = (ROOT / "lib/client.js").read_text(encoding="utf-8")
    assert "'scripts/manage_holdings.py'" in host
    assert "'scripts/portfolio-tracker/SKILL.md'" in host
    assert "portfolio-tracker', 'scripts', 'manage_holdings.py'" in host
    assert "case 'portfolio-tracker':" in client
    for asset in (
        "scripts/manage_holdings.py", "scripts/portfolio-tracker/SKILL.md",
        "scripts/fetch_quotes.py", "scripts/fetch_forecast.py",
        "scripts/stock-valuation/SKILL.md", "scripts/stock-valuation/data-source.md",
    ):
        assert asset in client


def test_dynamic_memory_filters_inactive_and_ignores_static_seed(tmp_path: Path) -> None:
    theme_meta = {
        "name": "动态新题材", "updated_at": "2026-12-21", "summary": "隔夜催化",
        "members": [
            {"ts_code": "000158.SZ", "name": "过时常山北明", "tier": "leader_10cm", "board_limit": 10.0, "active": False, "last_verified_at": "2026-12-01", "note": "已掉队"},
            {"ts_code": "603001.SH", "name": "新龙头", "tier": "leader_10cm", "board_limit": 10.0, "active": True},
            {"ts_code": "688001.SH", "name": "新先锋", "tier": "elastic_20cm", "board_limit": 20.0, "purity": "high", "active": True},
        ],
        "blacklist": [],
    }
    assert [m["ts_code"] for m in hub_runtime._active_members(theme_meta, "2026-12-21T09:25:00")] == ["603001.SH", "688001.SH"]
    event = hub_runtime.CatalystEvent("dynamic_new", "A", "2026-12-19T08:00:00", "2026-12-21T09:25:00")
    auctions = {
        "603001.SH": hub_runtime.AuctionBar("603001.SH", 3.0, 1500, 100000),
        "688001.SH": hub_runtime.AuctionBar("688001.SH", 3.0, 1500, 100000),
    }
    result = hub_runtime.evaluate_auction_dispatch(theme_meta, event, {}, auctions)
    assert {d["ts_code"] for d in result["candidate_diagnostics"]} == {"603001.SH", "688001.SH"}
    # CLI 只读工作区动态库；即使工作区存在静态种子路径，也不会回退或强合并基础池。
    overlay = tmp_path / "output/theme-catalyst/themes_registry.overlay.json"
    overlay.parent.mkdir(parents=True)
    payload = {
        "macro_sentiment_quantile": 0.55,
        "event": {"theme_id": "dynamic_new", "catalyst_level": "A", "pub_time": "2026-12-19T08:00:00", "decision_time": "2026-12-21T09:25:00"},
        "histories": {"603001.SH": {}, "688001.SH": {}},
        "auctions": {code: {"open_pct": 3.0, "auction_amt": 1500, "prev_day_amt": 100000} for code in auctions},
    }
    input_json = tmp_path / "payload.json"
    input_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    env = os.environ.copy(); env["PYTHONPATH"] = str(ROOT / "src")
    missing = subprocess.run(
        [sys.executable, "-m", "quantify.theme_catalyst.cli", "--input-json", str(input_json)],
        cwd=str(tmp_path), env=env, capture_output=True, text=True, check=False,
    )
    assert missing.returncode == 1 and "动态题材记忆库不存在" in missing.stdout
    overlay.write_text(json.dumps({"version": "workspace-dynamic", "themes": {"dynamic_new": theme_meta}}, ensure_ascii=False), encoding="utf-8")
    ok = subprocess.run(
        [sys.executable, "-m", "quantify.theme_catalyst.cli", "--overlay", str(overlay), "--input-json", str(input_json)],
        cwd=str(tmp_path), env=env, capture_output=True, text=True, check=False,
    )
    assert ok.returncode == 0, ok.stderr + ok.stdout
    cli_result = json.loads(ok.stdout)
    assert {d["ts_code"] for d in cli_result["candidate_diagnostics"]} == {"603001.SH", "688001.SH"}


def test_scheduled_session_claim_idempotency_and_stage_time(tmp_path: Path) -> None:
    script = r"""
import { Readable } from 'node:stream'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
const workspace = process.argv[1]
const repo = process.argv[2]
const host = await import(pathToFileURL(`${repo}/src/index.js`).href)
const schedMod = await import(pathToFileURL(`${repo}/src/research-hub/scheduler.js`).href)
const settings = { get: () => ({ researchHubWorkspace: workspace }), watch: () => () => {}, update: async () => {} }
const scheduler = schedMod.createResearchHubScheduler({ pluginRoot: repo, getWorkspaceRoot: () => workspace, python: 'python3' })
const handler = host.createResearchHubScheduledSessionHandler(settings, scheduler)
function req(method, body) {
  const r = method === 'POST' ? Readable.from([Buffer.from(JSON.stringify(body || {}))]) : Readable.from([])
  r.method = method; r.url = '/plugins/advisor-agent/research-hub/scheduled-session'; r.socket = { remoteAddress: '127.0.0.1' }; r.headers = { host: '127.0.0.1:50142' }; return r
}
function invoke(r) { return new Promise((resolve,reject) => { const res = { writeHead(s){this.status=s}, end(chunk){resolve({status:this.status,json:JSON.parse(chunk)})} }; Promise.resolve(handler(r,res)).catch(reject) }) }
const date = '2026-12-21'
scheduler.enqueueScheduledSession(workspace, date, 'stage1')
const claims = await Promise.all([
  invoke(req('POST',{workspaceRoot:workspace,action:'claim',tradeDate:date})),
  invoke(req('POST',{workspaceRoot:workspace,action:'claim',tradeDate:date})),
])
const tasks = claims.map(c => c.json.task).filter(Boolean)
assert.equal(tasks.length, 1); assert.equal(tasks[0].stage,'stage1'); assert.equal(tasks[0].dryRun,false)
const dup = await invoke(req('POST',{workspaceRoot:workspace,action:'claim',tradeDate:date}))
assert.equal(dup.json.task,null)
const reported = await invoke(req('POST',{workspaceRoot:workspace,action:'report',tradeDate:date,stage:'stage1',sessionId:'sess-09am'}))
assert.equal(reported.status,200); assert.equal(reported.json.dispatch.stage1_session_id,'sess-09am')
scheduler.enqueueScheduledSession(workspace, date, 'stage2', 'sess-09am', {action:'ANCHOR_OK_NO_COMFORT_TARGET'})
const s2claims = await Promise.all([
  invoke(req('POST',{workspaceRoot:workspace,action:'claim',tradeDate:date})),
  invoke(req('POST',{workspaceRoot:workspace,action:'claim',tradeDate:date})),
])
const s2 = s2claims.map(c => c.json.task).filter(Boolean)
assert.equal(s2.length,1); assert.equal(s2[0].stage,'stage2'); assert.equal(s2[0].sessionId,'sess-09am'); assert.equal(s2[0].dryRun,false)
const dispatch = schedMod.readSessionDispatch(workspace,date)
assert.ok(dispatch.stage1_claim_at); assert.ok(dispatch.stage2_claim_at); assert.equal(dispatch.stage1_session_id,'sess-09am')
assert.equal(schedMod.nextStageTrigger('stage1', new Date('2026-12-21T00:30:00Z')).toISOString(), '2026-12-21T01:00:00.000Z')
assert.equal(schedMod.HUB_STAGE_TIMES.stage1, '09:00:00')
console.log('scheduled-session claim idempotency ok')
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(tmp_path), str(ROOT)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "scheduled-session claim idempotency ok" in proc.stdout


def test_futures_focus_sort_and_scheduled_stage2_fallback_static() -> None:
    ui = (ROOT / "lib/research-hub-ui.js").read_text(encoding="utf-8")
    for snippet in (
        "const absWeight = (item) => Math.abs(Number(item.exec_weight_pct ?? item.weight_pct ?? 0))",
        "const absTarget = (item) => Math.abs(Number(item.target_weight_pct ?? 0))",
        "const absComp = (item) => Math.abs(Number(item.composite ?? 0))",
        "const isUrgent = (item) => /需调仓|换月|首建/.test(item.rebalance_action || '')",
        "if (sortBy === 'weight') return absWeight(b) - absWeight(a) || absTarget(b) - absTarget(a) || absComp(b) - absComp(a)",
        "Number(isUrgent(b)) - Number(isUrgent(a))\n        || Number(/三期共振强/.test(b.bucket || '')) - Number(/三期共振强/.test(a.bucket || ''))\n        || absWeight(b) - absWeight(a)\n        || absTarget(b) - absTarget(a)\n        || absComp(b) - absComp(a)",
        "h('option', { value: 'weight' }, '排序：按仓位绝对值')",
        ".slice().sort(conclusionOrder)",
    ):
        assert snippet in ui
    client = (ROOT / "lib/client.js").read_text(encoding="utf-8")
    assert "Stage 2 原早盘会话不可用，回退新建正式会话" in client
    assert "sessionId = await submitInstruction(instruction, 'new', skill, values, { workspaceRoot })" in client
    check = subprocess.run(
        ["node", str(ROOT / "scripts/build_research_hub_client.mjs"), "--check"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=False,
    )
    assert check.returncode == 0, check.stdout + check.stderr


def test_settings_json_persists_across_instances_and_workspace_key_priority(tmp_path: Path) -> None:
    script = r"""
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
const repo = process.argv[1]
const configPath = process.argv[2]
const mod = await import(pathToFileURL(`${repo}/src/index.js`).href)
const host = {
  get: () => ({ researchHubWorkspace: '', enabled: true }),
  update: async () => { throw new Error('host schemastery unavailable') },
}
const first = mod.createPersistentSettingsScope({ researchHubWorkspace: '' }, host, { configPath })
await first.update({ researchHubWorkspace: '/Users/zj/Coding/advisor' })
assert.equal(first.get().researchHubWorkspace, '/Users/zj/Coding/advisor')
assert.ok(existsSync(configPath))
assert.equal(JSON.parse(readFileSync(configPath, 'utf8')).researchHubWorkspace, '/Users/zj/Coding/advisor')
const second = mod.createPersistentSettingsScope({ researchHubWorkspace: '' }, null, { configPath })
assert.equal(second.get().researchHubWorkspace, '/Users/zj/Coding/advisor')
console.log('settings persistence ok')
"""
    config_path = tmp_path / "config" / "settings.json"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(ROOT), str(config_path)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "settings persistence ok" in proc.stdout

    host = (ROOT / "src/index.js").read_text(encoding="utf-8")
    for field in ("hasResearchHub", "hasMomentum", "hasFutures", "hasWatchlist"):
        assert field in host
    ui = (ROOT / "lib/research-hub-ui.js").read_text(encoding="utf-8")
    assert "const WORKSPACE_KEY = 'advisor-agent.research-hub.workspace'" in ui
    assert "const [workspaceRoot, setWorkspaceRoot] = useState(nowWorkspace)" in ui
    assert "let root = savedWorkspace || cfg.researchHubWorkspace || ''" in ui
    assert "hasResearchHub ? 5 : 0" in ui and "hasWatchlist ? 2 : 0" in ui and "score(item) > 0" in ui
    assert "runtime.workspaces && runtime.workspaces.list" in ui
    assert "typeof list.subscribe === 'function'" in ui
    assert "localStorage.setItem(WORKSPACE_KEY, path)" in ui
    boot_start = ui.index("const boot = async () =>")
    boot_end = ui.index("void boot()", boot_start)
    boot = ui[boot_start:boot_end]
    assert boot.index("setWorkspaceRoot(root)") < boot.index("await loadState('', root, false, dryRun)")
    assert "setWorkspaceRoot('')" in boot


def test_futures_topn_round_robin_hold_band_and_portfolio_vol(tmp_path: Path) -> None:
    candidates = [
        {"code": "A.SHF", "sector": "有色", "composite": 0.50, "uninflated_strength": 0.25, "strong_resonance": False},
        {"code": "B.SHF", "sector": "有色", "composite": 0.50, "uninflated_strength": 0.48, "strong_resonance": True},
        {"code": "C.DCE", "sector": "黑色", "composite": -0.30, "uninflated_strength": 0.22, "strong_resonance": False},
        {"code": "D.DCE", "sector": "农产品", "composite": -0.80, "uninflated_strength": 0.15, "strong_resonance": True},
        {"code": "E.INE", "sector": "航运", "composite": 0.30, "uninflated_strength": 0.30, "strong_resonance": False},
    ]
    ranked = _futures_module.rank_top_n_candidates(candidates)
    assert ranked == ["B.SHF", "E.INE", "C.DCE", "A.SHF"]
    assert "D.DCE" not in ranked  # 单腿KAMA强度0.15不虚增至1.0，也不拿来凑数
    items = [dict(c, raw_lev=c["composite"], contract="x") for c in candidates[:3]]
    prev = {"items": [{"code": "C.DCE", "exec_weight_pct": -0.05}]}
    selected = _futures_module.select_top_n(items, prev, top_n=2, hold_ratio=1.5)
    assert selected == {"C.DCE": "老仓保持带", "B.SHF": "TopN入选"}
    counts = _futures_module.apply_rebalance_buffer(items, prev, buffer_pct=0.20, vol_target=0.15, port_vol_mult=1.0, top_n=2, top_n_hold_ratio=1.5)
    assert set(counts) == {"rebalance", "roll", "hold", "init"}
    by_code = {it["code"]: it for it in items}
    assert by_code["B.SHF"]["selected_in_top_n"] is True
    assert by_code["A.SHF"]["rebalance_action"] == "未入精选池" and by_code["A.SHF"]["target_weight_pct"] == 0.0
    # 零前视 Top-N 二阶波控采用浓缩分母；与全池基准分开计算。
    _make_futures_cache(tmp_path)
    loaded = {}
    for code in list(UNIVERSE_META)[:12]:
        loaded[code] = json.loads((tmp_path / "output/futures-signal/cache" / f"{code.replace('.', '_')}.json").read_text())["series"]
    full = _futures_module.calc_portfolio_vol_multiplier(loaded, portfolio_vol_target=0.10, top_n=0)
    top = _futures_module.calc_portfolio_vol_multiplier(loaded, portfolio_vol_target=0.10, top_n=6)
    assert top[2] > 0 and 1.0 <= top[0] <= 4.0
    assert full[0] != top[0]


def test_multi_theme_independent_anchors_race_and_legacy_compat() -> None:
    def theme(code, name, members):
        return {
            "event": {"theme_id": code, "catalyst_level": "A", "pub_time": "2026-12-19T08:00:00", "decision_time": "2026-12-21T09:25:00", "summary": name},
            "theme_meta": {"name": name, "members": members, "blacklist": []},
        }
    a = theme("theme_a", "强题材A", [
        {"ts_code": "600001.SH", "name": "A龙头", "tier": "leader_10cm", "board_limit": 10.0, "purity": "high"},
        {"ts_code": "600002.SH", "name": "交集票", "tier": "capacity_core", "board_limit": 10.0, "purity": "medium"},
        {"ts_code": "600003.SH", "name": "A中军", "tier": "capacity_core", "board_limit": 10.0, "purity": "high"},
    ])
    b = theme("theme_b", "弱题材B", [
        {"ts_code": "600004.SH", "name": "B龙头", "tier": "leader_10cm", "board_limit": 10.0, "purity": "medium"},
        {"ts_code": "600005.SH", "name": "B弹性", "tier": "elastic_20cm", "board_limit": 20.0, "purity": "high"},
        {"ts_code": "600002.SH", "name": "交集票", "tier": "capacity_core", "board_limit": 10.0, "purity": "medium"},
    ])
    quotes = {
        "600001.SH": (5.0, 50000, 100000), "600002.SH": (1.0, 1000, 100000),
        "600003.SH": (3.0, 20000, 100000), "600004.SH": (4.6, 1500, 100000),
        "600005.SH": (2.5, 1000, 100000),
    }
    snapshot = {"trade_date": "2026-12-21", "samples": {
        code: {"open_pct": v[0], "auction_amt": v[1], "prev_day_amt": v[2], "bid_lock_ratio": 0.0}
        for code, v in quotes.items()
    }}
    payload = {"trade_date": "2026-12-21", "event": a["event"], "theme_meta": a["theme_meta"], "themes": [a, b], "macro_sentiment_quantile": 0.55, "config": {}, "histories": {}, "market_context": {}}
    result = hub_runtime.evaluate_snapshot(payload, snapshot)
    assert result["action"] == "TRIGGER_ENTRY"
    assert result["theme_summaries"][0]["theme_id"] == "theme_a"
    assert result["theme_summaries"][1]["theme_id"] == "theme_b"
    assert result["theme_summaries"][1]["anchor_confirmed"] is False
    assert all(p["theme_id"] == "theme_a" for p in result["picks"])
    diags = result["candidate_diagnostics"]
    assert len({d["ts_code"] for d in diags}) == len(diags) == 5
    shared = next(d for d in diags if d["ts_code"] == "600002.SH")
    assert shared["theme_id"] == "theme_a" and shared["also_in_themes"][0]["theme_id"] == "theme_b"
    b_only = next(d for d in diags if d["ts_code"] == "600005.SH")
    assert b_only["theme_id"] == "theme_b" and b_only["theme_action"] != "TRIGGER_ENTRY"
    # 单题材旧格式仍兼容，并自动产生 theme_summaries。
    single = hub_runtime.evaluate_snapshot({**payload, "themes": [a]}, snapshot)
    assert single["action"] == "TRIGGER_ENTRY" and single["theme_summaries"][0]["theme_id"] == "theme_a"
    ui = (ROOT / "lib/research-hub-ui.js").read_text(encoding="utf-8")
    assert "'所属题材'" in ui and "research-hub-theme-race" in ui
    client = (ROOT / "lib/client.js").read_text(encoding="utf-8")
    assert "theme_summaries" in client and "1～3 个" in client


def test_20261222_real_snapshot_buy_side_four_guards_and_holding_exit() -> None:
    stage1 = json.loads((ROOT / "src/research-hub/replays/2026-12-22.stage1.json").read_text(encoding="utf-8"))
    snapshot = json.loads((ROOT / "src/research-hub/replays/2026-12-22.snapshot.json").read_text(encoding="utf-8"))
    payload = stage1["payload"]
    # 真实截面生成时尚无过程回撤字段，按当日 T-1 日线口径补齐已验证的格尔软件左肩数据。
    payload["histories"]["603232.SH"].update({"max_drawdown_since_peak": 0.15, "peak_price": 24.67, "prev_close": 23.01})
    result = hub_runtime.evaluate_snapshot(payload, snapshot)
    post = next(s for s in result["theme_summaries"] if s["theme_id"] == "post_quantum_security")
    assert post["anchor_confirmed"] is False
    assert "容量中军竞价水下负反馈" in post["reason"]
    diags = {d["ts_code"]: d for d in result["candidate_diagnostics"] if d["theme_id"] == "post_quantum_security"}
    assert diags["603232.SH"]["checks"]["cooled"]["passed"] is False
    assert "左肩套牢区" in diags["603232.SH"]["checks"]["cooled"]["actual"] or "OVERHEATED" in diags["603232.SH"]["checks"]["cooled"]["actual"]
    assert diags["002583.SZ"]["theme_anchor_confirmed"] is False
    assert all(p["ts_code"] != "603232.SH" for p in result["picks"])
    # 模拟昨日持有格尔软件：竞价撞 24.67 前高左肩，同时所属题材无锚点、中军绿盘，必须 EXIT_NOW。
    payload["held_positions"] = [{"ts_code": "603232.SH", "name": "格尔软件", "source": "prev_day_pick", "themes": ["post_quantum_security"]}]
    exited = hub_runtime.evaluate_snapshot(payload, snapshot)
    item = next(h for h in exited["holding_exits"] if h["ts_code"] == "603232.SH")
    assert item["action"] == "EXIT_NOW"
    assert "左肩套牢" in item["reason"]
    assert "无锚点" in item["reason"] and "容量中军" in item["reason"]
    assert "分时" in exited["intraday_discipline"]
    ui = (ROOT / "lib/research-hub-ui.js").read_text(encoding="utf-8")
    assert "research-hub-holding-exits" in ui and "T+1 早盘去留体检" in ui
    client = (ROOT / "lib/client.js").read_text(encoding="utf-8")
    assert "在途持仓与昨日入选 T+1 卖出/止盈预警" in client
    build = subprocess.run(["node", str(ROOT / "scripts/build_research_hub_client.mjs"), "--check"], cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=False)
    assert build.returncode == 0, build.stdout + build.stderr


def test_stage1_catchup_window_and_claim_guard(tmp_path: Path) -> None:
    """验证 scheduler.js 的 stage1 补触发：09:05 自动补触发、09:26 不再补、
    已认领或已有 plan 时不重复触发；并校验 STAGE1_CATCHUP_END 导出。"""
    script = r"""
import assert from 'node:assert/strict'
import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
const workspace = process.argv[1]
const repo = process.argv[2]
const schedMod = await import(pathToFileURL(`${repo}/src/research-hub/scheduler.js`).href)
assert.equal(schedMod.STAGE1_CATCHUP_END, '09:24:00')
// 上海时间 2026-12-21（周一）09:05 → UTC 01:05；09:26 → UTC 01:26。
const inWindow = (s) => schedMod.inStage1CatchupWindow(new Date(s))
assert.equal(inWindow('2026-12-21T01:00:00Z'), true)
assert.equal(inWindow('2026-12-21T01:05:00Z'), true)
assert.equal(inWindow('2026-12-21T01:23:59Z'), true)
assert.equal(inWindow('2026-12-21T01:24:00Z'), false)
assert.equal(inWindow('2026-12-21T01:26:00Z'), false)
assert.equal(inWindow('2026-12-21T00:59:59Z'), false)
// 周六不补触发。
assert.equal(inWindow('2026-12-19T01:05:00Z'), false)

const scheduler = schedMod.createResearchHubScheduler({
  pluginRoot: repo, getWorkspaceRoot: () => workspace, python: 'python3', logger: { warn() {}, error() {} },
})
const date = '2026-12-21'
// 09:05 未建池、未认领：自动补触发并入队 stage1。
const first = await scheduler.maybeCatchupStage1(new Date('2026-12-21T01:05:00Z'))
assert.ok(first && first.queued === true)
let task = scheduler.getPendingSessionTask(workspace)
assert.ok(task && task.stage === 'stage1' && task.tradeDate === date)
// 已有待认领任务时再次补触发不重复入队。
const again = await scheduler.maybeCatchupStage1(new Date('2026-12-21T01:06:00Z'))
assert.equal(again, null)
assert.equal(scheduler.getPendingSessionTask(workspace).stage, 'stage1')
const pendingBefore = JSON.stringify(scheduler.getStatus().pendingSessionTask)

// 09:26 已越过补触发窗口：不再补触发。
const lateTask = await scheduler.maybeCatchupStage1(new Date('2026-12-21T01:26:00Z'))
assert.equal(lateTask, null)

// 认领后（claim_at 已写入）且无 pending：不重复触发。
const claimed = await scheduler.claimScheduledSession(workspace, { stage: 'stage1', tradeDate: date })
assert.ok(claimed.task && claimed.dispatch.stage1_claim_at)
const dispatchAfterClaim = schedMod.readSessionDispatch(workspace, date)
assert.ok(dispatchAfterClaim.stage1_claim_at)
const afterClaim = await scheduler.maybeCatchupStage1(new Date('2026-12-21T01:10:00Z'))
assert.equal(afterClaim, null)
assert.equal(scheduler.getPendingSessionTask(workspace), null)
assert.equal(JSON.stringify(schedMod.readSessionDispatch(workspace, date)), JSON.stringify(dispatchAfterClaim))

// 已有正式 plan 文件时不触发（即使未认领）。
const planDir = join(workspace, 'output', 'research-hub', 'plans')
mkdirSync(planDir, { recursive: true })
writeFileSync(join(planDir, `${date}.json`), '{}', 'utf8')
assert.ok(existsSync(join(planDir, `${date}.json`)))
const fresh = schedMod.createResearchHubScheduler({
  pluginRoot: repo, getWorkspaceRoot: () => workspace, python: 'python3', logger: { warn() {}, error() {} },
})
const withPlan = await fresh.maybeCatchupStage1(new Date('2026-12-21T01:05:00Z'))
assert.equal(withPlan, null)
assert.equal(fresh.getPendingSessionTask(workspace), null)
console.log('stage1 catchup ok')
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(tmp_path), str(ROOT)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "stage1 catchup ok" in proc.stdout


def test_scheduled_session_release_requeues_unbound_claims(tmp_path: Path) -> None:
    """验证 release 动作：sessionId 为空时清除 claim_at 并重新入队；
    sessionId 已绑定时不释放。"""
    script = r"""
import { Readable } from 'node:stream'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
const workspace = process.argv[1]
const repo = process.argv[2]
const host = await import(pathToFileURL(`${repo}/src/index.js`).href)
const schedMod = await import(pathToFileURL(`${repo}/src/research-hub/scheduler.js`).href)
const settings = { get: () => ({ researchHubWorkspace: workspace }), watch: () => () => {}, update: async () => {} }
const scheduler = schedMod.createResearchHubScheduler({
  pluginRoot: repo, getWorkspaceRoot: () => workspace, python: 'python3', logger: { warn() {}, error() {} },
})
const handler = host.createResearchHubScheduledSessionHandler(settings, scheduler)
function req(method, body) {
  const r = method === 'POST' ? Readable.from([Buffer.from(JSON.stringify(body || {}))]) : Readable.from([])
  r.method = method; r.url = '/plugins/advisor-agent/research-hub/scheduled-session'
  r.socket = { remoteAddress: '127.0.0.1' }; r.headers = { host: '127.0.0.1:50142' }; return r
}
function invoke(r) {
  return new Promise((resolve, reject) => {
    const res = { writeHead(s) { this.status = s }, end(chunk) { resolve({ status: this.status, json: JSON.parse(chunk) }) } }
    Promise.resolve(handler(r, res)).catch(reject)
  })
}
const date = '2026-12-21'
scheduler.enqueueScheduledSession(workspace, date, 'stage1')
const claimed = await invoke(req('POST', { workspaceRoot: workspace, action: 'claim', tradeDate: date }))
assert.ok(claimed.json.task && claimed.json.task.stage === 'stage1')
let dispatch = schedMod.readSessionDispatch(workspace, date)
assert.ok(dispatch.stage1_claim_at)
assert.equal(dispatch.stage1_session_id, null)
assert.equal(scheduler.getPendingSessionTask(workspace), null)

// 投递失败：sessionId 为空时 release 清除认领并重新入队。
const released = await invoke(req('POST', { workspaceRoot: workspace, action: 'release', tradeDate: date, stage: 'stage1' }))
assert.equal(released.status, 200)
assert.deepEqual(released.json.released, ['stage1'])
dispatch = schedMod.readSessionDispatch(workspace, date)
assert.equal(dispatch.stage1_claim_at, null)
assert.equal(dispatch.stage1_session_id, null)
const requeued = scheduler.getPendingSessionTask(workspace)
assert.ok(requeued && requeued.stage === 'stage1' && requeued.tradeDate === date)
const reclaim = await invoke(req('POST', { workspaceRoot: workspace, action: 'claim', tradeDate: date }))
assert.ok(reclaim.json.task && reclaim.json.task.stage === 'stage1')

// 已成功绑定 sessionId 的任务不允许释放。
const reported = await invoke(req('POST', { workspaceRoot: workspace, action: 'report', tradeDate: date, stage: 'stage1', sessionId: 'sess-09am' }))
assert.equal(reported.status, 200)
const claimAtBefore = schedMod.readSessionDispatch(workspace, date).stage1_claim_at
const refused = await invoke(req('POST', { workspaceRoot: workspace, action: 'release', tradeDate: date, stage: 'stage1' }))
assert.equal(refused.status, 200)
assert.deepEqual(refused.json.released, [])
dispatch = schedMod.readSessionDispatch(workspace, date)
assert.equal(dispatch.stage1_session_id, 'sess-09am')
assert.equal(dispatch.stage1_claim_at, claimAtBefore)
assert.equal(scheduler.getPendingSessionTask(workspace), null)
console.log('scheduled-session release ok')
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(tmp_path), str(ROOT)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "scheduled-session release ok" in proc.stdout


def test_wechat_notify_config_defaults_and_persistence(tmp_path: Path) -> None:
    """验证 src/index.js 的 wechatNotifyEnabled / wechatTarget 默认值与持久化。"""
    script = r"""
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
const repo = process.argv[1]
const configPath = process.argv[2]
const mod = await import(pathToFileURL(`${repo}/src/index.js`).href)
const host = {
  get: () => ({ researchHubWorkspace: '', enabled: true }),
  update: async () => { throw new Error('host schemastery unavailable') },
}
const scope = mod.createPersistentSettingsScope({}, host, { configPath })
const initial = scope.get()
assert.equal(initial.wechatNotifyEnabled, true)
assert.equal(initial.wechatTarget, '文件传输助手')
await scope.update({ wechatNotifyEnabled: false, wechatTarget: '我的手机' })
assert.equal(scope.get().wechatNotifyEnabled, false)
assert.equal(scope.get().wechatTarget, '我的手机')
const disk = JSON.parse(readFileSync(configPath, 'utf8'))
assert.equal(disk.wechatNotifyEnabled, false)
assert.equal(disk.wechatTarget, '我的手机')
// 重启后从磁盘恢复。
const reloaded = mod.createPersistentSettingsScope({}, null, { configPath })
assert.equal(reloaded.get().wechatNotifyEnabled, false)
assert.equal(reloaded.get().wechatTarget, '我的手机')
// 空接收对象回退默认「文件传输助手」。
await reloaded.update({ wechatTarget: '   ' })
assert.equal(reloaded.get().wechatTarget, '文件传输助手')
// 配置项说明文案。
const source = readFileSync(`${repo}/src/index.js`, 'utf8')
assert.ok(source.includes('结论通过 Computer Use 微信推送到手机'))
assert.ok(source.includes('微信接收对象（默认「文件传输助手」，也可填备注名或群名）'))
console.log('wechat config persistence ok')
"""
    config_path = tmp_path / "config" / "settings.json"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(ROOT), str(config_path)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "wechat config persistence ok" in proc.stdout

    client = (ROOT / "lib/client.js").read_text(encoding="utf-8")
    assert "wechatNotifyEnabled" in client and "wechatTarget" in client
    assert "Command+F" in client and "Computer Use" in client
    assert "buildWechatNotifyStep" in client
    assert "action: 'release'" in client
